from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
from ipaddress import ip_address
from time import time

from django.conf import settings
from django.db.models import F
from rest_framework.exceptions import APIException
from rest_framework.parsers import JSONParser

from .models import OrderRateBucket


class PayloadTooLarge(APIException):
    status_code = 413
    default_detail = "Request is too large."


class OrderJsonParser(JSONParser):
    def parse(self, stream, media_type=None, parser_context=None):
        value = stream.read(16385)
        if len(value) > 16384:
            raise PayloadTooLarge()
        return super().parse(BytesIO(value), media_type, parser_context)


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
