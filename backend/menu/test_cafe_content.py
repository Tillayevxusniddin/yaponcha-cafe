from datetime import timedelta
from io import BytesIO
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils.timezone import localdate
from PIL import Image

from .models import LANGUAGES


class CafeContentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_superuser("cafe-owner")

    def test_gallery_changes_appear_in_public_feed(self):
        self.assertEqual(self.client.get("/api/admin/gallery/").status_code, 403)
        self.client.force_login(self.owner)
        with TemporaryDirectory() as media_root, self.settings(MEDIA_ROOT=media_root):
            image = BytesIO()
            Image.new("RGB", (2, 2)).save(image, format="PNG")
            response = self.client.post("/api/admin/gallery/", {
                **{f"name_{language}": f"Nodate {language}" for language in LANGUAGES},
                "position": 1,
                "cover": SimpleUploadedFile("nodate.png", image.getvalue(), "image/png"),
            })
            self.assertEqual(response.status_code, 201, response.json())
            photo = response.json()
            url = f'/api/admin/gallery/{photo["id"]}/'
            self.assertEqual(self.client.patch(url, {"name_uz": "Ochiq joy"}, content_type="application/json").status_code, 200)
            (public_photo,) = self.client.get("/api/cafe/").json()["gallery"]
            self.assertEqual(public_photo["caption"]["uz"], "Ochiq joy")
            self.assertTrue(public_photo["cover"].endswith("/nodate.png"))
            self.assertEqual(self.client.delete(url).status_code, 204)
            self.assertEqual(self.client.get("/api/cafe/").json()["gallery"], [])

    def test_weekly_hours_and_closed_exception(self):
        self.assertEqual(self.client.get("/api/admin/hours/").status_code, 403)
        self.client.force_login(self.owner)
        weekly = self.client.get("/api/admin/hours/").json()
        self.assertEqual(len(weekly), 7)
        url = f'/api/admin/hours/{weekly[0]["id"]}/'
        invalid = self.client.patch(url, {"closes_at": "08:00"}, content_type="application/json")
        self.assertEqual(invalid.status_code, 400)
        changed = self.client.patch(url, {"opens_at": "10:00"}, content_type="application/json")
        self.assertEqual(changed.status_code, 200)
        today = localdate().isoformat()
        yesterday = (localdate() - timedelta(days=1)).isoformat()
        for date in (today, yesterday):
            result = self.client.post("/api/admin/hours/", {
                "date": date, "is_closed": True, "opens_at": None, "closes_at": None,
            }, content_type="application/json")
            self.assertEqual(result.status_code, 201, result.json())
        hours = self.client.get("/api/cafe/").json()["hours"]
        self.assertEqual(next(row for row in hours if row["weekday"] == 0)["opens_at"], "10:00")
        self.assertTrue(next(row for row in hours if row["date"] == today)["is_closed"])
        self.assertFalse(any(row["date"] == yesterday for row in hours))
