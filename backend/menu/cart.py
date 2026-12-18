from datetime import timedelta
from uuid import UUID

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from .iiko import IikoClient, IikoError
from .iiko_catalog import active_catalog, catalog_uuid
from .iiko_external_menu import ExternalMenuIndex, active_external_menu, object_list
from .models import IikoProductMapping, Product

ORDERABLE_TYPES = {"DISH", "GOODS"}
SNAPSHOT_AGE = timedelta(minutes=15)
CATALOG_AGE = timedelta(minutes=130)


def catalog_variants(snapshot, external):
    """Resolve server-side offers. Stop-list eligibility is checked separately."""
    catalog = {item.product_uuid: item for item in snapshot.items.all()}
    mappings = IikoProductMapping.objects.filter(
        organization_id=snapshot.organization_id, is_approved=True, catalog_review_reason="", product__status=Product.Status.PUBLIC,
    ).select_related("product").order_by("product_id", "variant_key")
    for mapping in mappings:
        base = catalog.get(mapping.product_uuid)
        selection = external.selection(mapping.product_uuid, mapping.size_uuid)
        offer = selection.item
        if (
            not base or not offer or selection.availability != "listed"
            or selection.digest != mapping.approved_external_digest
            or base.product_type not in ORDERABLE_TYPES or offer.product_type not in ORDERABLE_TYPES
            or base.requires_modifiers
            or not (0 < mapping.product.price == base.base_price == offer.base_price == offer.menu_price)
        ):
            continue
        size_id = str(mapping.size_uuid) if mapping.size_uuid else None
        if (base.sizes or size_id) and not any(size["id"] == size_id for size in base.sizes):
            continue
        yield mapping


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
        external = ExternalMenuIndex(active_external_menu())
        now = timezone.now()
        if not external.snapshot or now - external.snapshot.synchronized_at > SNAPSHOT_AGE:
            return Response(result)
        organization = external.snapshot.organization_id
        snapshot = active_catalog(organization)
        if not snapshot or now - snapshot.synchronized_at > CATALOG_AGE:
            return Response(result)
        variants = list(catalog_variants(snapshot, external))
        if not variants:
            return Response(result)
        try:
            terminal = UUID(settings.SHOPPING_CART_TERMINAL_GROUP_ID)
            stops = terminal_stops(organization, terminal)
        except (ValueError, IikoError):
            return Response(result)
        result["items"] = [
            {"product_id": mapping.product_id, "variant_key": mapping.variant_key, "unit_price": mapping.product.price}
            for mapping in variants
            if (mapping.product_uuid, None) not in stops and (mapping.product_uuid, mapping.size_uuid) not in stops
        ]
        return Response(result)
