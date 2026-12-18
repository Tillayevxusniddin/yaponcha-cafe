from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from rest_framework.routers import SimpleRouter

from menu.api import CafeView, MenuView
from menu.cart import CartCatalogView
from menu.checkout import CheckoutValidationView
from menu.iiko_admin import IikoAdminView
from menu.order_api import AdminOrderReconcileView, AdminOrdersView, PublicOrderStatusView, PublicOrderView
from menu.order_security_api import AdminOrderPinView, AdminOrderSecurityView, OrderAuthorizationView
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
router.register("iiko", IikoAdminView, basename="iiko-admin")

urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("api/admin/session/", session_view),
    path("api/admin/orders/", AdminOrdersView.as_view()),
    path("api/admin/orders/<int:pk>/reconcile/", AdminOrderReconcileView.as_view()),
    path("api/orders/", PublicOrderView.as_view()),
    path("api/orders/authorize/", OrderAuthorizationView.as_view()),
    path("api/admin/order-security/", AdminOrderSecurityView.as_view()),
    path("api/admin/order-security/pin/", AdminOrderPinView.as_view()),
    path("api/orders/status/", PublicOrderStatusView.as_view()),
    path("api/admin/login/", login_view),
    path("api/admin/logout/", logout_view),
    path("api/admin/", include(router.urls)),
    path("api/menu/", MenuView.as_view(), name="menu"),
    path("api/cart/catalog/", CartCatalogView.as_view(), name="cart-catalog"),
    path("api/checkout/validate/", CheckoutValidationView.as_view(), name="checkout-validate"),
    path("api/cafe/", CafeView.as_view(), name="cafe"),
]
urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
