from uuid import UUID

from django.conf import settings
from django.core.cache import cache
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from .iiko import IikoClient, IikoError
from .iiko_catalog import catalog_uuid
from .iiko_external_menu import object_list
from .iiko_pricing import catalog_variants, current_pricing, variant_label


def require_live_terminal(organization, terminal, client):
    health = client.terminal_health(str(organization), str(terminal))
    statuses = object_list(health, "isAliveStatus")
    if len(statuses) != 1:
        raise IikoError("Terminal holati tasdiqlanmadi.")
    status = statuses[0]
    if (catalog_uuid(status.get("organizationId")) != organization
            or catalog_uuid(status.get("terminalGroupId")) != terminal or status.get("isAlive") is not True):
        raise IikoError("Terminal faol emas.")

def fetch_stops(organization, terminal, *, client=None):
    client = client if client is not None else IikoClient(lambda *_: None)
    require_live_terminal(organization, terminal, client)
    stop_data = client.stop_lists(str(organization), str(terminal), return_size=True)
    groups = object_list(stop_data, "terminalGroupStopLists")
    if len(groups) > 1:
        raise IikoError("Stop-list tashkiloti noaniq.")
    if not groups:
        return set()
    group = groups[0]
    if catalog_uuid(group.get("organizationId")) != organization:
        raise IikoError("Stop-list tashkiloti mos emas.")
    terminals = object_list(group, "items")
    if len(terminals) > 1:
        raise IikoError("Stop-list terminal guruhi noaniq.")
    if not terminals:
        return set()
    target = terminals[0]
    if catalog_uuid(target.get("terminalGroupId")) != terminal:
        raise IikoError("Stop-list terminal guruhi mos emas.")
    return {
        (catalog_uuid(row.get("productId")), catalog_uuid(row["sizeId"]) if row.get("sizeId") is not None else None)
        for row in object_list(target, "items")
    }


def terminal_stops(organization, terminal):
    key = f"cart-stops:{organization}:{terminal}"
    current = cache.get(key)
    if current is not None:
        return current
    lock = key + ":refresh"
    if not cache.add(lock, True, timeout=75):
        raise IikoError("Terminal holati yangilanmoqda.")
    try:
        current = fetch_stops(organization, terminal)
        cache.set(key, current, timeout=20)
        return current
    except IikoError:
        cache.set(lock, True, timeout=5)
        raise
    finally:
        if current is not None:
            cache.delete(lock)


@method_decorator(never_cache, name="dispatch")
class CartCatalogView(APIView):
    authentication_classes = ()
    permission_classes = (AllowAny,)
    renderer_classes = (JSONRenderer,)

    def get(self, request):
        enabled = settings.SHOPPING_CART_ENABLED
        result = {"enabled": enabled, "items": []}
        if enabled and settings.CHECKOUT_ENABLED:
            result["checkout_enabled"] = True
            if settings.ORDER_SUBMISSION_ENABLED:
                result["order_enabled"] = True
        if not enabled:
            return Response(result)
        snapshot, external = current_pricing()
        if not snapshot:
            return Response(result)
        organization = snapshot.organization_id
        variants = list(catalog_variants(snapshot, external))
        if not variants:
            return Response(result)
        try:
            terminal = UUID(settings.SHOPPING_CART_TERMINAL_GROUP_ID)
            stops = terminal_stops(organization, terminal)
        except (ValueError, IikoError):
            return Response(result)
        result["items"] = [
            {"product_id": mapping.product_id, "variant_key": mapping.variant_key, "unit_price": price,
             **({"variant_label": label} if (label := variant_label(mapping)) else {})}
            for mapping, price in variants
            if (mapping.product_uuid, None) not in stops and (mapping.product_uuid, mapping.size_uuid) not in stops
        ]
        return Response(result)
