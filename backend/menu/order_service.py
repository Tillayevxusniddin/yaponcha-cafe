import json
import logging
import secrets
from contextlib import contextmanager
from datetime import timedelta
from hashlib import sha256
from uuid import UUID

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from .checkout import CheckoutRejected, quote_matches, require_current_prices, validate_checkout
from .iiko import IikoClient, IikoError, IikoRateLimited
from .iiko_catalog import catalog_uuid
from .iiko_external_menu import object_list
from .iiko_tables import NoAvailableTables, reserve_table, table_availability, table_occupancy
from .models import IikoTableReservation, Order, OrderItem
from .order_security import cart_identity, grant_id

S = Order.Status
TRANSITIONS = {
    S.PENDING: {S.SUBMITTING, S.FAILED},
    S.SUBMITTING: {S.PROCESSING, S.CONFIRMED, S.FAILED, S.UNKNOWN},
    S.PROCESSING: {S.CONFIRMED, S.FAILED, S.UNKNOWN},
    S.UNKNOWN: {S.CONFIRMED, S.FAILED},
}
STALE_ATTEMPT = timedelta(seconds=90)
RECONCILE_LEASE = timedelta(seconds=45)
DUPLICATE_WINDOW = timedelta(seconds=90)
logger = logging.getLogger(__name__)


def submission_enabled():
    return settings.SHOPPING_CART_ENABLED and settings.CHECKOUT_ENABLED and settings.ORDER_SUBMISSION_ENABLED


def request_fingerprint(data):
    return sha256(json.dumps([cart_identity(data), data.get("customer_name", ""), data.get("comment", "")],
                             ensure_ascii=False).encode()).hexdigest()


def transition(order, target, *, code="", correlation=None):
    if target not in TRANSITIONS.get(order.status, set()):
        raise ValueError("Invalid order transition")
    now = timezone.now()
    order.status = target
    order.error_code = code
    if correlation:
        order.correlation_id = correlation
    if target == S.SUBMITTING:
        order.submitted_at = now
    if target == S.CONFIRMED:
        order.confirmed_at = now
    order.save()
    logger.info("Website order %s transitioned to %s (%s)", order.public_number, target, code)
    reservations = IikoTableReservation.objects.filter(attempt_uuid=order.order_uuid)
    if target == S.FAILED:
        reservations.delete()


def order_payload(order):
    comment = "YAPONCHA WEBSITE #" + order.public_number
    if order.comment:
        comment += " — " + " ".join(order.comment.split())
    items = []
    for line in order.items.all():
        item = {"type": "Product", "productId": str(line.product_uuid), "amount": line.quantity}
        if line.size_uuid:
            item["productSizeId"] = str(line.size_uuid)
        items.append(item)
    # TableOrder has externalNumber; the RU schema only defines comment on items.
    items[0]["comment"] = comment.encode("utf-16-le")[:510].decode("utf-16-le", "ignore")
    return {
        "organizationId": str(order.organization_id), "terminalGroupId": str(order.terminal_group_id),
        "createOrderSettings": {"checkStopList": True, "servicePrint": True},
        "order": {"id": str(order.order_uuid), "externalNumber": order.public_number,
                  "tableIds": [str(order.table_uuid)], "orderTypeId": str(order.order_type_id), "items": items},
    }


def read_state(info, order, *, verify_table=False):
    if (not isinstance(info, dict) or catalog_uuid(info.get("id")) != order.order_uuid
            or catalog_uuid(info.get("organizationId")) != order.organization_id):
        raise IikoError("Order identity mismatch")
    state = info.get("creationStatus")
    if state not in ("InProgress", "Success", "Error", "Cancelled"):
        raise IikoError("Unknown order creation status")
    if state == "Success" and verify_table:
        detail = info.get("order")
        if not isinstance(detail, dict) or not isinstance(detail.get("tableIds"), list):
            raise IikoError("Order table not verified")
        if (catalog_uuid(detail.get("terminalGroupId")) != order.terminal_group_id
                or order.table_uuid not in {catalog_uuid(value) for value in detail["tableIds"]}):
            raise IikoError("Order table mismatch")
    return state


def lookup_order(client, order):
    orders = object_list(client.order_by_id(order.organization_id, order.order_uuid), "orders")
    if not orders:
        return None
    if len(orders) != 1:
        raise IikoError("Expected one order")
    return orders[0]


def lookup_state(client, order):
    info = lookup_order(client, order)
    return read_state(info, order, verify_table=True) if info is not None else None


@contextmanager
def reconcile_lock(order_id):
    lock_name = f"iiko-reconcile:{order_id}"
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(hashtextextended(%s, 0))", [lock_name])
        acquired = cursor.fetchone()[0]
    try:
        yield acquired
    finally:
        if acquired:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", [lock_name])


def confirmed_pos_status(order, client):
    info = lookup_order(client, order)
    if info is None or read_state(info, order, verify_table=True) != "Success":
        raise IikoError("Confirmed order was not verified")
    detail = info["order"]
    if len(detail["tableIds"]) != 1:
        raise IikoError("Unexpected tables on website order")
    status = detail.get("status")
    if status not in {"New", "Bill", "Closed", "Deleted"}:
        raise IikoError("Unknown POS order status")
    return status


def confirmed_reservation_evidence(order, client):
    status = confirmed_pos_status(order, client)
    tables, occupied, occupants = table_occupancy(order.organization_id, order.terminal_group_id, client=client)
    if order.table_uuid not in tables:
        raise IikoError("Order table is not available in the verified terminal scope")
    if status in {"Closed", "Deleted"}:
        safe_to_release = order.table_uuid not in occupied
    else:
        safe_to_release = order.table_uuid in occupants.get(order.order_uuid, ())
    return status, safe_to_release


def review_confirmed_reservation(order_id, now, *, client=None):
    with reconcile_lock(order_id) as acquired:
        if not acquired:
            return False
        order = Order.objects.get(pk=order_id)
        if order.status != S.CONFIRMED:
            return False
        candidates = IikoTableReservation.objects.filter(
            attempt_uuid=order.order_uuid, organization_id=order.organization_id, terminal_group_id=order.terminal_group_id,
            table_uuid=order.table_uuid, protected=True, expires_at__lte=now,
        )
        if not candidates.exists():
            return False
        client = client if client is not None else IikoClient(lambda *_: None, timeout=3)
        try:
            pos_status, released = confirmed_reservation_evidence(order, client)
        except IikoError as exc:
            delay = exc.retry_after if isinstance(exc, IikoRateLimited) else None
            candidates.update(expires_at=timezone.now() + timedelta(seconds=max(300, delay or 0)))
            raise
        with transaction.atomic():
            current = Order.objects.select_for_update().get(pk=order_id)
            identity_fields = ("order_uuid", "organization_id", "terminal_group_id", "table_uuid", "status")
            if any(getattr(current, field) != getattr(order, field) for field in identity_fields):
                return False
            checked = timezone.now()
            current.pos_status, current.pos_status_checked_at = pos_status, checked
            current.save(update_fields=("pos_status", "pos_status_checked_at"))
            if released:
                # A concurrent allocator may have observed an older POS response.
                return bool(candidates.update(protected=False, expires_at=checked + timedelta(minutes=2)))
            candidates.update(expires_at=checked + timedelta(minutes=5))
            return False


def reconcile(order_id, *, client=None):
    with reconcile_lock(order_id) as acquired:
        if not acquired:
            return Order.objects.get(pk=order_id)
        return reconcile_claimed(order_id, client=client)


def refresh_admin_pos_status(order, *, client=None):
    if order.status != S.CONFIRMED:
        return reconcile(order.pk, client=client)
    with reconcile_lock(order.pk) as acquired:
        if not acquired:
            return order
        client = client if client is not None else IikoClient(lambda *_: None, timeout=3)
        order.pos_status = confirmed_pos_status(order, client)
        order.pos_status_checked_at = timezone.now()
        order.save(update_fields=("pos_status", "pos_status_checked_at"))
        return order


def reconcile_claimed(order_id, *, client=None):
    # Claim status checks before leaving the transaction, even across workers.
    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=order_id)
        now = timezone.now()
        if order.status == S.PENDING and now - order.created_at >= STALE_ATTEMPT:
            transition(order, S.FAILED, code="abandoned_before_submission")
        if order.status == S.SUBMITTING and now - order.submitted_at >= STALE_ATTEMPT:
            transition(order, S.UNKNOWN, code="submit_unverified")
        if order.status not in (S.PROCESSING, S.UNKNOWN):
            return order
        if ((order.next_check_at and order.next_check_at > now)
                or (order.reconcile_lease_until and order.reconcile_lease_until > now)):
            return order
        order.last_checked_at = now
        order.reconcile_lease_until = now + RECONCILE_LEASE
        order.reconcile_attempts += 1
        order.save(update_fields=("last_checked_at", "reconcile_lease_until", "reconcile_attempts", "updated_at"))
    command = state = None
    retry_after = 0
    try:
        client = client if client is not None else IikoClient(lambda *_: None, timeout=3)
        if order.correlation_id:
            try:
                command = client.command_status(order.organization_id, order.correlation_id).get("state")
            except IikoRateLimited:
                raise
            except IikoError:
                pass
        if command != "InProgress" or now - order.submitted_at >= STALE_ATTEMPT:
            state = lookup_state(client, order)
    except IikoRateLimited as exc:
        retry_after = exc.retry_after or 60
    except IikoError:
        pass
    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=order_id)
        if order.status not in (S.PROCESSING, S.UNKNOWN) or order.last_checked_at != now:
            return order
        order.reconcile_lease_until = None
        backoff = min(300, 5 * 2 ** min(order.reconcile_attempts - 1, 6))
        order.next_check_at = timezone.now() + timedelta(seconds=max(backoff, retry_after))
        order.reconcile_rate_limited = bool(retry_after)
        order.save(update_fields=("reconcile_lease_until", "next_check_at", "updated_at"))
        if state == "Success":
            transition(order, S.CONFIRMED)
        elif state in ("Error", "Cancelled"):
            transition(order, S.FAILED, code="pos_rejected")
        elif order.status == S.PROCESSING and now - order.submitted_at >= STALE_ATTEMPT:
            transition(order, S.UNKNOWN, code="status_unverified")
        return order


def submit_order(data, *, client=None, session_key=None):
    if not submission_enabled():
        raise CheckoutRejected("disabled", 404)
    fingerprint = request_fingerprint(data)
    key = data["idempotency_key"]
    session_digest = sha256(session_key.encode()).hexdigest() if session_key else ""
    cart_digest = sha256(json.dumps(cart_identity(data)).encode()).hexdigest()
    existing = Order.objects.filter(idempotency_key=key).first()
    if existing:
        if existing.request_fingerprint != fingerprint:
            raise CheckoutRejected("idempotency_conflict", 409)
        return existing
    grant_id(data, session_key)
    try:
        order_type = UUID(settings.IIKO_TABLE_ORDER_TYPE_ID)
        client = client if client is not None else IikoClient(lambda *_: None, timeout=6)
    except (ValueError, IikoError):
        raise CheckoutRejected("terminal_unavailable", 503)
    org, terminal, snapshot, rows, mappings, amount, digest = validate_checkout(data, client=client)
    if not quote_matches(data["quote_token"], digest):
        raise CheckoutRejected("review_again", 409)
    with transaction.atomic():
        access_grant = grant_id(data, session_key, lock=True)
        # The policy lock serializes consumption and policy/PIN changes.
        existing = Order.objects.filter(idempotency_key=key).first()
        if existing:
            if existing.request_fingerprint != fingerprint:
                raise CheckoutRejected("idempotency_conflict", 409)
            return existing
        if Order.objects.filter(access_grant_id=access_grant).exists():
            raise CheckoutRejected("authorization_required", 403)
        if session_digest:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                               [f"iiko-submit:{session_digest}:{cart_digest}"])
            duplicates = Order.objects.filter(submission_session_digest=session_digest,
                                              cart_digest=cart_digest).exclude(idempotency_key=key)
            if duplicates.filter(status__in=(S.PENDING, S.SUBMITTING, S.PROCESSING, S.UNKNOWN)).exists():
                raise CheckoutRejected("duplicate_cart", 409)
            latest_confirmation = duplicates.filter(
                status=S.CONFIRMED, created_at__gte=timezone.now() - DUPLICATE_WINDOW,
            ).order_by("-pk").values_list("idempotency_key", flat=True).first()
            # A deliberate new checkout can follow the latest confirmed order once.
            if latest_confirmation and latest_confirmation != data.get("after_order_key"):
                raise CheckoutRejected("duplicate_cart", 409)
        order, created = Order.objects.get_or_create(idempotency_key=key, defaults={
            "public_number": secrets.token_hex(8).upper(), "request_fingerprint": fingerprint,
            "organization_id": org, "terminal_group_id": terminal, "order_type_id": order_type,
            "customer_name": data.get("customer_name", ""), "comment": data.get("comment", ""),
            "total_amount": amount, "submission_session_digest": session_digest, "cart_digest": cart_digest,
            "access_grant_id": access_grant,
        })
        if not created:
            if order.request_fingerprint != fingerprint:
                raise CheckoutRejected("idempotency_conflict", 409)
            return order
        OrderItem.objects.bulk_create([
            OrderItem(order=order, product=mapping.product, product_name=row["name"],
                      variant_key=mapping.variant_key, product_uuid=mapping.product_uuid, size_uuid=mapping.size_uuid,
                      quantity=row["quantity"], unit_price=row["unit_price"], total_price=row["subtotal"],
                      mapping_version=mapping.updated_at, approved_digest=mapping.approved_external_digest,
                      external_snapshot=snapshot)
            for row, mapping in zip(rows, mappings)
        ])
    # No locks or transactions around read-only iiko calls or the create call.
    try:
        table = reserve_table(org, terminal, order.order_uuid, client=client)
        # Recheck approval, price and stop-list after table selection.
        _, _, refreshed, _, current_mappings, _, digest = validate_checkout(data, client=client)
        if (refreshed.pk != snapshot.pk or not quote_matches(data["quote_token"], digest)
                or [(m.updated_at, m.approved_external_digest) for m in current_mappings] !=
                [(m.updated_at, m.approved_external_digest) for m in mappings]):
            raise CheckoutRejected("review_again", 409)
        tables, occupied = table_availability(org, terminal, client=client)
        if table not in tables or table in occupied:
            raise NoAvailableTables("Table became occupied")
        if not quote_matches(data["quote_token"], digest):
            raise CheckoutRejected("review_again", 409)
    except (IikoError, CheckoutRejected) as exc:
        with transaction.atomic():
            order = Order.objects.select_for_update().get(pk=order.pk)
            if order.status == S.PENDING:
                code = exc.code if isinstance(exc, CheckoutRejected) else (
                    "no_available_tables" if isinstance(exc, NoAvailableTables) else "terminal_unavailable"
                )
                transition(order, S.FAILED, code=code)
        return order
    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=order.pk)
        if order.status != S.PENDING:
            IikoTableReservation.objects.filter(attempt_uuid=order.order_uuid, protected=False).delete()
            return order
        try:
            require_current_prices(snapshot, mappings, rows)
            grant_id(data, session_key, lock=True)
        except CheckoutRejected as exc:
            transition(order, S.FAILED, code=exc.code)
            return order
        if not IikoTableReservation.objects.filter(
            attempt_uuid=order.order_uuid, table_uuid=table, expires_at__gt=timezone.now(),
        ).update(protected=True):
            transition(order, S.FAILED, code="reservation_expired")
            return order
        order.table_uuid = table
        transition(order, S.SUBMITTING)
    try:
        response = client.create_table_order(order_payload(order))
        correlation = catalog_uuid(response.get("correlationId"))
        state = read_state(response.get("orderInfo"), order)
    except (IikoError, OSError):
        with transaction.atomic():
            order = Order.objects.select_for_update().get(pk=order.pk)
            if order.status == S.SUBMITTING:
                transition(order, S.UNKNOWN, code="submit_unverified")
        return order
    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=order.pk)
        if order.status == S.SUBMITTING:
            if state in ("Error", "Cancelled"):
                transition(order, S.FAILED, code="pos_rejected", correlation=correlation)
            else:
                transition(order, S.PROCESSING, correlation=correlation)
    # One bounded verification here. Later calls are read-only and rate limited.
    if order.status == S.PROCESSING and state == "Success":
        return reconcile(order.pk, client=client)
    return order
