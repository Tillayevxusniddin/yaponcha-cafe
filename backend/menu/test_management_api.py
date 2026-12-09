from io import BytesIO
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import Client, TestCase
from PIL import Image

from .models import Category, GalleryPhoto, Product
from .tests import translations

BASE = "/api/admin/"


class ManagementApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        users.create_superuser("owner", password="owner-test-password")
        cls.staff = users.create_user("staff", is_staff=True)

    def test_model_permissions_and_csrf(self):
        client = Client(enforce_csrf_checks=True)
        self.assertEqual(client.get(BASE + "products/").status_code, 403)
        client.force_login(self.staff)
        self.assertEqual(client.get(BASE + "products/").status_code, 403)
        client.logout()

        credentials = {"username": "owner", "password": "owner-test-password"}
        self.assertEqual(client.post(BASE + "login/", credentials, content_type="application/json").status_code, 403)
        token = client.get(BASE + "session/").json()["csrf"]
        session = client.post(
            BASE + "login/", credentials, content_type="application/json", headers={"X-CSRFToken": token}
        ).json()
        self.assertEqual(session["username"], "owner")
        self.assertTrue(session["permissions"]["products"]["change"])
        self.assertEqual(client.post(BASE + "categories/", translations("name", "Ichimliklar")).status_code, 403)
        self.assertEqual(client.post(BASE + "logout/", headers={"X-CSRFToken": session["csrf"]}).status_code, 200)
        self.assertEqual(client.get(BASE + "categories/").status_code, 403)

    def test_product_lifecycle_and_category_protection(self):
        self.client.force_login(get_user_model().objects.get(username="owner"))
        response = self.client.post(BASE + "categories/", translations("name", "Mavsumiy"))
        self.assertEqual(response.status_code, 201)
        category = response.json()["id"]
        other = Category.objects.create(**translations("name", "Taomlar"))
        response = self.client.post(BASE + "subcategories/", {
            **translations("name", "Maxsus"), "category": other.pk,
        })
        self.assertEqual(response.status_code, 201)
        subcategory = response.json()["id"]

        with TemporaryDirectory() as media_root, self.settings(MEDIA_ROOT=media_root):
            image = BytesIO()
            Image.new("RGB", (2, 2)).save(image, format="PNG")
            response = self.client.post(BASE + "products/", {
                **translations("name", "Matcha"),
                **translations("description", "Tavsif"),
                "category": category, "subcategory": "", "price": 45000, "status": "draft",
                "cover": SimpleUploadedFile("matcha.png", image.getvalue(), "image/png"),
            })
            self.assertEqual(response.status_code, 201, response.json())
            item = response.json()
            url = f'{BASE}products/{item["id"]}/'
            category_url = f"{BASE}categories/{category}/"
            self.assertIsNone(item["subcategory"])
            self.assertEqual(self.client.get("/api/menu/").json()[0]["products"], [])
            self.assertEqual(self.client.delete(category_url).status_code, 409)
            invalid = self.client.patch(url, {"subcategory": subcategory}, content_type="application/json")
            self.assertEqual(invalid.status_code, 400)
            self.assertIn("subcategory", invalid.json())

            published = self.client.patch(url, {"status": "public"}, content_type="application/json")
            self.assertEqual(published.status_code, 200)
            self.assertEqual(published.json()["cover"], item["cover"])
            self.assertEqual(self.client.get("/api/menu/").json()[0]["products"][0]["id"], item["id"])
            product = Product.objects.get(pk=item["id"])
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.client.delete(url).status_code, 204)
            self.assertFalse(product.cover.storage.exists(product.cover.name))
            self.assertEqual(self.client.delete(category_url).status_code, 204)

    def test_shared_cover_is_deleted_only_after_the_last_use(self):
        self.client.force_login(get_user_model().objects.get(username="owner"))
        category = Category.objects.create(**translations("name", "Mavsumiy"))
        with TemporaryDirectory() as media_root, self.settings(MEDIA_ROOT=media_root):
            image = BytesIO()
            Image.new("RGB", (2, 2)).save(image, format="PNG")
            first = Product.objects.create(
                category=category, price=12000,
                cover=SimpleUploadedFile("shared.png", image.getvalue(), "image/png"),
                **translations("name", "Birinchi"), **translations("description", "Tavsif"),
            )
            second = Product.objects.create(
                category=category, price=15000, cover=first.cover.name,
                **translations("name", "Ikkinchi"), **translations("description", "Tavsif"),
            )
            cover = first.cover

            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.delete(f"{BASE}products/{first.pk}/")
                self.assertEqual(response.status_code, 204)
            self.assertTrue(cover.storage.exists(cover.name))

            with self.captureOnCommitCallbacks(execute=True):
                second.cover = SimpleUploadedFile("replacement.png", image.getvalue(), "image/png")
                second.save(update_fields=["cover"])
            self.assertFalse(cover.storage.exists(cover.name))
            self.assertTrue(second.cover.storage.exists(second.cover.name))

    def test_gallery_file_survives_rollback_and_is_deleted_after_commit(self):
        self.client.force_login(get_user_model().objects.get(username="owner"))
        with TemporaryDirectory() as media_root, self.settings(MEDIA_ROOT=media_root):
            image = BytesIO()
            Image.new("RGB", (2, 2)).save(image, format="PNG")
            photo = GalleryPhoto.objects.create(
                cover=SimpleUploadedFile("gallery.png", image.getvalue(), "image/png"),
                **translations("name", "Galereya"),
            )
            url = f"{BASE}gallery/{photo.pk}/"
            with self.captureOnCommitCallbacks(execute=True) as callbacks:
                with transaction.atomic():
                    self.assertEqual(self.client.delete(url).status_code, 204)
                    transaction.set_rollback(True)
            self.assertEqual(callbacks, [])
            self.assertTrue(photo.cover.storage.exists(photo.cover.name))

            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.client.delete(url).status_code, 204)
            self.assertFalse(photo.cover.storage.exists(photo.cover.name))
