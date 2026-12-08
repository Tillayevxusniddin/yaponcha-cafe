import json
from pathlib import Path

from django.conf import settings
from django.core.files import File
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from menu.models import LANGUAGES, Category, Product, SubCategory

from .import_prototype_menu import localized_fields


COVER_NAME = "products/refined-menu-placeholder.jpg"
TEMPERATURES = {
    "hot": {"uz": "Issiq", "ru": "Горячий", "en": "Hot", "ja": "ホット"},
    "iced": {"uz": "Muzli", "ru": "Со льдом", "en": "Iced", "ja": "アイス"},
}
CALORIES = {
    "uz": "Bir porsiyada {value} kkal.",
    "ru": "Калорийность порции — {value} ккал.",
    "en": "{value} kcal per serving.",
    "ja": "1食あたり{value} kcal。",
}
ADD_ON = {
    "uz": "Qo‘shimcha haq evaziga.",
    "ru": "За дополнительную плату.",
    "en": "Available for an additional charge.",
    "ja": "追加料金でご注文いただけます。",
}


def product_rows(items):
    for item in items:
        for temperature, price in item.get("variants", {None: item.get("price")}).items():
            names = item["name"].copy()
            if temperature:
                names = {
                    language: f"{name} ({TEMPERATURES[temperature][language]})"
                    for language, name in names.items()
                }
            descriptions = {}
            for language in LANGUAGES:
                lines = [item.get("description", {}).get(language)]
                if item["kcal"] is not None:
                    lines.append(CALORIES[language].format(value=item["kcal"]))
                if item.get("addon"):
                    lines.append(ADD_ON[language])
                descriptions[language] = " ".join(filter(None, lines)) or names[language]
            yield {
                "price": price,
                **localized_fields("name", names),
                **localized_fields("description", descriptions),
            }


class Command(BaseCommand):
    help = "YAPONCHA_Refined_English.pdf menyusini bo‘sh katalogga yuklaydi."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Bazaga yozmasdan import tarkibini ko‘rsatadi.")

    def handle(self, *args, **options):
        data_path = Path(__file__).resolve().parents[2] / "refined_menu.json"
        entries = json.loads(data_path.read_text(encoding="utf-8"))
        for entry in entries:
            for section in entry["subcategories"]:
                section["rows"] = list(product_rows(section["products"]))

        sections = [section for entry in entries for section in entry["subcategories"]]
        product_count = sum(len(section["rows"]) for section in sections)
        summary = f"{len(entries)} kategoriya, {len(sections)} subkategoriya va {product_count} mahsulot"
        if options["dry_run"]:
            for section in sections:
                self.stdout.write(
                    f"PDF {section['page']}. {section['name']['uz']} ({len(section['rows'])})"
                )
            self.stdout.write(f"Jami {summary}.")
            return

        storage = Product._meta.get_field("cover").storage
        saved_cover = None
        try:
            with transaction.atomic():
                if connection.vendor == "postgresql":
                    # Serialize imports so two requests cannot both see an empty menu.
                    with connection.cursor() as cursor:
                        cursor.execute("LOCK TABLE menu_category IN SHARE ROW EXCLUSIVE MODE")
                if Category.objects.exists():
                    raise CommandError("Menyu allaqachon mavjud. Import faqat bo‘sh menyuda ishlaydi.")

                cover = COVER_NAME
                if not storage.exists(cover):
                    image_path = settings.BASE_DIR.parent / "images" / "logo.jpg"
                    with image_path.open("rb") as image:
                        saved_cover = storage.save(cover, File(image))
                    cover = saved_cover

                for position, entry in enumerate(entries):
                    category = Category.objects.create(position=position, **localized_fields("name", entry["name"]))
                    for index, section in enumerate(entry["subcategories"]):
                        subcategory = SubCategory.objects.create(
                            category=category, position=index, **localized_fields("name", section["name"])
                        )
                        for row_position, row in enumerate(section["rows"]):
                            product = Product(
                                category=category, subcategory=subcategory, position=row_position,
                                cover=cover, status=Product.Status.PUBLIC, **row,
                            )
                            product.full_clean()
                            product.save()
        except Exception:
            if saved_cover is not None:
                storage.delete(saved_cover)
            raise
        self.stdout.write(self.style.SUCCESS(f"Jami {summary} yuklandi."))
