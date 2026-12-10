"""Live order WebSocket checks (Django Channels + Redis)."""
import asyncio
import datetime
import os
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

import django  # noqa: E402

django.setup()

from channels.db import database_sync_to_async  # noqa: E402
from channels.routing import URLRouter  # noqa: E402
from channels.testing import WebsocketCommunicator  # noqa: E402
from django.contrib.auth import get_user_model  # noqa: E402

from apps.delivery.models import Courier, Delivery  # noqa: E402
from apps.delivery.services import assign_courier, set_delivery_status  # noqa: E402
from apps.notifications.models import NotificationLog  # noqa: E402
from apps.orders.models import Order, Reservation  # noqa: E402
from apps.orders.services import (  # noqa: E402
    create_order, create_reservation, set_order_payment_status, set_order_status,
    set_reservation_status,
)
from django.utils import timezone  # noqa: E402
from apps.tenants.models import Store  # noqa: E402
from config.routing import websocket_urlpatterns  # noqa: E402

app = URLRouter(websocket_urlpatterns)
store = Store.objects.get(slug='cafe')
user = get_user_model().objects.get(phone='09111517705')
product = store.products.filter(is_published=True).first()
original_stock = product.stock
product.stock = 500
product.save(update_fields=['stock'])
run = uuid.uuid4().hex[:8]
courier_phones = []
passed = 0
failed = 0


def new_courier_phone():
    while True:
        phone = '0919' + f'{uuid.uuid4().int % 10000000:07d}'
        if phone not in courier_phones and not get_user_model().objects.filter(phone=phone).exists():
            courier_phones.append(phone)
            return phone


def check(label, condition, extra=''):
    global passed, failed
    if condition:
        passed += 1
        print(f'OK  {label}')
    else:
        failed += 1
        print(f'FAIL {label} {extra}')


async def drain_initial(comm, label, *keys):
    """Consume the welcome frame and the catch-up snapshot sent on connect."""
    hello = await comm.receive_json_from(timeout=5)
    check(f'{label} welcome frame', hello.get('type') == 'live.connected', hello)
    snapshot = await comm.receive_json_from(timeout=5)
    check(f'{label} catch-up snapshot', snapshot.get('type') == 'live.snapshot', snapshot)
    check(f'{label} snapshot carries patch lists',
          all(isinstance(snapshot.get(key), list) for key in keys), snapshot)
    check(f'{label} snapshot has no customer details',
          not any(key in snapshot for key in ('phone', 'address', 'note')), snapshot)
    if 'orders' in keys:
        orders = snapshot.get('orders') or []
        check(f'{label} snapshot patches carry control options',
              all('status_options' in item and 'payment_options' in item
                  for item in orders), snapshot)
    return snapshot


async def main():
    # 1. Unauthenticated sockets are rejected.
    from django.contrib.auth.models import AnonymousUser
    anon = WebsocketCommunicator(app, f'/ws/store/{store.slug}/orders/')
    anon.scope['user'] = AnonymousUser()
    connected, _ = await anon.connect()
    check('anonymous socket rejected', connected is False)
    await anon.disconnect()

    # 1b. A logged-in member is still rejected for a store they do not own.
    wrong = WebsocketCommunicator(app, '/ws/store/no-such-store/orders/')
    wrong.scope['user'] = user
    connected, _ = await wrong.connect()
    check('wrong-store socket rejected', connected is False)
    await wrong.disconnect()

    # 2. An active member connects and receives order.created after commit.
    comm = WebsocketCommunicator(app, f'/ws/store/{store.slug}/orders/')
    comm.scope['user'] = user
    connected, _ = await comm.connect()
    check('member socket connected', connected is True)
    if not connected:
        return
    await drain_initial(comm, 'store member', 'orders', 'reservations')

    key = f'ws-test-{run}'
    await database_sync_to_async(create_order)(
        store,
        items=[{'product_id': product.pk, 'quantity': 1, 'variant_id': None, 'option_ids': []}],
        order_type='pickup',
        payment_method='counter',
        customer_name='تست وبسوکت',
        phone='09120000000',
        idempotency_key=key,
    )
    event = await comm.receive_json_from(timeout=8)
    check('order.created broadcast', event.get('type') == 'order.created', event)
    check('event carries order number', bool(event.get('order_no')), event)
    check('event has no address/note (member may see customer name+phone)',
          'address' not in event and 'note' not in event
          and event.get('phone') == '09120000000'
          and bool(event.get('customer_name')), event)
    check('order event carries labelled status options',
          isinstance(event.get('status_options'), list)
          and any(option.get('value') == Order.Status.AWAITING_ACCEPTANCE
                  for option in event['status_options'])
          and all(option.get('label') and option.get('capability')
                  for option in event['status_options']), event.get('status_options'))
    check('order event carries payment options',
          any(option.get('value') == Order.PaymentStatus.PAID
              for option in event.get('payment_options', []))
          and all(option.get('capability') == 'payments.manage'
                  for option in event.get('payment_options', [])),
          event.get('payment_options'))

    # 2b. A second device (kitchen role) listens on the same tenant group.
    mirror_user = await database_sync_to_async(
        get_user_model().objects.get)(phone='09121231234')
    mirror = WebsocketCommunicator(app, f'/ws/store/{store.slug}/orders/')
    mirror.scope['user'] = mirror_user
    mirror_connected, _ = await mirror.connect()
    check('second device (kitchen role) connected', mirror_connected is True)
    if mirror_connected:
        await drain_initial(mirror, 'kitchen device', 'orders', 'reservations')

    # 3. Status changes are broadcast too.
    from apps.orders.services import set_order_status
    order = await database_sync_to_async(Order.objects.get)(idempotency_key=key)
    await database_sync_to_async(set_order_status)(order, Order.Status.ACCEPTED)
    status_event = await comm.receive_json_from(timeout=8)
    check('order.status_changed broadcast',
          status_event.get('type') == 'order.status_changed', status_event)
    check('accepted order offers preparing to the kitchen role',
          any(option.get('value') == Order.Status.PREPARING
              and option.get('capability') == 'orders.kitchen_status'
              for option in status_event.get('status_options', [])),
          status_event.get('status_options'))
    if mirror_connected:
        mirror_status = await mirror.receive_json_from(timeout=8)
        check('second device sees the same status frame',
              mirror_status.get('type') == 'order.status_changed'
              and mirror_status.get('order_id') == order.pk, mirror_status)
        check('second device receives the preparing option',
              any(option.get('value') == Order.Status.PREPARING
                  and option.get('capability') == 'orders.kitchen_status'
                  for option in mirror_status.get('status_options', [])),
              mirror_status.get('status_options'))

    # 3b. Manual payment changes reach the same group with their own event.
    await database_sync_to_async(set_order_payment_status)(order, Order.PaymentStatus.PAID)
    payment_event = await comm.receive_json_from(timeout=8)
    check('payment.status_changed broadcast',
          payment_event.get('type') == 'payment.status_changed', payment_event)
    check('payment event carries a Persian label',
          payment_event.get('payment_status') == Order.PaymentStatus.PAID
          and bool(payment_event.get('payment_status_label')), payment_event)
    check('payment event has no address/note',
          'address' not in payment_event and 'note' not in payment_event, payment_event)
    check('payment event carries the next payment options',
          any(option.get('value') == Order.PaymentStatus.UNPAID
              and option.get('capability') == 'payments.manage'
              for option in payment_event.get('payment_options', [])),
          payment_event.get('payment_options'))
    if mirror_connected:
        mirror_payment = await mirror.receive_json_from(timeout=8)
        check('second device sees the same payment frame',
              mirror_payment.get('type') == 'payment.status_changed'
              and mirror_payment.get('payment_status') == Order.PaymentStatus.PAID
              and any(option.get('value') == Order.PaymentStatus.UNPAID
                      for option in mirror_payment.get('payment_options', [])),
              mirror_payment)
        await mirror.disconnect()

    # 4. A new table reservation uses the same tenant channel.
    reservation = await database_sync_to_async(create_reservation)(
        store,
        customer_name='تست رزرو وبسوکت',
        phone='09120000000',
        reserve_date=timezone.localdate() + datetime.timedelta(days=1),
        reserve_time=datetime.time(19, 30),
        party_size=3,
    )
    res_event = await comm.receive_json_from(timeout=8)
    check('reservation.created broadcast', res_event.get('type') == 'reservation.created', res_event)
    check('reservation event carries id/name',
          bool(res_event.get('reservation_id')) and bool(res_event.get('customer_name')), res_event)
    check('reservation event has no phone/note',
          'phone' not in res_event and 'note' not in res_event, res_event)
    check('reservation event carries status options',
          all(option.get('capability') == 'reservations.manage' and option.get('label')
              for option in res_event.get('status_options', []))
          and {option.get('value') for option in res_event.get('status_options', [])}
          == set(Reservation.Status.values),
          res_event.get('status_options'))

    # 4b. A second device follows the reservation status change in place.
    mirror = WebsocketCommunicator(app, f'/ws/store/{store.slug}/orders/')
    mirror.scope['user'] = await database_sync_to_async(
        get_user_model().objects.get)(phone='09121231234')
    mirror_connected, _ = await mirror.connect()
    check('reservation mirror device connected', mirror_connected is True)
    if mirror_connected:
        await drain_initial(mirror, 'reservation mirror', 'orders', 'reservations')

    await database_sync_to_async(set_reservation_status)(
        store, reservation, Reservation.Status.CONFIRMED,
    )
    for label, socket in (('owner', comm), ('second device', mirror)):
        if socket is None:
            continue
        status_event = await socket.receive_json_from(timeout=8)
        check(f'{label} receives reservation.status_changed',
              status_event.get('type') == 'reservation.status_changed', status_event)
        check(f'{label} reservation event has no phone/note',
              not any(key in status_event for key in ('phone', 'note', 'address')),
              status_event)
        check(f'{label} reservation options exclude invalid transitions',
              {option.get('value') for option in status_event.get('status_options', [])}
              == {Reservation.Status.CONFIRMED, Reservation.Status.CANCELLED},
              status_event.get('status_options'))

    await comm.disconnect()
    if mirror_connected:
        await mirror.disconnect()

    # 5. Couriers have a private socket: only their own assignments arrive.
    async def make_courier(label):
        phone = await database_sync_to_async(new_courier_phone)()
        account = await database_sync_to_async(
            get_user_model().objects.create_user)(phone=phone, password=None)
        profile = await database_sync_to_async(Courier.objects.create)(
            store=store, name=f'{label} {run}', phone=phone,
            user=account, is_active=True,
        )
        return account, profile

    courier_user, courier = await make_courier('پیک وبسوکت')
    other_user, other_courier = await make_courier('پیک دیگر وبسوکت')

    anonymous_courier = WebsocketCommunicator(app, f'/ws/courier/{store.slug}/')
    anonymous_courier.scope['user'] = AnonymousUser()
    connected, _ = await anonymous_courier.connect()
    check('anonymous courier socket rejected', connected is False)
    await anonymous_courier.disconnect()

    wrong_store = WebsocketCommunicator(app, '/ws/courier/no-such-store/')
    wrong_store.scope['user'] = courier_user
    connected, _ = await wrong_store.connect()
    check('courier socket rejected for another store', connected is False)
    await wrong_store.disconnect()

    courier_socket = WebsocketCommunicator(app, f'/ws/courier/{store.slug}/')
    courier_socket.scope['user'] = courier_user
    connected, _ = await courier_socket.connect()
    check('courier socket connected', connected is True)
    other_socket = WebsocketCommunicator(app, f'/ws/courier/{store.slug}/')
    other_socket.scope['user'] = other_user
    other_connected, _ = await other_socket.connect()
    check('second courier socket connected', other_connected is True)
    if not (connected and other_connected):
        return
    await drain_initial(courier_socket, 'courier', 'deliveries')
    await drain_initial(other_socket, 'other courier', 'deliveries')

    member_socket = WebsocketCommunicator(app, f'/ws/store/{store.slug}/orders/')
    member_socket.scope['user'] = user
    member_connected, _ = await member_socket.connect()
    check('member socket connected for delivery events', member_connected is True)
    if member_connected:
        await drain_initial(member_socket, 'delivery panel member', 'orders', 'reservations')

    courier_order = (await database_sync_to_async(create_order)(
        store,
        items=[{'product_id': product.pk, 'quantity': 1, 'variant_id': None, 'option_ids': []}],
        order_type='delivery', payment_method='cod',
        customer_name='تست پیک وبسوکت', phone='09120000000', address='تهران',
        idempotency_key=f'ws-courier-{run}',
    ))[0]
    if member_connected:
        created_event = await member_socket.receive_json_from(timeout=8)
        check('member sees the delivery order created',
              created_event.get('type') == 'order.created', created_event)
    await database_sync_to_async(set_order_status)(
        courier_order, Order.Status.ACCEPTED,
    )
    if member_connected:
        accepted_event = await member_socket.receive_json_from(timeout=8)
        check('member sees acceptance before dispatch',
              accepted_event.get('type') == 'order.status_changed', accepted_event)
    await database_sync_to_async(assign_courier)(courier_order, courier)
    if member_connected:
        member_assigned = await member_socket.receive_json_from(timeout=8)
        check('panel member receives order.delivery_assigned',
              member_assigned.get('type') == 'order.delivery_assigned', member_assigned)
        check('assignment event carries courier name',
              bool(member_assigned.get('courier')), member_assigned)
        check('assignment event offers courier choices without phones',
              any(entry.get('id') == courier.pk and entry.get('name') == courier.name
                  for entry in member_assigned.get('couriers', []))
              and all('phone' not in entry for entry in member_assigned.get('couriers', [])),
              member_assigned.get('couriers'))
        check('assignment event marks the order dispatch-ready',
              member_assigned.get('dispatch_ready') is True
              and member_assigned.get('delivery_status') == Delivery.Status.ASSIGNED,
              member_assigned)
    assigned_event = await courier_socket.receive_json_from(timeout=8)
    check('courier receives delivery.assigned',
          assigned_event.get('type') == 'delivery.assigned', assigned_event)
    check('courier event carries order number',
          bool(assigned_event.get('order_no')), assigned_event)
    check('courier event has no customer details',
          not any(key in assigned_event
                  for key in ('phone', 'address', 'note', 'customer_name')),
          assigned_event)
    try:
        stray = await other_socket.receive_json_from(timeout=1)
        check("other courier doesn't receive the assignment", False, stray)
    except asyncio.TimeoutError:
        check("other courier doesn't receive the assignment", True)

    await database_sync_to_async(set_delivery_status)(
        courier_order, Delivery.Status.PICKED_UP,
    )
    progress_event = await courier_socket.receive_json_from(timeout=8)
    check('courier receives delivery.status_changed',
          progress_event.get('type') == 'delivery.status_changed', progress_event)
    if member_connected:
        member_event = await member_socket.receive_json_from(timeout=8)
        check('panel member receives order.delivery_status_changed',
              member_event.get('type') == 'order.delivery_status_changed', member_event)
        check('status event carries courier and Persian label',
              member_event.get('courier') == courier.name
              and member_event.get('delivery_status') == Delivery.Status.PICKED_UP
              and member_event.get('delivery_status_label') == str(Delivery.Status.PICKED_UP.label),
              member_event)
        check('status event has no address/note',
              'address' not in member_event and 'note' not in member_event,
              member_event)
        check('delivery event carries the next dispatch options',
              any(option.get('value') == Delivery.Status.IN_TRANSIT
                  and option.get('capability') == 'delivery.manage'
                  for option in member_event.get('delivery_options', [])),
              member_event.get('delivery_options'))

    # A terminal delivery is still broadcast so the courier can drop the card.
    await database_sync_to_async(set_delivery_status)(
        courier_order, Delivery.Status.CANCELLED,
    )
    terminal_event = await courier_socket.receive_json_from(timeout=8)
    check('courier receives a terminal delivery frame',
          terminal_event.get('type') == 'delivery.status_changed'
          and terminal_event.get('status') == Delivery.Status.CANCELLED,
          terminal_event)
    check('terminal frame marks the courier card hidden',
          terminal_event.get('courier_visible') is False, terminal_event)
    if member_connected:
        member_terminal = await member_socket.receive_json_from(timeout=8)
        check('panel member sees the cancelled delivery',
              member_terminal.get('type') == 'order.delivery_status_changed'
              and member_terminal.get('delivery_status') == Delivery.Status.CANCELLED,
              member_terminal)

    await courier_socket.disconnect()
    if member_connected:
        await member_socket.disconnect()
    try:
        await other_socket.disconnect()
    except asyncio.CancelledError:
        # The timeout probe above already cancelled this communicator's task.
        pass


asyncio.run(main())

live_js = (Path(__file__).resolve().parents[1] / 'static' / 'src'
           / 'dashboard-live.js').read_text(encoding='utf-8')
check('client applies payment frames in place',
      'payment.status_changed' in live_js
      and 'applyOrderPatch(data)' in live_js
      and 'live.snapshot' in live_js)
check('client never fetches or reloads for live data',
      'fetch(' not in live_js and 'window.location.reload' not in live_js)
check('client filters options by the viewer capability',
      'optionAllowed' in live_js
      and 'rebuildListForms' in live_js
      and 'rebuildDetailForms' in live_js
      and 'rebuildKitchenActions' in live_js
      and 'rebuildReservationForm' in live_js
      and 'patchDeliveryBoard' in live_js)

product.stock = original_stock
product.save(update_fields=['stock'])

NotificationLog.objects.filter(order__idempotency_key__startswith='ws-test-').delete()
cleaned = Order.objects.filter(idempotency_key__startswith='ws-test-').delete()[0]
cleaned += Reservation.objects.filter(customer_name='تست رزرو وبسوکت').delete()[0]
test_couriers = Courier.objects.filter(name__contains='وبسوکت')
test_phones = set(courier_phones) | set(
    test_couriers.values_list('phone', flat=True))
cleaned += test_couriers.delete()[0]
cleaned += get_user_model().objects.filter(phone__in=test_phones).delete()[0]
print(f'cleaned {cleaned} test record(s)')
print(f'{passed}/{passed + failed} checks passed')
sys.exit(1 if failed else 0)
