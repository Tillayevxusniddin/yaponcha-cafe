import os

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email


class Command(BaseCommand):
    help = "Lokal baza uchun .env faylidagi ma’lumotlardan admin hisobini yaratadi."

    def handle(self, *args, **options):
        host = settings.DATABASES["default"]["HOST"]
        if not settings.DEBUG or host not in {"127.0.0.1", "localhost", "::1"}:
            raise CommandError("Bu seed faqat lokal ishlab chiqish bazasi uchun.")

        email = os.environ.get("LOCAL_ADMIN_EMAIL", "").strip().lower()
        password = os.environ.get("LOCAL_ADMIN_PASSWORD", "")
        if not email or not password:
            raise CommandError("LOCAL_ADMIN_EMAIL va LOCAL_ADMIN_PASSWORD qiymatlarini kiriting.")
        try:
            validate_email(email)
        except ValidationError as error:
            raise CommandError("LOCAL_ADMIN_EMAIL qiymati email manzili bo‘lishi kerak.") from error

        users = get_user_model().objects
        user, created = users.get_or_create(
            username=email,
            defaults={
                "email": email,
                "password": make_password(password),
                "is_staff": True,
                "is_superuser": True,
            },
        )
        if not created and (not user.is_superuser or not user.is_staff or not user.is_active):
            raise CommandError("Bu login boshqa hisob uchun ishlatilgan.")
        if not created and not user.check_password(password):
            raise CommandError("Mavjud admin paroli .env faylidagi paroldan farq qiladi.")
        self.stdout.write(self.style.SUCCESS("Lokal admin yaratildi." if created else "Lokal admin allaqachon mavjud."))
