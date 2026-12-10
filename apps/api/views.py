"""Public + auth API under /api/v1/ (foundation for the mobile app, PRD 24)."""
from django.contrib.auth import login, logout
from django.utils.dateparse import parse_date, parse_time
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import OTPChallenge, User
from apps.accounts.services import (
    InvalidOTP,
    OTPError,
    RateLimited,
    activate_invited_memberships,
    get_or_create_user_by_phone,
    request_otp,
    verify_otp,
)
from apps.catalog.models import Category, Product
from apps.dashboard.permissions import can_set_order_status
from apps.delivery.services import (
    DeliveryError,
    assign_courier,
    set_delivery_status,
)
from apps.loyalty.services import LoyaltyError, redeem_points_for_phone
from apps.orders.models import Order, StoreOrderSettings
from apps.orders.services import (
    OrderError,
    create_order,
    create_reservation,
    set_order_status,
    set_reservation_status,
    start_online_payment,
)
from apps.themes.services import get_or_create_store_theme

from .permissions import IsStoreMember, can_manage
from .serializers import (
    CategorySerializer,
    CourierSerializer,
    DeliverySerializer,
    DeliveryZoneSerializer,
    OrderSerializer,
    OrderStatusSerializer,
    ProductSerializer,
    ProductWriteSerializer,
    ReservationSerializer,
    StoreSerializer,
    StoreThemeSerializer,
    TableSerializer,
)
from .throttling import APIRateThrottle, OTPRateThrottle, OrderRateThrottle


def _get_tenant(request):
    store = getattr(request, 'tenant', None)
    if store is None:
        from django.http import Http404

        raise Http404
    return store


# --------------------------------------------------------------------------- #
# Auth
# --------------------------------------------------------------------------- #
class OTPRequestView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [APIRateThrottle, OTPRateThrottle]

    def post(self, request):
        phone = request.data.get('phone') or ''
        ip = request.META.get('REMOTE_ADDR')
        try:
            challenge, dev_code = request_otp(phone, OTPChallenge.Purpose.LOGIN, ip)
        except OTPError as exc:
            code_http = (status.HTTP_429_TOO_MANY_REQUESTS
                         if isinstance(exc, RateLimited) else status.HTTP_400_BAD_REQUEST)
            return Response({'detail': str(exc)}, status=code_http)
        payload = {'detail': 'کد تأیید ارسال شد.', 'expires_in': challenge.expires_at}
        if dev_code and request.query_params.get('debug') == '1':
            payload['dev_code'] = dev_code  # development convenience only
        return Response(payload)


class OTPVerifyView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [APIRateThrottle, OTPRateThrottle]

    def post(self, request):
        phone = request.data.get('phone') or ''
        code = request.data.get('code') or ''
        try:
            verify_otp(
                phone, code, OTPChallenge.Purpose.LOGIN,
                ip=request.META.get('REMOTE_ADDR'),
            )
        except InvalidOTP as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except OTPError as exc:
            code_http = (status.HTTP_429_TOO_MANY_REQUESTS
                         if isinstance(exc, RateLimited) else status.HTTP_400_BAD_REQUEST)
            return Response({'detail': str(exc)}, status=code_http)
        user, _ = get_or_create_user_by_phone(phone)
        if not user.is_active:
            return Response({'detail': 'حساب غیرفعال است.'}, status=status.HTTP_403_FORBIDDEN)
        login(request, user)
        activate_invited_memberships(user)
        return Response({
            'detail': 'ورود موفق.',
            'user': {'phone': user.phone, 'name': user.full_name},
        })


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        memberships = [
            {
                'store': m.store.slug,
                'store_name': m.store.name,
                'role': m.role,
            }
            for m in user.store_memberships.select_related('store').filter(status='active')
        ]
        return Response({
            'phone': user.phone,
            'name': user.full_name,
            'is_staff': user.is_staff,
            'memberships': memberships,
        })


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        logout(request)
        return Response({'detail': 'خروج انجام شد.'})


# --------------------------------------------------------------------------- #
# Store / catalog (tenant scoped)
# --------------------------------------------------------------------------- #
class StoreView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        return Response(StoreSerializer(_get_tenant(request)).data)


class CategoryListView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        store = _get_tenant(request)
        qs = store.categories.filter(is_active=True)
        return Response(CategorySerializer(qs, many=True).data)


class ProductListView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        store = _get_tenant(request)
        qs = store.products.filter(is_published=True).select_related('category')
        category_id = request.query_params.get('category')
        if category_id:
            qs = qs.filter(category_id=category_id)
        return Response(ProductSerializer(qs, many=True).data)


class ProductDetailView(APIView):
    permission_classes = [AllowAny]

    def get(self, request, pk):
        store = _get_tenant(request)
        product = store.products.filter(pk=pk, is_published=True).first()
        if product is None:
            return Response({'detail': 'محصول پیدا نشد.'}, status=status.HTTP_404_NOT_FOUND)
        return Response(ProductSerializer(product).data)


class ThemeView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        store = _get_tenant(request)
        return Response(StoreThemeSerializer(get_or_create_store_theme(store)).data)


# --------------------------------------------------------------------------- #
# Orders, payments and reservations (PRD 24.3)
# --------------------------------------------------------------------------- #
def _error(exc, code=status.HTTP_400_BAD_REQUEST):
    return Response({'detail': str(exc)}, status=code)


class OrderCreateView(APIView):
    """Tenant-scoped order creation; every price is recomputed on the server."""

    permission_classes = [AllowAny]
    throttle_classes = [APIRateThrottle, OrderRateThrottle]

    def post(self, request):
        store = _get_tenant(request)
        data = request.data
        table_token = str(data.get('table_token') or '').strip()
        table = store.tables.filter(qr_token=table_token).first() if table_token else None
        if table_token and table is None:
            return _error(OrderError('کد میز نامعتبر است.'))
        try:
            order, created = create_order(
                store,
                items=data.get('items'),
                order_type=data.get('order_type'),
                payment_method=data.get('payment_method'),
                customer_name=data.get('customer_name'),
                phone=data.get('phone'),
                address=data.get('address', ''),
                note=data.get('note', ''),
                table=table,
                idempotency_key=data.get('idempotency_key', ''),
                coupon_code=data.get('coupon_code', ''),
                delivery_zone=data.get('delivery_zone') or None,
            )
        except OrderError as exc:
            return _error(exc)
        payload = OrderSerializer(order).data
        payload.update({
            'created': created,
            'token': str(order.token),
            'status_url': f'/api/v1/orders/{order.token}/status/',
        })
        return Response(payload, status=(status.HTTP_201_CREATED if created else status.HTTP_200_OK))


def _order_for_token(request, token):
    store = _get_tenant(request)
    return store.orders.filter(token=token).first()


class OrderDetailView(APIView):
    """The tracking token is the customer's proof of ownership."""

    permission_classes = [AllowAny]
    throttle_classes = [APIRateThrottle]

    def get(self, request, token):
        order = _order_for_token(request, token)
        if order is None:
            return _error(OrderError('سفارش پیدا نشد.'), status.HTTP_404_NOT_FOUND)
        return Response(OrderSerializer(order).data)


class OrderStatusView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [APIRateThrottle]

    def get(self, request, token):
        order = _order_for_token(request, token)
        if order is None:
            return _error(OrderError('سفارش پیدا نشد.'), status.HTTP_404_NOT_FOUND)
        return Response(OrderStatusSerializer(order).data)


class OrderCancelView(APIView):
    """Customers may cancel only before the kitchen accepts their order."""

    permission_classes = [AllowAny]
    throttle_classes = [APIRateThrottle, OrderRateThrottle]

    def post(self, request, token):
        order = _order_for_token(request, token)
        if order is None:
            return _error(OrderError('سفارش پیدا نشد.'), status.HTTP_404_NOT_FOUND)
        if order.status != Order.Status.AWAITING_ACCEPTANCE:
            return _error(OrderError('این سفارش قابل لغو توسط مشتری نیست.'))
        try:
            order = set_order_status(order, Order.Status.CANCELLED,
                                     note='لغو توسط مشتری از API')
        except OrderError as exc:
            return _error(exc)
        return Response(OrderStatusSerializer(order).data)


class PaymentStartView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [APIRateThrottle, OrderRateThrottle]

    def post(self, request, token):
        order = _order_for_token(request, token)
        if order is None:
            return _error(OrderError('سفارش پیدا نشد.'), status.HTTP_404_NOT_FOUND)
        try:
            url = start_online_payment(order, request)
        except OrderError as exc:
            return _error(exc)
        return Response({'payment_url': url, 'authority': order.payment.authority})


class PaymentStatusView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [APIRateThrottle]

    def get(self, request, token):
        order = _order_for_token(request, token)
        if order is None:
            return _error(OrderError('سفارش پیدا نشد.'), status.HTTP_404_NOT_FOUND)
        payment = getattr(order, 'payment', None)
        if payment is None:
            return _error(OrderError('پرداختی برای این سفارش ثبت نشده است.'),
                          status.HTTP_404_NOT_FOUND)
        return Response({
            'status': payment.status,
            'amount': payment.amount,
            'authority': payment.authority,
            'ref_id': payment.ref_id,
            'verified_at': payment.verified_at,
        })


class ReservationCreateView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [APIRateThrottle, OrderRateThrottle]

    def post(self, request):
        store = _get_tenant(request)
        data = request.data
        table_token = str(data.get('table_token') or '').strip()
        table = store.tables.filter(qr_token=table_token).first() if table_token else None
        reserve_date = parse_date(str(data.get('reserve_date') or ''))
        reserve_time = parse_time(str(data.get('reserve_time') or ''))
        if reserve_date is None or reserve_time is None:
            return _error(OrderError('تاریخ یا ساعت رزرو نامعتبر است.'))
        try:
            reservation = create_reservation(
                store,
                customer_name=data.get('customer_name'),
                phone=data.get('phone'),
                reserve_date=reserve_date,
                reserve_time=reserve_time,
                party_size=data.get('party_size', 2),
                table=table,
                note=data.get('note', ''),
            )
        except OrderError as exc:
            return _error(exc)
        return Response(ReservationSerializer(reservation).data, status=status.HTTP_201_CREATED)


# --------------------------------------------------------------------------- #
# Loyalty redemption — phone ownership is proven by a dedicated OTP (PRD 19.2)
# --------------------------------------------------------------------------- #
class LoyaltyOtpRequestView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [APIRateThrottle, OTPRateThrottle]

    def post(self, request):
        try:
            challenge, dev_code = request_otp(
                request.data.get('phone') or '', OTPChallenge.Purpose.REDEEM,
                request.META.get('REMOTE_ADDR'),
            )
        except OTPError as exc:
            code = (status.HTTP_429_TOO_MANY_REQUESTS if isinstance(exc, RateLimited)
                    else status.HTTP_400_BAD_REQUEST)
            return _error(exc, code)
        payload = {'detail': 'کد تأیید ارسال شد.', 'expires_in': challenge.expires_at}
        if dev_code and request.query_params.get('debug') == '1':
            payload['dev_code'] = dev_code
        return Response(payload)


class LoyaltyRedeemView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [APIRateThrottle, OTPRateThrottle]

    def post(self, request):
        phone = request.data.get('phone') or ''
        try:
            verify_otp(
                phone, request.data.get('code') or '', OTPChallenge.Purpose.REDEEM,
                ip=request.META.get('REMOTE_ADDR'),
            )
            result = redeem_points_for_phone(
                _get_tenant(request), phone, request.data.get('points'),
            )
        except (InvalidOTP, LoyaltyError, OTPError) as exc:
            code = (status.HTTP_429_TOO_MANY_REQUESTS if isinstance(exc, RateLimited)
                    else status.HTTP_400_BAD_REQUEST)
            return _error(exc, code)
        return Response({'detail': 'امتیاز به کد تخفیف تبدیل شد.', **result})


# --------------------------------------------------------------------------- #
# Management API — authenticated, role-checked and tenant-scoped (PRD 24.4)
# --------------------------------------------------------------------------- #
class ManagementOrdersView(APIView):
    permission_classes = [IsStoreMember]

    def get(self, request):
        store = _get_tenant(request)
        qs = store.orders.select_related('table').prefetch_related('items', 'payment')
        status_filter = request.query_params.get('status')
        if status_filter:
            qs = qs.filter(status=status_filter)
        phone = request.query_params.get('phone')
        if phone:
            qs = qs.filter(phone__icontains=phone)
        limit = min(int(request.query_params.get('limit') or 50), 200)
        return Response(OrderSerializer(qs.order_by('-created_at')[:limit], many=True).data)


class ManagementOrderStatusView(APIView):
    permission_classes = [IsStoreMember]
    minimum_role = 'staff'

    def post(self, request, pk):
        store = _get_tenant(request)
        order = store.orders.filter(pk=pk).first()
        if order is None:
            return _error(OrderError('سفارش پیدا نشد.'), status.HTTP_404_NOT_FOUND)
        membership = store.memberships.filter(
            user=request.user, status='active').first()
        target = request.data.get('status')
        if membership is None or not can_set_order_status(membership.role, target):
            return Response(
                {'detail': 'دسترسی ندارید؛ مجوز تغییر این وضعیت سفارش را ندارید.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        try:
            order = set_order_status(
                order, target, note=request.data.get('note', ''),
            )
        except OrderError as exc:
            return _error(exc)
        return Response(OrderStatusSerializer(order).data)


class ManagementProductsView(APIView):
    permission_classes = [IsStoreMember]
    minimum_role = 'manager'

    def get(self, request):
        store = _get_tenant(request)
        qs = store.products.select_related('category')
        if request.query_params.get('published') == '1':
            qs = qs.filter(is_published=True)
        return Response(ProductSerializer(qs.order_by('sort', 'name'), many=True).data)

    def post(self, request):
        store = _get_tenant(request)
        serializer = ProductWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if serializer.validated_data.get('category') and serializer.validated_data['category'].store_id != store.pk:
            return _error(OrderError('دسته انتخابشده به این فروشگاه تعلق ندارد.'))
        product = serializer.save(store=store)
        return Response(ProductSerializer(product).data, status=status.HTTP_201_CREATED)


class ManagementProductDetailView(APIView):
    permission_classes = [IsStoreMember]
    minimum_role = 'manager'

    def _product(self, request, pk):
        return _get_tenant(request).products.filter(pk=pk).first()

    def get(self, request, pk):
        product = self._product(request, pk)
        if product is None:
            return _error(OrderError('محصول پیدا نشد.'), status.HTTP_404_NOT_FOUND)
        return Response(ProductSerializer(product).data)

    def patch(self, request, pk):
        product = self._product(request, pk)
        if product is None:
            return _error(OrderError('محصول پیدا نشد.'), status.HTTP_404_NOT_FOUND)
        serializer = ProductWriteSerializer(product, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        category = serializer.validated_data.get('category')
        if category and category.store_id != request.tenant.pk:
            return _error(OrderError('دسته انتخابشده به این فروشگاه تعلق ندارد.'))
        serializer.save()
        return Response(ProductSerializer(product).data)


class ManagementTablesView(APIView):
    permission_classes = [IsStoreMember]

    def get(self, request):
        return Response(TableSerializer(
            _get_tenant(request).tables.order_by('name'), many=True,
        ).data)


class ManagementReservationsView(APIView):
    permission_classes = [IsStoreMember]

    def get(self, request):
        store = _get_tenant(request)
        qs = store.reservations.select_related('table')
        status_filter = request.query_params.get('status')
        if status_filter:
            qs = qs.filter(status=status_filter)
        return Response(ReservationSerializer(qs.order_by('-created_at')[:200], many=True).data)


class ManagementReservationStatusView(APIView):
    permission_classes = [IsStoreMember]

    def post(self, request, pk):
        reservation = _get_tenant(request).reservations.filter(pk=pk).first()
        if reservation is None:
            return _error(OrderError('رزرو پیدا نشد.'), status.HTTP_404_NOT_FOUND)
        try:
            updated = set_reservation_status(
                _get_tenant(request), reservation, request.data.get('status'),
            )
        except OrderError as exc:
            return _error(exc)
        return Response(ReservationSerializer(updated).data)


class ManagementDeliveriesView(APIView):
    permission_classes = [IsStoreMember]

    def get(self, request):
        store = _get_tenant(request)
        qs = store.deliveries.select_related('courier', 'zone', 'order')
        status_filter = request.query_params.get('status')
        if status_filter:
            qs = qs.filter(status=status_filter)
        return Response(DeliverySerializer(qs.order_by('-created_at')[:200], many=True).data)


class ManagementDeliveryAssignView(APIView):
    permission_classes = [IsStoreMember]

    def post(self, request, pk):
        order = _get_tenant(request).orders.filter(pk=pk).first()
        if order is None:
            return _error(DeliveryError('سفارش پیدا نشد.'), status.HTTP_404_NOT_FOUND)
        try:
            delivery = assign_courier(order, request.data.get('courier_id'), request=request)
        except DeliveryError as exc:
            return _error(exc)
        return Response(DeliverySerializer(delivery).data)


class ManagementDeliveryStatusView(APIView):
    permission_classes = [IsStoreMember]

    def post(self, request, pk):
        order = _get_tenant(request).orders.filter(pk=pk).first()
        if order is None:
            return _error(DeliveryError('سفارش پیدا نشد.'), status.HTTP_404_NOT_FOUND)
        try:
            delivery = set_delivery_status(
                order, request.data.get('status'), request=request,
            )
        except DeliveryError as exc:
            return _error(exc)
        return Response(DeliverySerializer(delivery).data)


class ManagementDeliveryOptionsView(APIView):
    permission_classes = [IsStoreMember]

    def get(self, request):
        store = _get_tenant(request)
        return Response({
            'zones': DeliveryZoneSerializer(
                store.delivery_zones.filter(is_active=True), many=True,
            ).data,
            'couriers': CourierSerializer(
                store.couriers.filter(is_active=True), many=True,
            ).data,
        })


class ManagementSettingsView(APIView):
    permission_classes = [IsStoreMember]
    minimum_role = 'manager'
    FIELDS = (
        'table_ordering_enabled', 'pickup_enabled', 'delivery_enabled',
        'online_enabled', 'cod_enabled', 'counter_enabled',
        'reservation_enabled', 'delivery_fee', 'min_order_amount',
    )

    def get(self, request):
        cfg = StoreOrderSettings.get_for_store(_get_tenant(request))
        return Response({field: getattr(cfg, field) for field in self.FIELDS})

    def patch(self, request):
        cfg = StoreOrderSettings.get_for_store(_get_tenant(request))
        for field in self.FIELDS:
            if field in request.data:
                setattr(cfg, field, request.data[field])
        try:
            cfg.full_clean()
            cfg.save()
        except Exception as exc:
            return _error(exc)
        return Response({field: getattr(cfg, field) for field in self.FIELDS})


class ManagementReportView(APIView):
    permission_classes = [IsStoreMember]
    minimum_role = 'manager'

    def get(self, request):
        from apps.analytics.services import (
            avg_order_value,
            daily_sales,
            payment_breakdown,
            repeat_customers,
            status_breakdown,
            top_products,
        )

        days = min(int(request.query_params.get('days') or 30), 90)
        store = _get_tenant(request)
        return Response({
            'daily_sales': daily_sales(store, days),
            'top_products': top_products(store, 10),
            'status_breakdown': status_breakdown(store),
            'payment_breakdown': payment_breakdown(store),
            'avg_order_value': avg_order_value(store),
            'repeat_customers': repeat_customers(store),
        })


class ManagementAssistantView(APIView):
    permission_classes = [IsStoreMember]

    def post(self, request):
        from apps.assistant.services import suggest_for_manager

        if not can_manage(request, 'manager'):
            return _error(OrderError('دسترسی کافی ندارید.'), status.HTTP_403_FORBIDDEN)
        return Response({'insights': suggest_for_manager(_get_tenant(request), request.user)})
