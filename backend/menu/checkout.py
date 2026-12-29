import json
from decimal import Decimal
from hashlib import sha256
from uuid import UUID

from django.conf import settings
from django.core import signing
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from .api import translations
from .cart import fetch_stops
from .iiko_pricing import catalog_variants, current_pricing, variant_label
from .iiko import IikoClient, IikoError
from .order_limits import OrderJsonParser, client_address, rate_limit

QUOTE_SALT = "menu.checkout.quote.v1"
QUOTE_AGE = 300


class StrictSerializer(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, dict) and set(data) - self.fields.keys():
            raise ValidationError("Unsupported fields.")
        return super().to_internal_value(data)


class JsonInteger(serializers.IntegerField):
    def to_internal_value(self, data):
        if type(data) is not int:
            self.fail("invalid")
        return super().to_internal_value(data)


class CheckoutLine(StrictSerializer):
    product_id = JsonInteger(min_value=1, max_value=2**63 - 1)
    variant_key = serializers.RegexField(r"\A[a-z0-9]+(?:[-_][a-z0-9]+)*\Z", max_length=40)
    quantity = JsonInteger(min_value=1, max_value=99)


class CheckoutInput(StrictSerializer):
    items = CheckoutLine(many=True, min_length=1, max_length=30)
    customer_name = serializers.CharField(max_length=80, required=False, allow_blank=True)
    comment = serializers.CharField(max_length=400, required=False, allow_blank=True)
    quote_token = serializers.CharField(max_length=4096, required=False)

    def validate_items(self, items):
        if len({(item["product_id"], item["variant_key"]) for item in items}) != len(items):
            raise ValidationError("Duplicate lines.")
        if sum(item["quantity"] for item in items) > 99:
            raise ValidationError("Quantity limit exceeded.")
        return items


def error(code, status):
    return Response({"status": code}, status=status)


class CheckoutRejected(Exception):
    def __init__(self, code, status):
        super().__init__(code)
        self.code = code
        self.status = status


def validate_checkout(data, *, client=None):
    catalog, external = current_pricing()
    if not catalog:
        raise CheckoutRejected("catalog_unavailable", 503)
    latest = external.snapshot
    org = latest.organization_id
    allowed = {
        (mapping.product_id, mapping.variant_key): (mapping, price)
        for mapping, price in catalog_variants(catalog, external)
    }
    rows = []
    total = Decimal("0")
    selected = []
    for line in data["items"]:
        offer = allowed.get((line["product_id"], line["variant_key"]))
        if not offer:
            raise CheckoutRejected("item_unavailable", 409)
        mapping, unit_price = offer
        selected.append(mapping)
        price = Decimal(unit_price)
        subtotal = price * line["quantity"]
        total += subtotal
        rows.append({**line, "name": translations(mapping.product, "name"),
                     "unit_price": str(price), "subtotal": str(subtotal),
                     **({"variant_label": label} if (label := variant_label(mapping)) else {})})
    try:
        terminal = UUID(settings.SHOPPING_CART_TERMINAL_GROUP_ID)
        stops = fetch_stops(org, terminal, client=client if client is not None else IikoClient(lambda *_: None, timeout=3))
    except (ValueError, IikoError):
        raise CheckoutRejected("terminal_unavailable", 503)
    require_current_prices(latest, selected, rows, catalog_id=catalog.pk)
    if any((mapping.product_uuid, None) in stops or (mapping.product_uuid, mapping.size_uuid) in stops
           for mapping in selected):
        raise CheckoutRejected("item_unavailable", 409)
    fingerprint = sorted([
        [row["product_id"], row["variant_key"], row["quantity"], row["unit_price"],
         str(mapping.product_uuid), str(mapping.size_uuid), mapping.updated_at.isoformat(), mapping.approved_external_digest]
        for row, mapping in zip(rows, selected)
    ])
    digest = sha256(json.dumps([latest.pk, fingerprint], separators=(",", ":")).encode()).hexdigest()
    return org, terminal, latest, rows, selected, total, digest


def require_current_prices(snapshot, mappings, rows, *, catalog_id=None):
    catalog, external = current_pricing()
    if (not catalog or external.snapshot.pk != snapshot.pk
            or (catalog_id is not None and catalog.pk != catalog_id)):
        raise CheckoutRejected("catalog_unavailable", 503)
    current = {
        (mapping.product_id, mapping.variant_key): (mapping.pk, mapping.updated_at, price)
        for mapping, price in catalog_variants(catalog, external)
    }
    for mapping, row in zip(mappings, rows):
        if current.get((mapping.product_id, mapping.variant_key)) != (
                mapping.pk, mapping.updated_at, Decimal(row["unit_price"])):
            raise CheckoutRejected("item_unavailable", 409)


def quote_matches(token, digest):
    if not token:
        return False
    try:
        return signing.loads(token, salt=QUOTE_SALT, max_age=QUOTE_AGE) == digest
    except signing.BadSignature:
        return False


@method_decorator(never_cache, name="dispatch")
class CheckoutValidationView(APIView):
    authentication_classes = ()
    permission_classes = (AllowAny,)
    renderer_classes = (JSONRenderer,)
    parser_classes = (OrderJsonParser,)

    def post(self, request):
        if not (settings.SHOPPING_CART_ENABLED and settings.CHECKOUT_ENABLED):
            return error("disabled", 404)
        if not rate_limit("checkout-ip", client_address(request), 60, 40):
            return error("rate_limited", 429)
        serializer = CheckoutInput(data=request.data)
        if not serializer.is_valid():
            return error("invalid_input", 400)
        data = serializer.validated_data
        try:
            _, _, _, rows, _, total, digest = validate_checkout(data)
        except CheckoutRejected as exc:
            return error(exc.code, exc.status)
        token = data.get("quote_token")
        state = "review"
        if token:
            state = "validated" if quote_matches(token, digest) else "review_again"
        if settings.ORDER_SUBMISSION_ENABLED and not request.session.get("order_session"):
            request.session["order_session"] = True
            request.session.save()
        # Sign a hash so the browser never receives supplier identities or PII.
        return Response({
            "status": state, "items": rows, "total": str(total), "currency": "UZS",
            "quote_token": signing.dumps(digest, salt=QUOTE_SALT),
        })
