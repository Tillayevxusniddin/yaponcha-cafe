import re
from collections import defaultdict


from .models import LANGUAGES, Category, IikoCatalogSyncState, IikoProductMapping, Product

SPECIAL_OFFER = re.compile(
    r"\b(?:sets?|lunch|course|event|combo|gacha|ланч|комбо|сеты?|гача)\b", re.IGNORECASE,
)
TECHNICAL_CATEGORIES = {"manga", "японча товарлар", "категория без имени"}


def is_special_offer(offer):
    return bool(SPECIAL_OFFER.search(offer.name) or offer.category_name.strip().casefold() in TECHNICAL_CATEGORIES)


def scope_key(scope):
    return "{organization_id}:{menu_id}:{price_category_id}".format(**scope)


def published_scope():
    return (IikoCatalogSyncState.objects.filter(storefront_published_at__isnull=False)
            .values_list("scope", flat=True).first()) or ""


def public_products(scope):
    products = Product.objects.filter(status=Product.Status.PUBLIC, iiko_scope=scope)
    return products.filter(iiko_available=True) if scope else products


def sync_storefront(snapshot):
    # Called under the same organization lock and transaction as snapshot activation.
    from .iiko_catalog import active_catalog
    from .iiko_external_menu import ExternalMenuIndex, decimal_text
    from .iiko_pricing import CATALOG_AGE, SNAPSHOT_AGE, eligible_storefront_products, snapshot_fresh

    scope = scope_key(vars(snapshot))
    state = IikoCatalogSyncState.objects.filter(scope=scope, storefront_import_enabled=True).first()
    if not state:
        return
    external = ExternalMenuIndex(snapshot)
    categories = {}
    for offers in external.products.values():
        for offer in offers:
            categories[offer.category_id] = offer.category_name
    for uid, name in categories.items():
        categories[uid], _ = Category.objects.get_or_create(
            iiko_scope=scope, iiko_uuid=uid,
            defaults={f"name_{language}": name[:160] for language in LANGUAGES},
        )

    products = {p.iiko_uuid: p for p in Product.objects.select_for_update().filter(iiko_scope=scope)}
    bindings = defaultdict(dict)
    for mapping in IikoProductMapping.objects.filter(product__iiko_scope=scope, organization_id=snapshot.organization_id):
        bindings[mapping.product_id][mapping.variant_key] = mapping

    new_products = []
    for uid, offers in external.products.items():
        product = products.get(uid)
        # The storefront has one category per card. Preserve the existing group
        # when the product is listed in several visible groups.
        item = min(offers, key=lambda offer: (
            offer.is_hidden, not product or categories[offer.category_id].pk != product.category_id,
            offer.category_id, offer.menu_item_size_id,
        ))
        data = {
            "category": categories[item.category_id],
            "iiko_name": item.name,
            "iiko_available": any(not offer.is_hidden for offer in offers),
            "iiko_offers": [
                {"article": offer.article, "sku": offer.sku, "size_uuid": str(offer.size_uuid) if offer.size_uuid else None,
                 "size_name": offer.size_name, "price": decimal_text(offer.menu_price),
                 "category": offer.category_name, "category_uuid": str(offer.category_id),
                 "menu_item_id": str(offer.menu_item_id), "menu_item_size_id": str(offer.menu_item_size_id),
                 "type": offer.product_type, "hidden": offer.is_hidden,
                 "special": is_special_offer(offer),
                 "has_modifier_schema": offer.has_modifier_schema, "modifier_groups": offer.modifier_groups}
                for offer in offers
            ],
        }
        if product is None:
            product = Product.objects.create(iiko_scope=scope, iiko_uuid=uid, price=0, **data)
            new_products.append(product)
        else:
            changes = {key: value for key, value in data.items() if getattr(product, key) != value}
            if changes:
                Product.objects.filter(pk=product.pk).update(**changes)

        prior = bindings[product.pk]
        for size in {offer.size_uuid for offer in offers}:
            variant = size.hex if size else "default"
            approval = external.selection(uid, size).digest
            mapping = prior.get(variant)
            if mapping is None:
                IikoProductMapping.objects.create(
                    product=product, organization_id=snapshot.organization_id, product_uuid=uid,
                    size_uuid=size, variant_key=variant, approved_external_digest=approval,
                )
            elif mapping.approved_external_digest != approval:
                mapping.approved_external_digest = approval
                mapping.save(update_fields=("approved_external_digest", "updated_at"))
        # Retain obsolete size bindings for history. Pricing checks active offers.

    Product.objects.filter(iiko_scope=scope, iiko_available=True).exclude(
        iiko_uuid__in=external.products,
    ).update(iiko_available=False)
    if new_products and state.storefront_published_at and snapshot_fresh(snapshot, SNAPSHOT_AGE):
        catalog = active_catalog(snapshot.organization_id)
        if snapshot_fresh(catalog, CATALOG_AGE):
            public, _ = eligible_storefront_products(new_products, catalog, external)
            Product.objects.filter(pk__in=[product.pk for product in public]).update(status=Product.Status.PUBLIC)
