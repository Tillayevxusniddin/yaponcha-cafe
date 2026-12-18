from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
from ipaddress import ip_address
from time import time
from unicodedata import category, bidirectional
from uuid import UUID

from django.conf import settings
from django.db.models import Exists, F, OuterRef, Q
from django.db.models.functions import Now
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import APIException
from rest_framework.parsers import JSONParser
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from .checkout import CheckoutInput, CheckoutRejected, error
from .iiko import IikoError
from .management_api import permitted
from .models import IikoTableReservation, Order, OrderRateBucket
from .order_service import reconcile, refresh_admin_pos_status, submission_enabled, submit_order


class PayloadTooLarge(APIException):
    status_code = 413
    default_detail = "Request is too large."


class OrderJsonParser(JSONParser):
    def parse(self, stream, media_type=None, parser_context=None):
        value = stream.read(16385)
        if len(value) > 16384:
            raise PayloadTooLarge()
        return super().parse(BytesIO(value), media_type, parser_context)


class OrderInput(CheckoutInput):
    quote_token = serializers.CharField(max_length=4096)
    idempotency_key = serializers.UUIDField()
    authorization_grant = serializers.CharField(max_length=2048, required=False)
    after_order_key = serializers.UUIDField(required=False)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        for field in ("customer_name", "comment"):
            value = attrs.get(field, "")
            if any((category(char) == "Cc" and char not in "\t\r\n")
                   or bidirectional(char) in {"LRE", "RLE", "LRO", "RLO", "PDF", "LRI", "RLI", "FSI", "PDI"}
                   for char in value):
                raise serializers.ValidationError({field: "Unsupported control character."})
            attrs[field] = " ".join(value.split())
        return attrs

    def validate_idempotency_key(self, value):
        if value.version != 4:
            raise serializers.ValidationError("Use a random UUID v4.")
        return value


def client_address(request):
    try:
        peer = str(ip_address(request.META.get("REMOTE_ADDR", "")))
    except ValueError:
        return "unknown"
    if peer in settings.ORDER_TRUSTED_PROXY_IPS:
        try:
            return str(ip_address(request.META.get("HTTP_X_REAL_IP", "")))
        except ValueError:
            pass
    return peer


def rate_limit(scope, identity, window, limit):
    bucket = int(time()) // window
    key = f"order-rate:{scope}:{window}:{bucket}:{sha256(identity.encode()).hexdigest()}"
    expires = datetime.fromtimestamp((bucket + 1) * window, tz=timezone.utc)
    OrderRateBucket.objects.get_or_create(key=key, defaults={"expires_at": expires})
    return bool(OrderRateBucket.objects.filter(key=key, count__lt=limit).update(count=F("count") + 1))


def public_data(order):
    return {
        "number": order.public_number, "status": order.status, "currency": order.currency,
        "total": str(order.total_amount),
        "reason": order.error_code if order.error_code in {"no_available_tables", "review_again"} else None,
        "items": [{
            "product_id": line.product_id, "name": line.product_name, "variant_key": line.variant_key,
            "quantity": line.quantity, "unit_price": str(line.unit_price),
        } for line in order.items.all()],
    }


def with_reservation_state(orders):
    reservations = IikoTableReservation.objects.filter(
        attempt_uuid=OuterRef("order_uuid"), organization_id=OuterRef("organization_id"),
        terminal_group_id=OuterRef("terminal_group_id"), table_uuid=OuterRef("table_uuid"),
    ).filter(Q(protected=True) | Q(expires_at__gt=Now()))
    return orders.annotate(reservation_blocks_table=Exists(reservations))


def staff_data(order):
    return {**public_data(order), "id": order.pk, "created_at": order.created_at,
            "table_uuid": order.table_uuid, "correlation_id": order.correlation_id,
            "error_code": order.error_code, "last_checked_at": order.last_checked_at,
            "pos_status": order.pos_status, "pos_status_checked_at": order.pos_status_checked_at,
            "reservation_blocks_table": order.reservation_blocks_table}


@method_decorator(never_cache, name="dispatch")
class PublicOrderView(APIView):
    authentication_classes = ()
    parser_classes = (OrderJsonParser,)
    renderer_classes = (JSONRenderer,)

    def post(self, request):
        if not submission_enabled():
            return error("disabled", 404)
        if not rate_limit("post-ip", client_address(request), 10, 8) or not rate_limit(
            "post-ip", client_address(request), 60, 30,
        ):
            return error("rate_limited", 429)
        if not request.session.session_key:
            request.session["order_session"] = True
            request.session.save()
        if not rate_limit("post-session", request.session.session_key, 10, 4) or not rate_limit(
            "post-session", request.session.session_key, 60, 12,
        ):
            return error("rate_limited", 429)
        serializer = OrderInput(data=request.data)
        if not serializer.is_valid():
            return error("invalid_input", 400)
        try:
            order = submit_order(serializer.validated_data, session_key=request.session.session_key)
        except CheckoutRejected as exc:
            return error(exc.code, exc.status)
        return Response(public_data(order), status=202 if order.status in ("pending", "submitting", "processing") else 200)


@method_decorator(never_cache, name="dispatch")
class PublicOrderStatusView(APIView):
    authentication_classes = ()
    renderer_classes = (JSONRenderer,)

    def get(self, request):
        if not rate_limit("status-ip", client_address(request), 60, 90):
            return error("rate_limited", 429)
        try:
            token = UUID(request.headers.get("X-Order-Token", ""))
        except ValueError:
            return error("not_found", 404)
        order = Order.objects.filter(idempotency_key=token).first()
        if not order:
            return error("not_found", 404)
        if order.status in (Order.Status.PENDING, Order.Status.SUBMITTING, Order.Status.PROCESSING):
            order = reconcile(order.pk)
        return Response(public_data(order))


@method_decorator(never_cache, name="dispatch")
class AdminOrdersView(APIView):
    authentication_classes = (SessionAuthentication,)
    renderer_classes = (JSONRenderer,)

    def get(self, request):
        if not permitted(request.user, Order, "view"):
            return error("forbidden", 403)
        orders = with_reservation_state(Order.objects.order_by("-created_at").prefetch_related("items"))
        status = request.query_params.get("status", "")
        number = request.query_params.get("q", "").strip()[:24]
        if status:
            orders = orders.filter(status=status)
        if number:
            orders = orders.filter(public_number__icontains=number)
        return Response([staff_data(order) for order in orders[:50]])

class AdminOrderReconcileView(AdminOrdersView):
    http_method_names = ["post", "options"]

    def post(self, request, pk):
        if not permitted(request.user, Order, "view") or not permitted(request.user, Order, "reconcile"):
            return error("forbidden", 403)
        order = Order.objects.filter(pk=pk).first()
        if order is None:
            return error("not_found", 404)
        try:
            refreshed = refresh_admin_pos_status(order)
            return Response(staff_data(with_reservation_state(Order.objects.all()).get(pk=refreshed.pk)))
        except IikoError:
            return error("pos_status_unavailable", 503)
