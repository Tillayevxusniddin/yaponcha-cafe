import json
import math
from hashlib import sha256
from uuid import UUID, uuid4

from django.contrib.auth.hashers import check_password, make_password
from django.core import signing
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .checkout import CheckoutRejected, QUOTE_AGE, QUOTE_SALT
from .models import OrderSecurityPolicy

PROOF_SECONDS = 60
GRANT_SALT = "menu.order.access.v1"


def current_policy(*, lock=False):
    policies = OrderSecurityPolicy.objects
    if lock:
        policies = policies.select_for_update()
    return policies.filter(pk=1).first()


def location_configured(policy):
    return bool(policy and policy.location_enabled and policy.latitude is not None and policy.longitude is not None)


def pin_status(policy, now):
    if not policy or not policy.pin_hash or not policy.pin_expires_at:
        return "not_configured"
    return "active" if policy.pin_expires_at > now else "expired"


def require_policy(policy, now):
    status = pin_status(policy, now)
    if status == "expired":
        raise CheckoutRejected("pin_expired", 403)
    if status != "active" or not location_configured(policy):
        raise CheckoutRejected("order_security_unavailable", 503)


def pin_secret(pin):
    return salted_hmac("menu.order.pin.v1", pin, algorithm="sha256").hexdigest()


def hash_pin(pin):
    return make_password(pin_secret(pin))


def valid_pin(pin, policy):
    return check_password(pin_secret(pin), policy.pin_hash)


def distance_m(latitude, longitude, cafe_latitude, cafe_longitude):
    lat, cafe_lat = map(math.radians, (latitude, cafe_latitude))
    delta_lon = math.radians(longitude - cafe_longitude)
    a = math.sin((lat - cafe_lat) / 2) ** 2 + math.cos(lat) * math.cos(cafe_lat) * math.sin(delta_lon / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(max(0, min(1, a))))


def verify_location(policy, data, now):
    latitude, longitude = data["latitude"], data["longitude"]
    accuracy = data["accuracy"]
    observed = data["measured_at"] / 1000
    if (not all(math.isfinite(x) for x in (latitude, longitude, accuracy, observed))
            or not -90 <= latitude <= 90 or not -180 <= longitude <= 180 or accuracy <= 0):
        raise CheckoutRejected("location_invalid", 400)
    current = now.timestamp()
    if observed > current + 5 or current - observed >= PROOF_SECONDS:
        raise CheckoutRejected("location_stale", 403)
    if accuracy > policy.max_accuracy_m:
        raise CheckoutRejected("location_inaccurate", 403)
    distance = distance_m(latitude, longitude, float(policy.latitude), float(policy.longitude))
    if distance > policy.radius_m:
        raise CheckoutRejected("outside_cafe", 403)
    if distance + accuracy > policy.radius_m:
        raise CheckoutRejected("location_inaccurate", 403)
    return int(min(observed, current) + PROOF_SECONDS)


def session_digest(session_key):
    return sha256(session_key.encode()).hexdigest()


def cart_identity(data):
    return sorted((line["product_id"], line["variant_key"], line["quantity"]) for line in data["items"])


def quote_binding(data):
    binding = [data["quote_token"], cart_identity(data)]
    if data.get("after_order_key"):
        binding.append(str(data["after_order_key"]))
    return sha256(json.dumps(binding, separators=(",", ":")).encode()).hexdigest()


def issue_grant(data, session_key, policy, expires):
    return signing.dumps({
        "id": str(uuid4()), "session": session_digest(session_key), "quote": quote_binding(data),
        "version": str(policy.version), "pin": str(policy.pin_generation), "expires": expires,
    }, salt=GRANT_SALT)


def grant_id(data, session_key, *, lock=False):
    if not session_key or not data.get("authorization_grant"):
        raise CheckoutRejected("authorization_required", 403)
    try:
        claim = signing.loads(data["authorization_grant"], salt=GRANT_SALT, max_age=PROOF_SECONDS)
        nonce = UUID(claim["id"])
        if claim["session"] != session_digest(session_key) or claim["quote"] != quote_binding(data):
            raise ValueError
    except (signing.BadSignature, KeyError, ValueError, TypeError):
        raise CheckoutRejected("authorization_required", 403) from None
    policy = current_policy(lock=lock)
    now = timezone.now()
    require_policy(policy, now)
    if (claim["version"] != str(policy.version) or claim["pin"] != str(policy.pin_generation)
            or claim["expires"] <= now.timestamp()):
        raise CheckoutRejected("authorization_required", 403)
    return nonce


def verify_quote_signature(token):
    try:
        signing.loads(token, salt=QUOTE_SALT, max_age=QUOTE_AGE)
    except signing.BadSignature:
        raise CheckoutRejected("review_again", 409) from None
