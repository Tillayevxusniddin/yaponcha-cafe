from .iiko_external_menu import decimal_text
from .iiko_pricing import common_price


def external_snapshot_info(snapshot):
    if not snapshot:
        return None
    return {
        "id": snapshot.pk, "organization_id": snapshot.organization_id, "menu_id": snapshot.menu_id,
        "name": snapshot.menu_name, "price_category_id": snapshot.price_category_id,
        "synchronized_at": snapshot.synchronized_at,
    }


def external_sizes(rows):
    return [{"id": str(row.size_uuid), "name": row.size_name or str(row.size_uuid)}
            for row in {row.size_uuid: row for row in rows if row.size_uuid and not row.is_hidden}.values()]


def external_catalog_item(rows):
    item = min(rows, key=lambda row: (row.is_hidden, row.size_uuid is not None, row.menu_item_size_id))
    return {
        "product_uuid": str(item.product_uuid), "article": item.article, "name": item.name,
        "product_type": item.product_type, "group_name": item.category_name,
        "base_price": decimal_text(item.base_price), "sizes": external_sizes(rows),
        "requires_modifiers": item.has_modifier_schema or bool(item.modifier_groups),
    }


def external_item_info(selection, website_price=None, *, base=None):
    item = selection.item
    effective = common_price(base, item)
    return {
        "availability": selection.availability,
        "sku": item.sku if item else None,
        "article": item.article if item else None,
        "base_price": decimal_text(item.base_price) if item else None,
        "menu_price": decimal_text(item.menu_price) if item else None,
        "effective_price": effective,
        "price_conflict": bool(item and item.menu_price > 0 and effective is None),
        "price_difference": decimal_text(item.menu_price - website_price)
        if item and website_price is not None else None,
        "category_name": item.category_name if item else None,
    }


def mapping_status(mapping, selection):
    if selection.availability == "missing":
        return "missing"
    if selection.availability in {"size_selection", "hidden", "ambiguous"}:
        return "needs_review"
    if mapping.catalog_review_reason:
        return "needs_review"
    if mapping.is_approved:
        uses_external = selection.availability != "not_synced" or bool(mapping.approved_external_digest)
        if uses_external and mapping.approved_external_digest != selection.digest:
            return "needs_review"
        return "confirmed"
    return "needs_review" if mapping.review_reason and mapping.review_reason != "revoked" else "pending"
