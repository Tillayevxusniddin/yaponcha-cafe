import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DEBUG = True
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "django-insecure-yaponcha-local-development")
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]"]
CSRF_TRUSTED_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "menu",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("DB_NAME", "yaponcha"),
        "USER": os.environ.get("DB_USER", "postgres"),
        "PASSWORD": os.environ.get("DB_PASSWORD", ""),
        "HOST": os.environ.get("DB_HOST", "127.0.0.1"),
        "PORT": os.environ.get("DB_PORT", "5432"),
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "uz"
TIME_ZONE = "Asia/Tashkent"
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
STATIC_URL = "/static/"
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

IIKO_EXTERNAL_MENU_ID = os.environ.get("IIKO_EXTERNAL_MENU_ID", "102868").strip()
IIKO_EXTERNAL_MENU_ORGANIZATION_ID = os.environ.get(
    "IIKO_EXTERNAL_MENU_ORGANIZATION_ID", "49c09021-8a12-4ab1-b80e-69f44783b2ab",
).strip()
IIKO_EXTERNAL_MENU_PRICE_CATEGORY_ID = os.environ.get("IIKO_EXTERNAL_MENU_PRICE_CATEGORY_ID", "").strip() or None

SHOPPING_CART_ENABLED = os.environ.get("SHOPPING_CART_ENABLED", "").strip().lower() == "true"
SHOPPING_CART_TERMINAL_GROUP_ID = os.environ.get("SHOPPING_CART_TERMINAL_GROUP_ID", "").strip()

CHECKOUT_ENABLED = os.environ.get("CHECKOUT_ENABLED", "").strip().lower() == "true"

ORDER_SUBMISSION_ENABLED = os.environ.get("ORDER_SUBMISSION_ENABLED", "").strip().lower() == "true"
IIKO_TABLE_ORDER_TYPE_ID = os.environ.get("IIKO_TABLE_ORDER_TYPE_ID", "").strip()
ORDER_TRUSTED_PROXY_IPS = {ip.strip() for ip in os.environ.get("ORDER_TRUSTED_PROXY_IPS", "").split(",") if ip.strip()}
