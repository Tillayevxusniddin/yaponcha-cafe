from django.core.management.base import BaseCommand, CommandError

from menu.iiko import IikoError
from menu.iiko_external_menu import synchronize_external_menu


class Command(BaseCommand):
    help = "Read the configured iiko External Menu and activate its snapshot."

    def handle(self, *args, **options):
        try:
            snapshot, created = synchronize_external_menu()
        except IikoError as exc:
            raise CommandError("External Menu yangilanmadi. Oxirgi faol nusxa saqlandi.") from exc
        outcome = "yangi snapshot" if created else "o‘zgarish yo‘q"
        self.stdout.write(self.style.SUCCESS(f"{snapshot.menu_name}: {snapshot.items.count()} ta satr, {outcome}."))
