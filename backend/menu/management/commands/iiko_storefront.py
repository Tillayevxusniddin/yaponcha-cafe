from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from menu.iiko import IikoError
from menu.iiko_catalog import catalog_sync_lock, catalog_transaction
from menu.iiko_external_menu import active_external_menu, external_scope
from menu.iiko_pricing import SNAPSHOT_AGE, current_pricing, snapshot_fresh
from menu.iiko_storefront import scope_key, sync_storefront
from menu.models import LANGUAGES, IikoCatalogSyncState, Product


class Command(BaseCommand):
    help = "Prepare the iiko storefront or switch the public menu once."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=("prepare", "publish"))
        parser.add_argument("--expected-products", type=int, required=True)

    def handle(self, *args, action, expected_products, **options):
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
                count = snapshot.items.values("product_uuid").distinct().count()
                if count != expected_products or count < 1:
                    raise CommandError(f"Expected {expected_products} iiko products, found {count}.")
                key = scope_key(scope)
                state, _ = IikoCatalogSyncState.objects.get_or_create(
                    scope=key, defaults={"last_attempt_at": timezone.now(), "result": "storefront"},
                )
                if action == "prepare":
                    state.storefront_import_enabled = True
                    state.save(update_fields=("storefront_import_enabled",))
                    sync_storefront(snapshot)
                    self.stdout.write(f"Prepared {count} products.")
                    return
                if state.storefront_published_at:
                    self.stdout.write("iiko storefront is already public.")
                    return
                if IikoCatalogSyncState.objects.filter(storefront_published_at__isnull=False).exists():
                    raise CommandError("An iiko storefront is already public.")
                if not state.storefront_import_enabled or any(getattr(settings, flag) for flag in (
                    "SHOPPING_CART_ENABLED", "CHECKOUT_ENABLED", "ORDER_SUBMISSION_ENABLED",
                )):
                    raise CommandError("Prepare the storefront and turn all three ordering flags off.")
                if not current_pricing()[0]:
                    raise CommandError("Refresh the iiko nomenclature before switching.")
                if Product.objects.filter(iiko_scope=key, iiko_available=True).count() == 0:
                    raise CommandError("There are no visible iiko offers.")
                public = list(Product.objects.select_for_update().filter(
                    iiko_scope=key, iiko_available=True, status=Product.Status.PUBLIC,
                ))
                if not public or any(
                    not product.cover or any(
                        not getattr(product, f"{field}_{language}").strip()
                        for field in ("name", "description") for language in LANGUAGES
                    ) for product in public
                ):
                    raise CommandError("Select public products and complete their photos, names and descriptions.")
                archived = Product.objects.filter(iiko_scope="").exclude(status=Product.Status.ARCHIVED).update(
                    status=Product.Status.ARCHIVED,
                )
                state.storefront_published_at = timezone.now()
                state.save(update_fields=("storefront_published_at",))
                self.stdout.write(f"Published iiko storefront. Archived {archived} legacy products.")
