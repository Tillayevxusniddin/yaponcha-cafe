from io import BytesIO
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models import ProtectedError
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from .models import LANGUAGES, Category, Product, SubCategory


def translations(field, value):
    return {f"{field}_{language}": f"{value} ({language})" for language in LANGUAGES}


class MenuTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.drinks = Category.objects.create(**translations("name", "Ichimliklar"))
        cls.food = Category.objects.create(**translations("name", "Taomlar"))
        cls.hot = SubCategory.objects.create(category=cls.drinks, **translations("name", "Issiq ichimliklar"))
        cls.public = cls.make_product(cls.drinks, cls.hot, Product.Status.PUBLIC)
        cls.draft = cls.make_product(cls.food, None, Product.Status.DRAFT)
        cls.admin = get_user_model().objects.create_superuser("menu-admin")

    @staticmethod
    def make_product(category, subcategory, status):
        return Product.objects.create(
            category=category,
            subcategory=subcategory,
            status=status,
            price=45000,
            cover="products/matcha.webp",
            **translations("name", "Matcha"),
            **translations("description", "Tavsif"),
        )

    def test_public_menu_hides_drafts_and_updates_after_publish(self):
        url = reverse("menu")
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        drinks, food = response.json()
        item, = drinks["subcategories"][0]["products"]
        self.assertEqual(item["id"], self.public.id)
        self.assertEqual(item["description"]["ja"], "Tavsif (ja)")
        self.assertEqual(item["price"], 45000)
        self.assertEqual(item["cover"], "/media/products/matcha.webp")
        self.assertEqual(food["products"], [])
        self.draft.status = Product.Status.PUBLIC
        self.draft.save()
        self.assertEqual(self.client.get(url).json()[1]["products"][0]["id"], self.draft.id)

    def test_public_menu_cannot_be_written_to(self):
        self.assertEqual(self.client.post(reverse("menu"), {}).status_code, 405)

    def test_category_is_protected_even_if_only_drafts_use_it(self):
        with self.assertRaises(ProtectedError):
            self.food.delete()
        self.draft.category = self.drinks
        self.draft.save()
        self.food.delete()

    def test_admin_requires_login_and_validates_subcategory(self):
        url = reverse("admin:menu_product_change", args=[self.public.pk])
        self.assertRedirects(self.client.get(url), f"/django-admin/login/?next={url}")
        self.client.force_login(self.admin)
        response = self.client.post(url, {
            "category": self.food.pk,
            "subcategory": self.hot.pk,
            "status": Product.Status.PUBLIC,
            "price": self.public.price,
            "position": 0,
            **translations("name", "Matcha"),
            **translations("description", "Tavsif"),
            "_save": "Saqlash",
        })
        self.assertFormError(response.context["adminform"].form, "subcategory",
                             "Tanlangan subkategoriya ushbu kategoriyaga tegishli emas.")
        self.public.refresh_from_db()
        self.assertEqual(self.public.category, self.drinks)

    def test_admin_adds_product_with_cover_and_changes_visibility_from_list(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("admin:menu_category_add"), {
            **translations("name", "Mavsumiy"),
            "position": 10,
            "_save": "Saqlash",
        })
        self.assertEqual(response.status_code, 302)
        category = Category.objects.get(name_uz="Mavsumiy (uz)")

        with TemporaryDirectory() as media_root, self.settings(MEDIA_ROOT=media_root):
            buffer = BytesIO()
            Image.new("RGB", (2, 2)).save(buffer, format="PNG")
            response = self.client.post(reverse("admin:menu_product_add"), {
                "category": category.pk,
                "subcategory": "",
                "status": Product.Status.DRAFT,
                "price": 42000,
                "position": 0,
                "cover": SimpleUploadedFile("seasonal.png", buffer.getvalue(), "image/png"),
                **translations("name", "Mavsumiy matcha"),
                **translations("description", "Matcha tavsifi"),
                "_save": "Saqlash",
            })
            self.assertEqual(response.status_code, 302)
            product = Product.objects.get(category=category)
            self.assertTrue(product.cover.storage.exists(product.cover.name))

            menu_url = reverse("menu")
            change_list = reverse("admin:menu_product_changelist") + "?q=Mavsumiy"
            for status, visible in ((Product.Status.PUBLIC, True), (Product.Status.DRAFT, False)):
                response = self.client.post(change_list, {
                    "form-TOTAL_FORMS": 1,
                    "form-INITIAL_FORMS": 1,
                    "form-0-id": product.pk,
                    "form-0-status": status,
                    "_save": "Saqlash",
                })
                self.assertEqual(response.status_code, 302)
                product.refresh_from_db()
                self.assertEqual(product.status, status)
                menu = self.client.get(menu_url).json()
                products = next(item["products"] for item in menu if item["id"] == category.pk)
                self.assertEqual(
                    [(item["id"], item["cover"], item["price"]) for item in products],
                    [(product.pk, product.cover.url, 42000)] if visible else [],
                )
