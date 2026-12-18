import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

ENV_FILE = Path(os.environ.get("YAPONCHA_ENV_FILE", "/etc/yaponcha/yaponcha.env"))
if not ENV_FILE.is_file():
    raise ImproperlyConfigured(f"Production env file does not exist: {ENV_FILE}")
load_dotenv(ENV_FILE)

REQUIRED_ENV = (
    "DJANGO_SECRET_KEY",
    "DJANGO_ALLOWED_HOSTS",
    "DJANGO_CSRF_TRUSTED_ORIGINS",
    "DB_NAME",
    "DB_USER",
    "DB_PASSWORD",
    "DB_HOST",
    "DB_PORT",
)
missing = [
    key for key in REQUIRED_ENV
    if not os.environ.get(key, "").strip() or os.environ[key].startswith("REPLACE_")
]
if missing:
    raise ImproperlyConfigured(f"Fill production settings: {', '.join(missing)}")

from .settings import *  # noqa: E402,F403

DEBUG = False
SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]
ALLOWED_HOSTS = [host.strip() for host in os.environ["DJANGO_ALLOWED_HOSTS"].split(",") if host.strip()]
CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.environ["DJANGO_CSRF_TRUSTED_ORIGINS"].split(",")
    if origin.strip()
]
WSGI_APPLICATION = "config.wsgi.application"

STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_ROOT = Path(os.environ.get("YAPONCHA_MEDIA_ROOT", "/srv/yaponcha/shared/media"))
FILE_UPLOAD_PERMISSIONS = 0o640
FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o2750

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = int(os.environ.get("DJANGO_HSTS_SECONDS", "0"))

# Order-access entries contain only fixed outcome codes, never request inputs.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"order_access": {"class": "logging.StreamHandler"}},
    "loggers": {"menu.order_security_api": {"handlers": ["order_access"], "level": "INFO", "propagate": False}},
}
