from collections import defaultdict

from django.db.models import Prefetch, Q
from django.utils.functional import cached_property
from django.utils.timezone import localdate
from rest_framework import serializers
from rest_framework.generics import ListAPIView
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from .iiko_pricing import catalog_variants, current_pricing
from .iiko_storefront import public_products, published_scope
from .models import LANGUAGES, Category, GalleryPhoto, IikoProductMapping, OpeningHour, Product, SubCategory


def translations(entry, field):
    fallback = entry.iiko_name if field == "name" and isinstance(entry, Product) and entry.iiko_uuid else ""
    return {language: getattr(entry, f"{field}_{language}") or fallback for language in LANGUAGES}


class MenuEntrySerializer(serializers.ModelSerializer):
    name = serializers.SerializerMethodField()

    def get_name(self, entry):
        return translations(entry, "name")


class ProductSerializer(MenuEntrySerializer):
    description = serializers.SerializerMethodField()
    cover = serializers.SerializerMethodField()
    price = serializers.SerializerMethodField()

    def get_price(self, product):
        return self.context.get("iiko_prices", {}).get(product.pk, None if product.iiko_uuid else product.price)

    def get_description(self, product):
        return translations(product, "description")

    def get_cover(self, product):
        return product.cover.url if product.cover else "/images/yaponcha_logo.svg"

    class Meta:
        model = Product
        fields = ("id", "name", "description", "price", "cover")


class SubCategorySerializer(MenuEntrySerializer):
    products = ProductSerializer(source="public_products", many=True)

    class Meta:
        model = SubCategory
        fields = ("id", "name", "products")


class CategorySerializer(MenuEntrySerializer):
    subcategories = SubCategorySerializer(many=True)
    products = ProductSerializer(source="public_products", many=True)

    class Meta:
        model = Category
        fields = ("id", "name", "products", "subcategories")


class MenuView(ListAPIView):
    serializer_class = CategorySerializer
    permission_classes = (AllowAny,)
    authentication_classes = ()
    renderer_classes = (JSONRenderer,)

    @cached_property
    def storefront_scope(self):
        return published_scope()

    def get_serializer_context(self):
        context = super().get_serializer_context()
        prices = dict.fromkeys(IikoProductMapping.objects.filter(
            product__in=public_products(self.storefront_scope),
        ).values_list("product_id", flat=True))
        if prices:
            catalog, external = current_pricing()
            grouped = defaultdict(set)
            for mapping, price in catalog_variants(catalog, external):
                grouped[mapping.product_id].add(price)
            prices.update({key: values.pop() for key, values in grouped.items() if len(values) == 1})
        context["iiko_prices"] = prices
        return context

    def get_queryset(self):
        products = public_products(self.storefront_scope)
        subcategories = SubCategory.objects.prefetch_related(
            Prefetch("products", queryset=products, to_attr="public_products")
        )
        categories = Category.objects.filter(iiko_scope=self.storefront_scope)
        if self.storefront_scope:
            categories = categories.filter(products__in=products).distinct()
        return categories.prefetch_related(
            Prefetch("products", queryset=products.filter(subcategory__isnull=True), to_attr="public_products"),
            Prefetch("subcategories", queryset=subcategories),
        )


class CafeView(APIView):
    permission_classes = (AllowAny,)
    authentication_classes = ()
    renderer_classes = (JSONRenderer,)

    def get(self, request):
        hours = OpeningHour.objects.filter(Q(weekday__isnull=False) | Q(date__gte=localdate()))
        return Response({
            "gallery": [
                {"id": photo.pk, "caption": translations(photo, "name"), "cover": photo.cover.url}
                for photo in GalleryPhoto.objects.all()
            ],
            "hours": [
                {"weekday": item.weekday, "date": item.date, "is_closed": item.is_closed,
                 "opens_at": item.opens_at.strftime("%H:%M") if item.opens_at else None,
                 "closes_at": item.closes_at.strftime("%H:%M") if item.closes_at else None}
                for item in hours
            ],
        })
