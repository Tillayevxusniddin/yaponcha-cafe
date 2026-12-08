import json
from pathlib import Path

from django.conf import settings
from django.core.files import File
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from menu.models import GalleryPhoto


class Command(BaseCommand):
    help = "Bo‘sh galereyaga prototip rasmlari va tarjimalarini yuklaydi."

    def handle(self, *args, **options):
        source = Path(__file__).resolve().parents[2] / "initial_gallery.json"
        entries = json.loads(source.read_text(encoding="utf-8"))
        images = settings.BASE_DIR.parent / "images"
        saved_covers = []
        try:
            with transaction.atomic():
                if GalleryPhoto.objects.exists():
                    raise CommandError("Import faqat galereya bo‘sh bo‘lganda ishlaydi.")
                for position, entry in enumerate(entries):
                    filename = entry.pop("file")
                    photo = GalleryPhoto(position=position, **entry)
                    with (images / filename).open("rb") as image:
                        photo.cover.save(filename, File(image), save=False)
                    saved_covers.append((photo.cover.storage, photo.cover.name))
                    photo.save()
        except Exception:
            for storage, name in saved_covers:
                storage.delete(name)
            raise
        self.stdout.write(self.style.SUCCESS(f"{len(entries)} ta rasm yuklandi."))
