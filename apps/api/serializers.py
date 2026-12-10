from rest_framework import serializers

from apps.catalog.models import Category, ModifierGroup, ModifierOption, Product, ProductVariant
from apps.delivery.models import Courier, Delivery, DeliveryZone
from apps.orders.models import Order, OrderItem, OrderPayment, Reservation
from apps.themes.models import StoreTheme
from apps.tables.models import Table
from apps.tenants.models import Store


class StoreSerializer(serializers.ModelSerializer):
    business_type_display = serializers.CharField(source='get_business_type_display', read_only=True)

    class Meta:
        model = Store
        fields = [
            'slug', 'name', 'business_type', 'business_type_display', 'phone',
            'city', 'address', 'description', 'logo', 'cover', 'working_hours',
        ]


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ['id', 'name', 'description', 'image', 'sort']


class ModifierOptionSerializer(serializers.ModelSerializer):
    class Meta:
        model = ModifierOption
        fields = ['id', 'name', 'price_delta', 'sort']


class ModifierGroupSerializer(serializers.ModelSerializer):
    options = ModifierOptionSerializer(many=True, read_only=True)

    class Meta:
        model = ModifierGroup
        fields = ['id', 'name', 'min_select', 'max_select', 'required', 'sort', 'options']


class ProductVariantSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductVariant
        fields = ['id', 'name', 'price_delta', 'sort']


class ProductSerializer(serializers.ModelSerializer):
    category_id = serializers.IntegerField(read_only=True, allow_null=True)
    effective_price = serializers.IntegerField(read_only=True)
    is_on_sale = serializers.BooleanField(read_only=True)
    is_available = serializers.BooleanField(read_only=True)
    gallery = serializers.StringRelatedField(many=True, read_only=True)
    modifier_groups = ModifierGroupSerializer(many=True, read_only=True)
    variants = ProductVariantSerializer(many=True, read_only=True)

    class Meta:
        model = Product
        fields = [
            'id', 'category_id', 'name', 'description', 'price', 'sale_price',
            'effective_price', 'is_on_sale', 'is_available', 'is_published',
            'prep_time_minutes',
            'stock', 'tags', 'allergens', 'image', 'gallery', 'sort',
            'modifier_groups', 'variants',
        ]


class StoreThemeSerializer(serializers.ModelSerializer):
    class Meta:
        model = StoreTheme
        fields = [
            'primary_color', 'accent_color', 'font', 'dark_mode', 'logo', 'cover',
            'show_hero', 'show_about', 'show_hours', 'show_contact', 'show_search',
            'show_branding', 'published',
        ]


# --------------------------------------------------------------------------- #
# Orders, payments and reservations (PRD 24.3)
# --------------------------------------------------------------------------- #
class OrderItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderItem
        fields = ['product_name', 'unit_price', 'quantity', 'options', 'line_total']


class OrderPaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderPayment
        fields = ['status', 'amount', 'authority', 'ref_id', 'verified_at']


class OrderSerializer(serializers.ModelSerializer):
    display_number = serializers.CharField(read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    order_type_display = serializers.CharField(source='get_order_type_display', read_only=True)
    payment_status_display = serializers.CharField(source='get_payment_status_display', read_only=True)
    items = OrderItemSerializer(many=True, read_only=True)
    payment = OrderPaymentSerializer(read_only=True)

    class Meta:
        model = Order
        fields = [
            'id', 'display_number', 'order_no', 'status', 'status_display',
            'order_type', 'order_type_display', 'payment_method',
            'payment_status', 'payment_status_display',
            'customer_name', 'items_amount', 'discount_amount', 'delivery_fee',
            'total_amount', 'note', 'created_at', 'items', 'payment',
        ]


class OrderStatusSerializer(serializers.ModelSerializer):
    display_number = serializers.CharField(read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)

    class Meta:
        model = Order
        fields = [
            'display_number', 'status', 'status_display', 'payment_status',
            'total_amount', 'created_at', 'updated_at',
        ]


class ReservationSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source='get_status_display', read_only=True)

    class Meta:
        model = Reservation
        fields = [
            'id', 'customer_name', 'phone', 'reserve_date', 'reserve_time',
            'party_size', 'note', 'status', 'status_display', 'created_at',
        ]


class TableSerializer(serializers.ModelSerializer):
    class Meta:
        model = Table
        fields = ['id', 'name', 'capacity', 'status', 'qr_token']


class DeliveryZoneSerializer(serializers.ModelSerializer):
    class Meta:
        model = DeliveryZone
        fields = ['id', 'name', 'fee', 'min_order', 'free_over', 'estimated_minutes', 'is_active']


class CourierSerializer(serializers.ModelSerializer):
    class Meta:
        model = Courier
        fields = ['id', 'name', 'phone', 'is_active']


class DeliverySerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    zone_name = serializers.CharField(source='zone.name', read_only=True, default='')
    courier_name = serializers.CharField(source='courier.name', read_only=True, default='')

    class Meta:
        model = Delivery
        fields = [
            'id', 'order_id', 'status', 'status_display', 'zone_name', 'courier_name',
            'assigned_at', 'picked_up_at', 'delivered_at', 'created_at',
        ]


class ProductWriteSerializer(serializers.ModelSerializer):
    """Management CRUD — tenant is always taken from the request, never input."""

    class Meta:
        model = Product
        fields = [
            'name', 'description', 'category', 'price', 'sale_price', 'stock',
            'tags', 'allergens', 'image', 'prep_time_minutes', 'sort',
            'is_published', 'is_available',
        ]
