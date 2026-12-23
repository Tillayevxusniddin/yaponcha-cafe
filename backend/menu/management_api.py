import json
from copy import copy

from django.contrib.auth import authenticate, login, logout
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Exists, OuterRef, ProtectedError
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST
from rest_framework import serializers, viewsets
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import BasePermission
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from .iiko_storefront import published_scope
from .models import (
    Order,
    LANGUAGES, Category, GalleryPhoto, IikoCatalogSnapshot, IikoCatalogSyncState, IikoProductMapping, OpeningHour, Product, SubCategory,
)

RESOURCES = {
    "products": Product, "categories": Category, "subcategories": SubCategory,
    "gallery": GalleryPhoto, "hours": OpeningHour,
}
ACTIONS = {"GET": "view", "HEAD": "view", "OPTIONS": "view", "POST": "add",
           "PATCH": "change", "PUT": "change", "DELETE": "delete"}
NAMES = tuple(f"name_{language}" for language in LANGUAGES)
DESCRIPTIONS = tuple(f"description_{language}" for language in LANGUAGES)


def permitted(user, model, action):
    return user.is_authenticated and user.is_staff and user.has_perm(f"menu.{action}_{model._meta.model_name}")


def session_data(request):
    user = request.user
    iiko = IikoProductMapping
    automated = IikoCatalogSyncState.objects.filter(storefront_import_enabled=True).exists() if user.is_staff else False
    legacy_archived = bool(user.is_staff and published_scope())
    return {
        "username": user.get_username() if user.is_authenticated and user.is_staff else None,
        "csrf": get_token(request),
        "legacyArchived": legacy_archived,
        "permissions": {
            "orderSecurity": {
                "view": user.is_authenticated and user.is_staff and user.has_perm("menu.view_ordersecuritypolicy"),
                "change": user.is_authenticated and user.is_staff and user.has_perm("menu.change_ordersecuritypolicy"),
                "rotate": user.is_authenticated and user.is_staff and user.has_perm("menu.rotate_order_pin"),
            },
            "orders": {"view": permitted(user, Order, "view"), "reconcile": permitted(user, Order, "reconcile")},
            "iiko": {
                "view": permitted(user, IikoCatalogSnapshot, "view"),
                "add": permitted(user, iiko, "add"),
                "change": permitted(user, iiko, "change"),
                "approve": permitted(user, iiko, "approve"),
                "catalog": permitted(user, IikoCatalogSnapshot, "view"),
                "import_drafts": not automated and permitted(user, Product, "add") and permitted(user, iiko, "add"),
                "sync": (permitted(user, IikoCatalogSnapshot, "view")
                         and permitted(user, IikoCatalogSnapshot, "add")),
            },
            **{
                resource: {
                    action: permitted(user, model, action)
                    and not (resource == "products" and action == "add" and automated)
                    and not (legacy_archived and (resource == "subcategories" or (resource == "categories" and action == "add")))
                    for action in ("view", "add", "change", "delete")
                }
                for resource, model in RESOURCES.items()
            },
        },
    }


@never_cache
@require_GET
def session_view(request):
    return JsonResponse(session_data(request))


@never_cache
@require_POST
def login_view(request):
    try:
        data = json.loads(request.body)
        username, password = data["username"], data["password"]
        if not isinstance(username, str) or not isinstance(password, str):
            raise ValueError
    except (ValueError, TypeError, KeyError):
        return JsonResponse({"detail": "Login va parolni kiriting."}, status=400)
    user = authenticate(request, username=username.strip(), password=password)
    if user is None or not user.is_staff:
        return JsonResponse({"detail": "Login yoki parol noto‘g‘ri."}, status=403)
    login(request, user)
    return JsonResponse(session_data(request))


@never_cache
@require_POST
def logout_view(request):
    logout(request)
    return JsonResponse(session_data(request))


class StaffPermission(BasePermission):
    def has_permission(self, request, view):
        action = ACTIONS.get(request.method)
        model = view.queryset.model
        if not action or not permitted(request.user, model, action):
            return False
        return not ((model == SubCategory or (model == Category and action == "add")) and published_scope())


class EntrySerializer(serializers.ModelSerializer):
    def validate(self, attrs):
        instance = copy(self.instance) if self.instance else self.Meta.model()
        for field, value in attrs.items():
            setattr(instance, field, value)
        try:
            instance.clean()
        except ValidationError as error:
            raise serializers.ValidationError(error.message_dict) from error
        return attrs


class CategoryEditor(EntrySerializer):
    iiko_scope = serializers.CharField(read_only=True)
    iiko_name = serializers.SerializerMethodField()

    def get_iiko_name(self, instance):
        if not instance.iiko_uuid:
            return None
        if "category_source_names" not in self.context:
            from .iiko_external_menu import active_external_menu
            from .iiko_storefront import scope_key

            snapshot = active_external_menu()
            self.context["category_source_names"] = {
                (scope_key(vars(snapshot)), uid): name
                for uid, name in snapshot.items.order_by().values_list("category_id", "category_name").distinct()
            } if snapshot else {}
        return self.context["category_source_names"].get((instance.iiko_scope, instance.iiko_uuid))

    class Meta:
        model = Category
        fields = ("id", *NAMES, "position", "iiko_scope", "iiko_uuid", "iiko_name")


class SubCategoryEditor(EntrySerializer):
    class Meta:
        model = SubCategory
        fields = ("id", *NAMES, "position", "category")


class ProductEditor(EntrySerializer):
    cover = serializers.ImageField()
    iiko_managed = serializers.BooleanField(read_only=True, default=False)

    def get_fields(self):
        fields = super().get_fields()
        if isinstance(self.instance, Product) and self.instance.iiko_uuid:
            for name in (*NAMES, *DESCRIPTIONS):
                fields[name].allow_blank = True
        return fields

    def validate(self, attrs):
        instance = self.instance
        if not instance and IikoCatalogSyncState.objects.filter(storefront_import_enabled=True).exists():
            raise serializers.ValidationError({"detail": "Mahsulot iiko orqali yaratiladi."})
        if instance and instance.status == Product.Status.ARCHIVED:
            raise serializers.ValidationError({"detail": "Arxivdagi mahsulot saqlanadi."})
        if attrs.get("status") == Product.Status.ARCHIVED:
            raise serializers.ValidationError({"status": "Arxivlash katalogni almashtirish orqali bajariladi."})
        if instance and instance.iiko_uuid and (
            attrs.get("category", instance.category).pk != instance.category_id
            or getattr(attrs.get("subcategory", instance.subcategory), "pk", None) != instance.subcategory_id
        ):
            raise serializers.ValidationError({"category": "Kategoriya iiko orqali boshqariladi."})
        if instance and (instance.iiko_uuid or instance.iiko_mappings.exists()):
            if "price" in attrs and attrs["price"] != instance.price:
                raise serializers.ValidationError({"price": "Bog‘langan mahsulot narxi iiko orqali boshqariladi."})
            if instance.status == Product.Status.DRAFT and attrs.get("status") == Product.Status.PUBLIC:
                if instance.iiko_uuid and not instance.iiko_available:
                    raise serializers.ValidationError({"status": "Taklif iiko menyusida mavjud emas."})
                if not instance.iiko_uuid and not attrs.get("cover", instance.cover):
                    raise serializers.ValidationError({"cover": "Nashr qilishdan oldin rasm yuklang."})
                if any(not attrs.get(field, getattr(instance, field)).strip() for field in (*NAMES, *DESCRIPTIONS)):
                    raise serializers.ValidationError({"status": "Nashr qilishdan oldin tarjima va tavsiflarni to‘ldiring."})
        return super().validate(attrs)

    class Meta:
        model = Product
        fields = ("id", *NAMES, *DESCRIPTIONS, "position", "category", "subcategory", "price", "cover", "status",
                  "iiko_managed", "iiko_uuid", "iiko_name", "iiko_offers", "iiko_available")

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["cover"] = instance.cover.url if instance.cover else None
        return data


class MenuEditor(viewsets.ModelViewSet):
    authentication_classes = (SessionAuthentication,)
    permission_classes = (StaffPermission,)
    renderer_classes = (JSONRenderer,)
    pagination_class = None

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        return response

    def destroy(self, request, *args, **kwargs):
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            return Response({"detail": "Avval biriktirilgan mahsulotlarni boshqa bo‘limga ko‘chiring."}, status=409)


class MediaEditor(MenuEditor):
    def get_queryset(self):
        queryset = super().get_queryset()
        if self.action in {"update", "partial_update", "destroy"}:
            return queryset.select_for_update()
        return queryset

    @transaction.atomic
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

    @transaction.atomic
    def destroy(self, request, *args, **kwargs):
        return super().destroy(request, *args, **kwargs)


class CategoriesView(MenuEditor):
    queryset = Category.objects.all()
    serializer_class = CategoryEditor

    def get_queryset(self):
        queryset = super().get_queryset()
        scope = published_scope()
        return queryset.filter(iiko_scope=scope) if scope else queryset

    def destroy(self, request, *args, **kwargs):
        if self.get_object().iiko_scope:
            return Response({"detail": "Kategoriya iiko orqali boshqariladi."}, status=409)
        return super().destroy(request, *args, **kwargs)


class SubCategoriesView(MenuEditor):
    queryset = SubCategory.objects.all()
    serializer_class = SubCategoryEditor


class ProductsView(MediaEditor):
    queryset = Product.objects.annotate(iiko_managed=Exists(IikoProductMapping.objects.filter(product_id=OuterRef("pk"))))
    serializer_class = ProductEditor

    def get_queryset(self):
        queryset = super().get_queryset()
        scope = published_scope()
        return queryset.filter(iiko_scope=scope) if scope else queryset

    @transaction.atomic
    def destroy(self, request, *args, **kwargs):
        item = self.get_object()
        if item.iiko_managed or item.iiko_uuid or item.status == Product.Status.ARCHIVED:
            return Response({"detail": "Bog‘langan mahsulotni qoralamaga o‘tkazing."}, status=409)
        return super().destroy(request, *args, **kwargs)


class GalleryEditor(EntrySerializer):
    class Meta:
        model = GalleryPhoto
        fields = ("id", *NAMES, "position", "cover")


class OpeningHourEditor(EntrySerializer):
    opens_at = serializers.TimeField(format="%H:%M", allow_null=True, required=False)
    closes_at = serializers.TimeField(format="%H:%M", allow_null=True, required=False)

    class Meta:
        model = OpeningHour
        fields = ("id", "weekday", "date", "is_closed", "opens_at", "closes_at")


class GalleryView(MediaEditor):
    queryset = GalleryPhoto.objects.all()
    serializer_class = GalleryEditor


class OpeningHoursView(MenuEditor):
    queryset = OpeningHour.objects.all()
    serializer_class = OpeningHourEditor
