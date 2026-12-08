from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from rest_framework.routers import SimpleRouter

from menu.api import CafeView, MenuView
from menu.management_api import (
    CategoriesView, GalleryView, OpeningHoursView, ProductsView, SubCategoriesView,
    login_view, logout_view, session_view,
)

router = SimpleRouter()
router.register("categories", CategoriesView)
router.register("subcategories", SubCategoriesView)
router.register("products", ProductsView)
router.register("gallery", GalleryView)
router.register("hours", OpeningHoursView)

urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("api/admin/session/", session_view),
    path("api/admin/login/", login_view),
    path("api/admin/logout/", logout_view),
    path("api/admin/", include(router.urls)),
    path("api/menu/", MenuView.as_view(), name="menu"),
    path("api/cafe/", CafeView.as_view(), name="cafe"),
]
urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
