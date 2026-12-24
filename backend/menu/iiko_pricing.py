from collections import Counter, defaultdict
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from .iiko_catalog import active_catalog
from .iiko_external_menu import ExternalMenuIndex, active_external_menu
from .iiko_storefront import is_special_offer, public_products, published_scope, scope_key
from .models import IikoProductMapping, Product

ORDERABLE_TYPES = {"DISH", "GOODS"}
SNAPSHOT_AGE = timedelta(minutes=15)
CATALOG_AGE = timedelta(minutes=130)


def snapshot_fresh(snapshot, max_age, now=None):
    return snapshot is not None and (now or timezone.now()) - snapshot.synchronized_at <= max_age


def common_price(base, offer):
    """Until a scoped POS override is verified, require the two iiko sources to agree."""
    if (base is None or offer is None or offer.menu_price <= 0
            or base.base_price != offer.base_price or base.base_price != offer.menu_price
            or offer.menu_price != offer.menu_price.to_integral_value()):
        return None
    return int(offer.menu_price)


def current_pricing():
    external = ExternalMenuIndex(active_external_menu())
    now = timezone.now()
    if not snapshot_fresh(external.snapshot, SNAPSHOT_AGE, now):
        return None, external
    catalog = active_catalog(external.snapshot.organization_id)
    return (catalog if snapshot_fresh(catalog, CATALOG_AGE, now) else None), external


def variant_label(mapping):
    if not mapping.size_uuid:
        return None
    size = str(mapping.size_uuid)
    return next((offer["size_name"] for offer in mapping.product.iiko_offers
                 if offer["size_uuid"] == size and offer["size_name"] and not offer["hidden"]), None)


def catalog_variants(snapshot, external, *, include_storefront_drafts=False, product_ids=None):
    """Yield (mapping, effective UZS unit price) for supported Common offers."""
    if not snapshot or not external.snapshot:
        return
    catalog = {item.product_uuid: item for item in snapshot.items.all()}
    external_scope = scope_key(vars(external.snapshot))
    scope = external_scope if include_storefront_drafts else published_scope()
    if scope and scope != external_scope:
        return
    products = public_products(scope)
    if include_storefront_drafts:
        products = Product.objects.filter(iiko_scope=scope, iiko_available=True).exclude(status=Product.Status.ARCHIVED)
    if product_ids is not None:
        products = products.filter(pk__in=product_ids)
    eligibility = Q(product__iiko_uuid__isnull=False) if scope else Q(is_approved=True, catalog_review_reason="")
    mappings = IikoProductMapping.objects.filter(
        eligibility, organization_id=snapshot.organization_id, product__in=products,
    ).select_related("product").order_by("product_id", "variant_key")
    for mapping in mappings:
        base = catalog.get(mapping.product_uuid)
        selection = external.selection(mapping.product_uuid, mapping.size_uuid)
        offer = selection.item
        if (not base or not offer or selection.availability != "listed"
                or selection.digest != mapping.approved_external_digest
                or base.product_type not in ORDERABLE_TYPES or offer.product_type not in ORDERABLE_TYPES
                or base.requires_modifiers):
            continue
        size_id = str(mapping.size_uuid) if mapping.size_uuid else None
        if scope and (mapping.product.iiko_uuid != mapping.product_uuid or any(
            is_special_offer(row) and row.size_uuid == mapping.size_uuid and not row.is_hidden
            for row in external.products.get(mapping.product_uuid, ())
        )):
            continue
        if (base.sizes or size_id) and not any(size["id"] == size_id for size in base.sizes):
            continue
        if (price := common_price(base, offer)) is not None:
            yield mapping, price


def eligible_storefront_products(products, catalog, external):
    prices = defaultdict(dict)
    for mapping, price in catalog_variants(
        catalog, external, include_storefront_drafts=True, product_ids=[product.pk for product in products],
    ):
        prices[mapping.product_id][mapping.size_uuid] = price
    eligible, excluded = [], Counter()
    for product in products:
        visible = [offer for offer in external.products.get(product.iiko_uuid, ()) if not offer.is_hidden]
        if not visible or not product.iiko_available or product.status == Product.Status.ARCHIVED:
            excluded["unavailable"] += 1
        elif any(is_special_offer(offer) for offer in visible):
            excluded["special_or_technical"] += 1
        elif any(offer.menu_price <= 0 for offer in visible):
            excluded["zero_price"] += 1
        elif prices[product.pk].keys() != {offer.size_uuid for offer in visible} or len(set(prices[product.pk].values())) != 1:
            excluded["price_variant_or_modifier_review"] += 1
        else:
            eligible.append(product)
    return eligible, excluded
