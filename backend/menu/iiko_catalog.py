from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from uuid import UUID

from django.db import connection, transaction
from django.utils import timezone

from .iiko import IikoClient, IikoError
from .models import IikoCatalogItem, IikoCatalogSnapshot, IikoProductMapping

PAGE_SIZE = 1000
MAX_PAGES = 100
ACTIVE_FILTER = [{"field": "isDeleted", "op": "eq", "value": False}]


class CatalogError(IikoError):
    pass


@contextmanager
def catalog_sync_lock():
    lock_key = "yaponcha:iiko-snapshot-sync"
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(hashtextextended(%s, 0))", [lock_key])
        acquired = cursor.fetchone()[0]
    try:
        yield acquired
    finally:
        if acquired:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", [lock_key])



def catalog_uuid(value):
    try:
        if isinstance(value, str):
            return UUID(value)
    except ValueError:
        pass
    raise CatalogError("Katalogda yaroqsiz UUID bor.")


def catalog_text(value, limit, *, optional=False):
    if value is None and optional:
        return ""
    if isinstance(value, str) and len(value.strip()) <= limit and (optional or value.strip()):
        return value.strip()
    raise CatalogError("Katalogda yaroqsiz matn maydoni bor.")


def catalog_price(value):
    if value is None:
        return None
    if type(value) not in (int, float):
        raise CatalogError("Katalogda yaroqsiz bazaviy narx bor.")
    try:
        price = Decimal(str(value))
        if price.is_finite() and 0 <= price < 10**12 and price == price.quantize(Decimal("0.0001")):
            return price
    except InvalidOperation:
        pass
    raise CatalogError("Katalogda yaroqsiz bazaviy narx bor.")


def fetch_pages(fetch, collection, id_field, *, counted=True):
    rows = {}
    offset = 0
    total = None
    for _ in range(MAX_PAGES):
        response = fetch(limit=PAGE_SIZE, offset=offset, filters=ACTIVE_FILTER)
        page = response.get(collection)
        if not isinstance(page, list) or len(page) > PAGE_SIZE:
            raise CatalogError("Katalog sahifasining formati yaroqsiz.")
        if counted:
            count, start, limit = (response.get(key) for key in ("totalCount", "offset", "limit"))
            if (type(count) is not int or count < 0 or type(start) is not int or start != offset
                    or type(limit) is not int or not 1 <= limit <= PAGE_SIZE or len(page) > limit
                    or (total is not None and total != count)
                    or offset + len(page) > count or (not page and offset < count)):
                raise CatalogError("iiko katalogi to‘liq olinmadi.")
            total = count
        for row in page:
            if not isinstance(row, dict) or type(row.get("isDeleted")) is not bool:
                raise CatalogError("Katalog yozuvining formati yaroqsiz.")
            key = catalog_uuid(row.get(id_field))
            if key in rows:
                raise CatalogError("Katalog sahifalarida UUID takrorlangan.")
            rows[key] = row
        offset += len(page)
        if offset == total or (not counted and len(page) < PAGE_SIZE):
            return {key: row for key, row in rows.items() if not row["isDeleted"]}
    raise CatalogError("Katalog sahifalari chegaradan oshdi.")


def catalog_sizes(product, scales):
    scale_id = product.get("productScaleId")
    if scale_id is None:
        return []
    scale = scales.get(catalog_uuid(scale_id))
    if scale is None or not isinstance(scale.get("productSizes"), list):
        raise CatalogError("Mahsulotning o‘lcham shkalasi topilmadi.")
    disabled = product.get("disabledProductSizeIds", [])
    if not isinstance(disabled, list):
        raise CatalogError("O‘lcham cheklovlari yaroqsiz.")
    disabled = {catalog_uuid(value) for value in disabled}
    sizes = {}
    for size in scale["productSizes"]:
        if not isinstance(size, dict) or type(size.get("isDeleted")) is not bool:
            raise CatalogError("Katalog o‘lchami yaroqsiz.")
        size_id = catalog_uuid(size.get("id"))
        if size_id in sizes:
            raise CatalogError("O‘lcham UUID takrorlangan.")
        sizes[size_id] = size
    available = [{"id": str(size_id), "name": catalog_text(size.get("name"), 255)}
                 for size_id, size in sizes.items() if not size["isDeleted"] and size_id not in disabled]
    if not available:
        raise CatalogError("Shkaladagi mahsulot uchun faol o‘lcham topilmadi.")
    return available


def load_catalog(client, expected_org, *, products=None):
    orgs = client.organizations().get("organizations")
    # iiko's nomenclature endpoint cannot pin the request to an organization.
    if not isinstance(orgs, list) or len(orgs) != 1 or not isinstance(orgs[0], dict):
        raise CatalogError("Nomenklatura uchun API kaliti bitta tashkilotga biriktirilishi kerak.")
    org = catalog_uuid(orgs[0].get("id"))
    if expected_org and org != expected_org:
        raise CatalogError("API kalitining tashkiloti tanlangan katalogga mos kelmadi.")
    name = catalog_text(orgs[0].get("name"), 255)
    if products is None:
        products = fetch_pages(client.catalog_products, "items", "productId")
    groups = fetch_pages(client.catalog_groups, "groups", "groupId", counted=False)
    scales = (fetch_pages(client.catalog_scales, "items", "id")
              if any(row.get("productScaleId") is not None for row in products.values()) else {})
    if not products:
        raise CatalogError("Bo‘sh katalog faollashtirilmadi.")
    group_names = {key: catalog_text(row.get("name"), 255) for key, row in groups.items()}
    items = []
    for key, row in products.items():
        group_id = catalog_uuid(row["parentGroupId"]) if row.get("parentGroupId") is not None else None
        if group_id and group_id not in group_names:
            raise CatalogError("Mahsulotning faol guruhi katalogda topilmadi.")
        if "defaultSalePrice" not in row:
            raise CatalogError("Mahsulotning bazaviy narx maydoni yo‘q.")
        items.append(IikoCatalogItem(
            product_uuid=key, article=catalog_text(row.get("code"), 64, optional=True),
            name=catalog_text(row.get("name"), 255), product_type=catalog_text(row.get("type"), 32),
            alternate_name=catalog_text(row.get("nameEnglish"), 255, optional=True),
            group_uuid=group_id, group_name=group_names.get(group_id, ""),
            base_price=catalog_price(row["defaultSalePrice"]), sizes=catalog_sizes(row, scales),
            requires_modifiers=bool(row.get("modifierSchemaId") or row.get("modifiers")),
        ))
    return org, name, items


@contextmanager
def catalog_transaction(organization_id):
    # Shared by snapshot activation and approval. No database lock is held during HTTP requests.
    lock_key = int.from_bytes(organization_id.bytes[:8], "big", signed=True)
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [lock_key])
        yield


def active_catalog(organization_id=None):
    snapshots = IikoCatalogSnapshot.objects.filter(is_active=True)
    if organization_id:
        snapshots = snapshots.filter(organization_id=organization_id)
    return snapshots.order_by("-synchronized_at", "-pk").first()


def synchronize_catalog(client=None, *, organization_id=None):
    with catalog_sync_lock() as acquired:
        if not acquired:
            raise CatalogError("iiko katalogi hozir yangilanmoqda.")
        started_at = timezone.now()
        org, name, items = load_catalog(client if client is not None else IikoClient(lambda *_: None), organization_id)
        return activate_catalog(started_at, org, name, items)


def activate_catalog(started_at, org, name, items, *, preserve_approvals=False):
    current_items = {item.product_uuid: item for item in items}
    reasons = IikoProductMapping.ReviewReason
    with catalog_transaction(org):
        previous = active_catalog(org)
        if previous and previous.started_at >= started_at:
            raise CatalogError("Yangiroq katalog allaqachon faollashtirilgan.")
        old_items = {item.product_uuid: item for item in previous.items.all()} if previous else {}
        if (preserve_approvals and previous and previous.organization_name == name
                and old_items.keys() == current_items.keys()
                and all(item.base_price == old_items[key].base_price and not catalog_item_changed(old_items[key], item)
                        for key, item in current_items.items())):
            previous.started_at, previous.synchronized_at = started_at, timezone.now()
            previous.save(update_fields=("started_at", "synchronized_at"))
            return previous
        snapshot = IikoCatalogSnapshot.objects.create(organization_id=org, organization_name=name, started_at=started_at)
        for item in items:
            item.snapshot = snapshot
        IikoCatalogItem.objects.bulk_create(items, batch_size=500)
        review = []
        for mapping in IikoProductMapping.objects.select_for_update().filter(organization_id=org):
            old, new = old_items.get(mapping.product_uuid), current_items.get(mapping.product_uuid)
            if new is None:
                reason = reasons.MISSING
            elif old and old.base_price != new.base_price:
                reason = reasons.PRICE_CHANGED
            elif old is None or catalog_item_changed(old, new):
                reason = reasons.CATALOG_CHANGED
            else:
                continue
            if preserve_approvals:
                mapping.catalog_review_reason = reason
            else:
                mapping.reset_approval(reason)
            review.append(mapping)
        fields = ("catalog_review_reason",) if preserve_approvals else (
            "is_approved", "approved_by", "approved_at", "review_reason", "approved_external_digest",
            "catalog_review_reason",
        )
        IikoProductMapping.objects.bulk_update(review, fields)
        if previous:
            IikoCatalogSnapshot.objects.filter(pk=previous.pk).update(is_active=False)
        snapshot.is_active = True
        snapshot.save(update_fields=("is_active",))
    return snapshot


def catalog_item_changed(old, new):
    fields = ("name", "alternate_name", "article", "group_uuid", "group_name", "product_type", "sizes", "requires_modifiers")
    return any(getattr(old, field) != getattr(new, field) for field in fields)
