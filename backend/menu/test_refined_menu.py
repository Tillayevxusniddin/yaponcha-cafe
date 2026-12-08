from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from .models import LANGUAGES, Category, Product, SubCategory


class RefinedMenuPreviewTests(SimpleTestCase):
    def test_dry_run_lists_all_menu_pages_without_database_access(self):
        output = StringIO()
        call_command("seed_refined_menu", "--dry-run", stdout=output)
        page_numbers = [int(line.split()[1].rstrip(".")) for line in output.getvalue().splitlines()[:-1]]
        self.assertEqual(page_numbers, list(range(3, 21)))
        self.assertIn("3 kategoriya, 18 subkategoriya va 84 mahsulot", output.getvalue())


class RefinedMenuSeedTests(TestCase):
    def test_seed_publishes_pdf_menu_with_one_shared_cover(self):
        with TemporaryDirectory() as media_root, self.settings(MEDIA_ROOT=media_root):
            call_command("seed_refined_menu", stdout=StringIO())
            self.assertEqual(list(Category.objects.values_list("name_en", flat=True)), ["Drinks", "Food", "Sweets"])
            self.assertEqual(SubCategory.objects.count(), 18)

            response = self.client.get(reverse("menu"))
            self.assertEqual(response.status_code, 200)
            menu = response.json()
            self.assertEqual(
                [sum(len(section["products"]) for section in category["subcategories"]) for category in menu],
                [57, 13, 14],
            )
            products = {
                (category["name"]["en"], section["name"]["en"], product["name"]["en"]): product
                for category in menu
                for section in category["subcategories"]
                for product in section["products"]
            }
            expected_prices = {
                ("Drinks", "Classic Coffee", "Café Latte (Hot)"): 32000,
                ("Drinks", "Classic Coffee", "Café Latte (Iced)"): 32000,
                ("Drinks", "Flavored Lattes", "Black Cat’s Eye Latte (Iced)"): 45000,
                ("Drinks", "Specialty Coffee", "Raf Coffee"): 40000,
                ("Drinks", "Non-Coffee", "Earl Grey Milk Tea (Hot)"): 35000,
                ("Drinks", "Mojito", "Ice Cream Float Topping"): 15000,
                ("Drinks", "Mojito Floats", "Passion Fruit Mojito Float"): 53000,
                ("Drinks", "Soft Drinks", "Coca-Cola 180 ml"): 18000,
                ("Drinks", "Soft Drinks", "Coca-Cola 500 ml"): 15000,
                ("Food", "Japanese Main Dishes", "NARUTO Shoyu Ramen"): 60000,
                ("Food", "Set Menu", "Additional Soft Drink"): 10000,
                ("Sweets", "Warabi Mochi", "Cocoa Warabi Mochi"): 15000,
                ("Sweets", "French Toast", "Drink Set"): 10000,
                ("Sweets", "Japanese Parfaits", "Seasonal Fruit Parfait"): 120000,
                ("Sweets", "Japanese Parfaits", "Kiwi Parfait"): 100000,
            }
            for key, price in expected_prices.items():
                with self.subTest(product=key):
                    self.assertEqual(products[key]["price"], price)
                    self.assertTrue(all(products[key]["description"][language] for language in LANGUAGES))

            cover, = {product["cover"] for product in products.values()}
            saved_file, = [path for path in Path(media_root).rglob("*") if path.is_file()]
            self.assertEqual(cover, "/media/" + saved_file.relative_to(media_root).as_posix())

            with self.assertRaisesMessage(CommandError, "faqat bo‘sh menyuda ishlaydi"):
                call_command("seed_refined_menu", stdout=StringIO())
            self.assertEqual(Product.objects.count(), 84)
            self.assertTrue(saved_file.is_file())
