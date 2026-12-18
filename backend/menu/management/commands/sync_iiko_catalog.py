from uuid import UUID

from django.core.management.base import BaseCommand, CommandError

from menu.iiko import IikoError
from menu.iiko_catalog import synchronize_catalog


class Command(BaseCommand):
    help = "Read iiko nomenclature and activate a validated local catalog snapshot."

    def add_arguments(self, parser):
        parser.add_argument("--organization-id", type=UUID, help="Require this organization's UUID.")

    def handle(self, *args, **options):
        try:
            snapshot = synchronize_catalog(organization_id=options["organization_id"])
        except IikoError as exc:
            raise CommandError("iiko katalogini yangilab bo‘lmadi. Oxirgi faol katalog saqlandi.") from exc
        self.stdout.write(self.style.SUCCESS(
            f"{snapshot.organization_name}: {snapshot.items.count()} ta yozuv, snapshot {snapshot.pk}."
        ))
