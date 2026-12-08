import json
from pathlib import Path

from django.conf import settings
from django.core.files import File
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from menu.models import Category, Product, SubCategory


def localized_fields(field, values):
    return {f"{field}_{language}": text for language, text in values.items()}


class Command(BaseCommand):
    help = "Bo‘sh menyuga prototipdagi boshlang‘ich kategoriya va mahsulotlarni yuklaydi."

    def handle(self, *args, **options):
        menu_dir = Path(__file__).resolve().parents[2]
        entries = json.loads((menu_dir / "initial_menu.json").read_text(encoding="utf-8"))
        images = settings.BASE_DIR.parent / "images"
        saved_covers = []
        count = 0
        try:
            with transaction.atomic():
                if Category.objects.exists():
                    raise CommandError("Menyu allaqachon mavjud. Import faqat bo‘sh menyuda ishlaydi.")
                for position, entry in enumerate(entries):
                    category = Category.objects.create(position=position, **localized_fields("name", entry["name"]))
                    subcategories = {
                        key: SubCategory.objects.create(
                            category=category, position=index, **localized_fields("name", names)
                        )
                        for index, (key, names) in enumerate(entry["subcategories"].items())
                    }
                    for index, item in enumerate(entry["products"]):
                        product = Product(
                            category=category,
                            subcategory=subcategories.get(item["subcategory"]),
                            position=index,
                            price=item["price"],
                            status=Product.Status.PUBLIC,
                            **localized_fields("name", item["name"]),
                            **localized_fields("description", item["description"]),
                        )
                        with (images / item["cover"]).open("rb") as image:
                            product.cover.save(item["cover"], File(image), save=False)
                        saved_covers.append((product.cover.storage, product.cover.name))
                        product.full_clean()
                        product.save()
                        count += 1
        except Exception:
            for storage, name in saved_covers:
                storage.delete(name)
            raise
        self.stdout.write(self.style.SUCCESS(f"{len(entries)} kategoriya va {count} mahsulot yuklandi."))
