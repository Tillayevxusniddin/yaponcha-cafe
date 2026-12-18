import logging
import secrets
from datetime import timedelta
from math import isfinite
from uuid import uuid4

from django.db import transaction
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from .checkout import CheckoutInput, CheckoutRejected, StrictSerializer, error
from .management_api import permitted
from .models import OrderSecurityAudit, OrderSecurityPolicy
from .order_api import OrderJsonParser, client_address, rate_limit
from .order_security import (
    current_policy, hash_pin, issue_grant, location_configured, pin_status, require_policy,
    valid_pin, verify_location, verify_quote_signature,
)
from .order_service import submission_enabled

logger = logging.getLogger(__name__)


class JsonCoordinate(serializers.FloatField):
    def to_internal_value(self, data):
        if type(data) not in (int, float):
            self.fail("invalid")
        try:
            numeric = float(data)
        except OverflowError:
            self.fail("invalid")
        if not isfinite(numeric):
            self.fail("invalid")
        return super().to_internal_value(numeric)


class AuthorizationInput(CheckoutInput):
    after_order_key = serializers.UUIDField(required=False)
    quote_token = serializers.CharField(max_length=4096)
    pin = serializers.RegexField(r"\A[0-9]{4}\Z", trim_whitespace=False)
    latitude = JsonCoordinate(min_value=-90, max_value=90)
    longitude = JsonCoordinate(min_value=-180, max_value=180)
    accuracy = JsonCoordinate(min_value=0)
    measured_at = JsonCoordinate(min_value=0)


@method_decorator(never_cache, name="dispatch")
class OrderAuthorizationView(APIView):
    authentication_classes = ()
    permission_classes = (AllowAny,)
    parser_classes = (OrderJsonParser,)
    renderer_classes = (JSONRenderer,)

    def post(self, request):
        if not submission_enabled():
            return error("disabled", 404)
        peer = client_address(request)
        if not rate_limit("order-access-ip", peer, 60, 12):
            logger.info("order_access result=rate_limited")
            return error("rate_limited", 429)
        session = request.session.session_key
        if not session or not request.session.get("order_session"):
            return error("review_again", 409)
        if not rate_limit("order-access-session", session, 60, 5):
            logger.info("order_access result=rate_limited")
            return error("rate_limited", 429)
        serializer = AuthorizationInput(data=request.data)
        if not serializer.is_valid():
            return error("pin_required" if "pin" in serializer.errors else "location_invalid", 400)
        data = serializer.validated_data
        policy = current_policy()
        now = timezone.now()
        try:
            verify_quote_signature(data["quote_token"])
            require_policy(policy, now)
            expires = verify_location(policy, data, now)
            if not valid_pin(data["pin"], policy):
                raise CheckoutRejected("pin_invalid", 403)
        except CheckoutRejected as exc:
            logger.info("order_access result=%s", exc.code)
            return error(exc.code, exc.status)
        return Response({"authorization_grant": issue_grant(data, session, policy, expires)})


class PinInput(StrictSerializer):
    pin = serializers.RegexField(r"\A[0-9]{4}\Z", required=False, trim_whitespace=False)
    hours = serializers.ChoiceField(choices=(24, 48, 72))


class PolicyInput(StrictSerializer):
    latitude = serializers.DecimalField(max_digits=9, decimal_places=6, min_value=-90, max_value=90, allow_null=True)
    longitude = serializers.DecimalField(max_digits=9, decimal_places=6, min_value=-180, max_value=180, allow_null=True)
    radius_m = serializers.IntegerField(min_value=1, max_value=500)
    max_accuracy_m = serializers.IntegerField(min_value=1, max_value=200)
    location_enabled = serializers.BooleanField()

    def validate(self, attrs):
        present = (attrs["latitude"] is not None, attrs["longitude"] is not None)
        if present[0] != present[1] or (attrs["location_enabled"] and not all(present)):
            raise serializers.ValidationError("Enter both cafe coordinates.")
        return attrs


def policy_response(policy):
    policy = policy or OrderSecurityPolicy()
    return {
        "pin_status": pin_status(policy, timezone.now()), "pin_created_at": policy.pin_created_at,
        "pin_expires_at": policy.pin_expires_at,
        "latitude": policy.latitude, "longitude": policy.longitude,
        "radius_m": policy.radius_m, "max_accuracy_m": policy.max_accuracy_m,
        "location_enabled": policy.location_enabled, "location_configured": location_configured(policy),
        "audit": [{"event": row.event, "actor": row.actor.get_username() if row.actor else None,
                   "created_at": row.created_at}
                  for row in OrderSecurityAudit.objects.select_related("actor").order_by("-created_at")[:20]],
    }


@method_decorator(never_cache, name="dispatch")
class AdminOrderSecurityView(APIView):
    authentication_classes = (SessionAuthentication,)
    parser_classes = (OrderJsonParser,)
    renderer_classes = (JSONRenderer,)

    def get(self, request):
        if not permitted(request.user, OrderSecurityPolicy, "view"):
            return error("forbidden", 403)
        return Response(policy_response(current_policy()))

    def put(self, request):
        if not all(permitted(request.user, OrderSecurityPolicy, action) for action in ("view", "change")):
            return error("forbidden", 403)
        serializer = PolicyInput(data=request.data)
        if not serializer.is_valid():
            return error("invalid_input", 400)
        with transaction.atomic():
            policy, _ = OrderSecurityPolicy.objects.select_for_update().get_or_create(pk=1)
            if any(getattr(policy, field) != value for field, value in serializer.validated_data.items()):
                for field, value in serializer.validated_data.items():
                    setattr(policy, field, value)
                policy.version = uuid4()
                policy.save()
                OrderSecurityAudit.objects.create(actor=request.user, event="policy_changed")
        return Response(policy_response(policy))


@method_decorator(never_cache, name="dispatch")
class AdminOrderPinView(AdminOrderSecurityView):
    http_method_names = ["post", "options"]

    def post(self, request):
        if (not permitted(request.user, OrderSecurityPolicy, "view")
                or not request.user.has_perm("menu.rotate_order_pin")):
            return error("forbidden", 403)
        serializer = PinInput(data=request.data)
        if not serializer.is_valid():
            return error("invalid_input", 400)
        with transaction.atomic():
            policy, _ = OrderSecurityPolicy.objects.select_for_update().get_or_create(pk=1)
            pin = serializer.validated_data.get("pin")
            if pin is not None and policy.pin_hash and valid_pin(pin, policy):
                return error("pin_reused", 409)
            if pin is None:
                while True:
                    pin = f"{secrets.randbelow(10000):04d}"
                    if not policy.pin_hash or not valid_pin(pin, policy):
                        break
            now = timezone.now()
            policy.pin_hash, policy.pin_generation = hash_pin(pin), uuid4()
            policy.pin_created_at = now
            policy.pin_expires_at = now + timedelta(hours=serializer.validated_data["hours"])
            policy.save()
            OrderSecurityAudit.objects.create(actor=request.user, event="pin_rotated")
        return Response({**policy_response(policy), "new_pin": pin})
