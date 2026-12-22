import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from django.conf import settings
from django.utils import timezone

from .iiko import IikoClient
from .iiko_catalog import CatalogError, catalog_price, catalog_text, catalog_sync_lock, catalog_transaction, catalog_uuid, fetch_pages
from .models import IikoCatalogItem, IikoExternalMenuItem, IikoExternalMenuSnapshot
from .iiko_storefront import sync_storefront


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def decimal_text(value):
    return None if value is None else format(value.normalize(), "f")


def external_scope(organization_id=None):
    menu_id = settings.IIKO_EXTERNAL_MENU_ID
    if not menu_id:
        raise CatalogError("External Menu konfiguratsiyasi yo‘q.")
    org = catalog_uuid(settings.IIKO_EXTERNAL_MENU_ORGANIZATION_ID)
    if organization_id is not None and organization_id != org:
        raise CatalogError("External Menu tashkiloti mos kelmadi.")
    category = settings.IIKO_EXTERNAL_MENU_PRICE_CATEGORY_ID
    return {"menu_id": catalog_text(menu_id, 64), "organization_id": org,
            "price_category_id": catalog_uuid(category) if category else None}


def active_external_menu(organization_id=None):
    try:
        scope = external_scope(organization_id)
    except CatalogError:
        return None
    return IikoExternalMenuSnapshot.objects.filter(**scope, is_active=True).first()


def object_list(payload, field, *, optional=False):
    rows = payload.get(field, [] if optional else None)
    if rows is None and optional:
        return []
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise CatalogError(f"External Menu {field} ro‘yxati yaroqsiz.")
    return rows


def flag(payload, field):
    value = payload.get(field, False)
    if type(value) is not bool:
        raise CatalogError(f"External Menu {field} qiymati yaroqsiz.")
    return value


def modifier_rules(data):
    rules = data.get("restrictions")
    if rules is None:
        return {}
    if not isinstance(rules, dict):
        raise CatalogError("External Menu modifier cheklovlari yaroqsiz.")
    normalized = {}
    for key in ("minQuantity", "maxQuantity", "freeQuantity", "defaultQuantity"):
        if key in rules:
            normalized[key] = decimal_text(catalog_price(rules[key]))
    if "hideIfDefaultQuantity" in rules:
        normalized["hideIfDefaultQuantity"] = flag(rules, "hideIfDefaultQuantity")
    return normalized


def modifier_options(item, definitions):
    groups = []
    for group in object_list(item, "modifierGroups", optional=True):
        options = []
        for option in object_list(group, "items"):
            key = str(catalog_uuid(option.get("id")))
            default = definitions.get(key, {})
            options.append({
                "id": key, "name": catalog_text(option.get("name") or default.get("name"), 255, optional=True),
                "restrictions": {**modifier_rules(default), **modifier_rules(option)},
                "isHidden": flag(option, "isHidden") if "isHidden" in option else flag(default, "isHidden"),
            })
        groups.append({
            "id": str(catalog_uuid(group["id"])) if group.get("id") is not None else None,
            "name": catalog_text(group.get("name"), 255), "restrictions": modifier_rules(group),
            "isHidden": flag(group, "isHidden"), "splittable": flag(group, "splittable"),
            "childModifiersHaveMinMaxRestrictions": flag(group, "childModifiersHaveMinMaxRestrictions"),
            "items": options,
        })
    return groups


def indexed(rows, key):
    lookup = {}
    for row in rows:
        identity = catalog_uuid(row.get(key))
        if identity in lookup:
            raise CatalogError("External Menu identifikatori takrorlandi.")
        lookup[identity] = row
    return lookup


def parse_menu(data, menu_id, nomenclature):
    if data.get("id") != menu_id:
        raise CatalogError("External Menu javobidagi ID konfiguratsiyaga mos kelmadi.")
    name = catalog_text(data.get("name"), 255)
    products = indexed(object_list(data, "products"), "id")
    modifiers = {str(key): row for key, row in indexed(object_list(data, "modifiers", optional=True), "id").items()}
    categories = indexed(object_list(data, "itemsGroups"), "id")
    rows, seen_products, menu_items, menu_sizes = [], set(), set(), set()
    for category_id, category in categories.items():
        category_name = catalog_text(category.get("name"), 255)
        category_hidden = flag(category, "isHidden")
        for item in object_list(category, "items"):
            product_uuid = catalog_uuid(item.get("productId"))
            menu_item_id = catalog_uuid(item.get("menuItemId"))
            sizes = object_list(item, "sizePrices")
            if product_uuid not in products or menu_item_id in menu_items or not sizes:
                raise CatalogError("External Menu mahsulot yoki o‘lcham havolasi to‘liq emas.")
            menu_items.add(menu_item_id)
            seen_products.add(product_uuid)
            product = products[product_uuid]
            source = nomenclature.get(product_uuid, {})
            if isinstance(source, IikoCatalogItem):
                product_type, article, base_price = source.product_type, source.article, source.base_price
            else:
                product_type, article, base_price = source.get("type"), source.get("code"), catalog_price(source.get("defaultSalePrice"))
            sku = catalog_text(product.get("sku"), 64, optional=True)
            options = modifier_options(item, modifiers)
            product_hidden = flag(item, "isHidden")
            product_sizes = set()
            for size in sizes:
                menu_item_size_id = catalog_uuid(size.get("menuItemSizeId"))
                size_uuid = catalog_uuid(size["sizeId"]) if size.get("sizeId") is not None else None
                price = catalog_price(size.get("price"))
                if menu_item_size_id in menu_sizes or size_uuid in product_sizes or price is None:
                    raise CatalogError("External Menu narxi yoki o‘lcham identifikatori yaroqsiz.")
                menu_sizes.add(menu_item_size_id)
                product_sizes.add(size_uuid)
                size_hidden = flag(size, "isHidden")
                rows.append(IikoExternalMenuItem(
                    product_uuid=product_uuid, name=catalog_text(item.get("name"), 255),
                    product_type=catalog_text(product_type or product.get("type") or "UNKNOWN", 32).upper(),
                    article=catalog_text(article, 64, optional=True),
                    sku=catalog_text(size.get("sku"), 64, optional=True) or sku,
                    menu_item_id=menu_item_id, menu_item_size_id=menu_item_size_id,
                    size_uuid=size_uuid, size_name=catalog_text(size.get("sizeName"), 255, optional=True),
                    category_id=category_id, category_name=category_name,
                    base_price=base_price, menu_price=price,
                    is_hidden=category_hidden or product_hidden or size_hidden,
                    has_modifier_schema=product.get("modifierSchemaId") is not None, modifier_groups=options,
                ))
    if not rows or seen_products != products.keys():
        raise CatalogError("External Menu bo‘sh yoki mahsulotlar ro‘yxati to‘liq emas.")
    return name, rows


def synchronize_external_menu(client=None, *, organization_id=None):
    with catalog_sync_lock() as acquired:
        if not acquired:
            raise CatalogError("iiko katalogi hozir yangilanmoqda.")
        started_at = timezone.now()
        scope = external_scope(organization_id)
        client = client if client is not None else IikoClient(lambda *_: None)
        return activate_external_menu(started_at, scope, *load_external_menu(client, scope))


def load_external_menu(client, scope, *, nomenclature=None, organization_verified=False):
    org, menu_id, category = (scope[key] for key in ("organization_id", "menu_id", "price_category_id"))
    if not organization_verified:
        organizations = object_list(client.organizations(), "organizations")
        if len(organizations) != 1 or catalog_uuid(organizations[0].get("id")) != org:
            raise CatalogError("External Menu uchun API kaliti bitta sozlangan tashkilotga tegishli bo‘lishi kerak.")
    listing = client.external_menus()
    if sum(row.get("id") == menu_id for row in object_list(listing, "externalMenus")) != 1:
        raise CatalogError("Sozlangan External Menu API ro‘yxatida ko‘rinmadi.")
    categories = object_list(listing, "priceCategories")
    if category and sum(row.get("id") == str(category) for row in categories) != 1:
        raise CatalogError("Sozlangan narx kategoriyasi API ro‘yxatida ko‘rinmadi.")
    remote = client.external_menu(menu_id, org, category)
    if nomenclature is None:
        nomenclature = fetch_pages(client.catalog_products, "items", "productId")
    if not nomenclature:
        raise CatalogError("External Menu bazaviy narxlari uchun nomenklatura bo‘sh.")
    name, rows = parse_menu(remote, menu_id, nomenclature)
    fields = [field.attname for field in IikoExternalMenuItem._meta.fields if field.name not in {"id", "snapshot"}]
    content = digest([name, [
        [canonical(getattr(row, field)) for field in fields]
        for row in sorted(rows, key=lambda row: row.menu_item_size_id)
    ]])
    return name, rows, content


def activate_external_menu(started_at, scope, name, rows, content, *, require_latest=False):
    with catalog_transaction(scope["organization_id"]):
        previous = IikoExternalMenuSnapshot.objects.filter(**scope, is_active=True).first()
        if previous and previous.started_at >= started_at:
            if require_latest:
                raise CatalogError("Yangiroq External Menu allaqachon faollashtirilgan.")
            return previous, False
        synchronized_at = timezone.now()
        if previous and previous.digest == content:
            previous.started_at, previous.synchronized_at = started_at, synchronized_at
            previous.save(update_fields=("started_at", "synchronized_at"))
            sync_storefront(previous)
            return previous, False
        snapshot = IikoExternalMenuSnapshot.objects.create(
            **scope, menu_name=name, started_at=started_at, synchronized_at=synchronized_at, digest=content,
        )
        for row in rows:
            row.snapshot = snapshot
        IikoExternalMenuItem.objects.bulk_create(rows, batch_size=500)
        if previous:
            IikoExternalMenuSnapshot.objects.filter(pk=previous.pk).update(is_active=False)
        snapshot.is_active = True
        snapshot.save(update_fields=("is_active",))
        sync_storefront(snapshot)
    return snapshot, True


def canonical(value):
    if isinstance(value, Decimal):
        return decimal_text(value)
    if isinstance(value, (str, int, bool, dict, list)) or value is None:
        return value
    return str(value)



def offer_identity_digest(snapshot, item):
    return digest([str(snapshot.organization_id), snapshot.menu_id, str(snapshot.price_category_id),
                   str(item.product_uuid), str(item.size_uuid), item.product_type,
                   item.has_modifier_schema, item.modifier_groups])

@dataclass(frozen=True)
class ExternalSelection:
    item: IikoExternalMenuItem | None
    availability: str
    digest: str = ""


class ExternalMenuIndex:
    def __init__(self, snapshot):
        self.snapshot = snapshot
        self.products = defaultdict(list)
        if snapshot:
            for item in snapshot.items.all():
                self.products[item.product_uuid].append(item)

    def selection(self, product_uuid, size_uuid=None):
        if self.snapshot is None:
            return ExternalSelection(None, "not_synced")
        rows = self.products.get(product_uuid, ())
        matches = [row for row in rows if row.size_uuid == size_uuid]
        if not matches:
            return ExternalSelection(None, "size_selection" if rows else "missing")
        visible = [row for row in matches if not row.is_hidden]
        if not visible:
            return ExternalSelection(matches[0], "hidden")
        item = visible[0]
        terms = {(decimal_text(row.menu_price), row.has_modifier_schema, digest(row.modifier_groups)) for row in visible}
        if len(terms) != 1:
            return ExternalSelection(None, "ambiguous")
        approval = offer_identity_digest(self.snapshot, item)
        if item.menu_price == 0:
            return ExternalSelection(item, "zero_price", approval)
        status = "modifier_review" if item.modifier_groups or item.has_modifier_schema else "listed"
        return ExternalSelection(item, status, approval)
