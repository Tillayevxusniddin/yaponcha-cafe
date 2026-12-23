from collections import Counter, defaultdict

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from menu.iiko import IikoError
from menu.iiko_catalog import catalog_sync_lock, catalog_transaction
from menu.iiko_external_menu import active_external_menu, external_scope
from menu.iiko_pricing import SNAPSHOT_AGE, catalog_variants, current_pricing, snapshot_fresh
from menu.iiko_storefront import SPECIAL_OFFER, scope_key, sync_storefront
from menu.models import LANGUAGES, IikoCatalogSyncState, Product


def complete_editorial(product):
    return all(getattr(product, f"{field}_{language}").strip()
               for field in ("name", "description") for language in LANGUAGES)


def eligible_products(products, catalog, external):
    prices = defaultdict(dict)
    for mapping, price in catalog_variants(catalog, external, include_storefront_drafts=True):
        prices[mapping.product_id][mapping.size_uuid] = price
    eligible, excluded = [], Counter()
    for product in products:
        visible = [offer for offer in external.products.get(product.iiko_uuid, ()) if not offer.is_hidden]
        if not visible or not product.iiko_available or product.status == Product.Status.ARCHIVED:
            excluded["unavailable"] += 1
        elif any(
            SPECIAL_OFFER.search(f"{offer.name} {offer.category_name}")
            or offer.category_name.strip().casefold() in {"manga", "японча товарлар", "категория без имени"}
            for offer in visible
        ):
            excluded["special_or_technical"] += 1
        elif any(offer.menu_price <= 0 for offer in visible):
            excluded["zero_price"] += 1
        elif not complete_editorial(product):
            excluded["editorial_incomplete"] += 1
        elif prices[product.pk].keys() != {offer.size_uuid for offer in visible} or len(set(prices[product.pk].values())) != 1:
            excluded["price_variant_or_modifier_review"] += 1
        else:
            eligible.append(product)
    return eligible, excluded


class Command(BaseCommand):
    help = "Prepare the iiko storefront or switch the public menu once."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=("prepare", "publish"))
        parser.add_argument("--expected-products", type=int, required=True)
        parser.add_argument("--publish-eligible", action="store_true")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, action, expected_products, publish_eligible, dry_run, **options):
        if action != "publish" and (publish_eligible or dry_run):
            raise CommandError("These options are only available for publishing.")
        try:
            scope = external_scope()
        except IikoError as error:
            raise CommandError("Configure the External Menu first.") from error
        with catalog_sync_lock() as acquired:
            if not acquired:
                raise CommandError("A catalog sync is in progress.")
            with catalog_transaction(scope["organization_id"]):
                snapshot = active_external_menu(scope["organization_id"])
                if not snapshot_fresh(snapshot, SNAPSHOT_AGE):
                    raise CommandError("Refresh the External Menu first.")
                count = snapshot.items.order_by().values("product_uuid").distinct().count()
                if count != expected_products or count < 1:
                    raise CommandError(f"Expected {expected_products} iiko products, found {count}.")
                key = scope_key(scope)
                if action == "prepare":
                    state, _ = IikoCatalogSyncState.objects.get_or_create(
                        scope=key, defaults={"last_attempt_at": timezone.now(), "result": "storefront"},
                    )
                    state.storefront_import_enabled = True
                    state.save(update_fields=("storefront_import_enabled",))
                    sync_storefront(snapshot)
                    self.stdout.write(f"Prepared {count} products.")
                    return
                state = IikoCatalogSyncState.objects.filter(scope=key, storefront_import_enabled=True).first()
                if state and state.storefront_published_at:
                    self.stdout.write("iiko storefront is already public.")
                    return
                if IikoCatalogSyncState.objects.filter(storefront_published_at__isnull=False).exists():
                    raise CommandError("An iiko storefront is already public.")
                if state is None or any(getattr(settings, flag) for flag in (
                    "SHOPPING_CART_ENABLED", "CHECKOUT_ENABLED", "ORDER_SUBMISSION_ENABLED",
                )):
                    raise CommandError("Prepare the storefront and turn all three ordering flags off.")
                catalog, external = current_pricing()
                if not catalog:
                    raise CommandError("Refresh the iiko nomenclature before switching.")
                products = list(Product.objects.select_for_update().filter(iiko_scope=key).order_by("pk"))
                if publish_eligible:
                    public, excluded = eligible_products(products, catalog, external)
                    for reason, total in sorted(excluded.items()):
                        self.stdout.write(f"Excluded {reason}: {total}")
                else:
                    public = [row for row in products if row.iiko_available and row.status == Product.Status.PUBLIC]
                if not public or not all(complete_editorial(product) for product in public):
                    raise CommandError("Select public products and complete their names and descriptions.")
                self.stdout.write(f"Eligible for public menu: {len(public)}; standard placeholders: {sum(not row.cover for row in public)}.")
                if dry_run:
                    return
                if publish_eligible:
                    ids = [row.pk for row in public]
                    Product.objects.filter(pk__in=ids).exclude(status=Product.Status.PUBLIC).update(status=Product.Status.PUBLIC)
                    Product.objects.filter(iiko_scope=key, status=Product.Status.PUBLIC).exclude(pk__in=ids).update(
                        status=Product.Status.DRAFT,
                    )
                archived = Product.objects.filter(iiko_scope="").exclude(status=Product.Status.ARCHIVED).update(
                    status=Product.Status.ARCHIVED,
                )
                state.storefront_published_at = timezone.now()
                state.save(update_fields=("storefront_published_at",))
                self.stdout.write(f"Published iiko storefront. Archived {archived} legacy products.")
