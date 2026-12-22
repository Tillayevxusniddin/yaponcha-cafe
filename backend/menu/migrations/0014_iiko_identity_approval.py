import hashlib
import json

from django.db import migrations, models


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def separate_price_from_identity(apps, schema_editor):
    mapping_model = apps.get_model("menu", "IikoProductMapping")
    offer_model = apps.get_model("menu", "IikoExternalMenuItem")
    db = schema_editor.connection.alias
    mappings = mapping_model.objects.using(db).filter(is_approved=True).exclude(approved_external_digest="")
    for mapping in mappings.iterator():
        offers = offer_model.objects.using(db).filter(
            snapshot__organization_id=mapping.organization_id, product_uuid=mapping.product_uuid,
            size_uuid=mapping.size_uuid, is_hidden=False,
        ).select_related("snapshot")
        active, approved = set(), set()
        for offer in offers:
            snapshot = offer.snapshot
            identity = digest([str(snapshot.organization_id), snapshot.menu_id, str(snapshot.price_category_id),
                               str(offer.product_uuid), str(offer.size_uuid), offer.product_type,
                               offer.has_modifier_schema, offer.modifier_groups])
            if snapshot.is_active:
                active.add(identity)
            legacy = digest([snapshot.menu_id, str(snapshot.price_category_id),
                             format(offer.menu_price.normalize(), "f"),
                             offer.has_modifier_schema, digest(offer.modifier_groups)])
            if legacy == mapping.approved_external_digest:
                approved.add(identity)
        # Preserve the historical approval only when its identity can be
        # established and is still present in the active menu.
        if len(approved) == 1 and approved <= active:
            updates = {"approved_external_digest": approved.pop()}
            if mapping.catalog_review_reason == "price_changed":
                updates["catalog_review_reason"] = ""
            mappings.filter(pk=mapping.pk).update(**updates)



class Migration(migrations.Migration):
    dependencies = [("menu", "0013_order_access_security")]
    operations = [
        migrations.AlterField(
            model_name="iikoproductmapping",
            name="product",
            field=models.ForeignKey(on_delete=models.PROTECT, related_name="iiko_mappings", to="menu.product"),
        ),
        migrations.RunPython(separate_price_from_identity, migrations.RunPython.noop),
    ]
