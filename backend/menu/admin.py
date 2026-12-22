from django.contrib import admin

from .models import Category, Product, SubCategory

admin.site.site_header = "Yaponcha Anime Cafe"
admin.site.index_title = "Menyuni boshqarish"

NAME_FIELDS = ("name_uz", "name_ru", "name_en", "name_ja")


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name_uz", "position")
    search_fields = NAME_FIELDS

    def has_change_permission(self, request, obj=None):
        return not (obj and obj.iiko_scope) and super().has_change_permission(request, obj)


@admin.register(SubCategory)
class SubCategoryAdmin(admin.ModelAdmin):
    list_display = ("name_uz", "category", "position")
    list_filter = ("category",)
    search_fields = NAME_FIELDS
    list_select_related = ("category",)


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name_uz", "category", "subcategory", "price", "status", "position")
    list_editable = ("status",)
    list_filter = ("status", "category", "subcategory")
    search_fields = NAME_FIELDS
    list_select_related = ("category", "subcategory", "subcategory__category")

    def get_readonly_fields(self, request, obj=None):
        if obj and obj.iiko_uuid:
            return ("price", "category", "subcategory", "iiko_name", "iiko_uuid", "iiko_offers")
        if obj and obj.iiko_mappings.exists():
            return ("price",)
        return super().get_readonly_fields(request, obj)

    def has_change_permission(self, request, obj=None):
        return not (obj and obj.status == Product.Status.ARCHIVED) and super().has_change_permission(request, obj)

    def get_fieldsets(self, request, obj=None):
        fields = super().get_fieldsets(request, obj)
        if obj and obj.iiko_uuid:
            return (*fields, ("iiko", {"fields": ("iiko_name", "iiko_uuid", "iiko_offers")}))
        return fields

    fieldsets = (
        (None, {"fields": ("category", "subcategory", "price", "cover", "status", "position")}),
        ("Nomi", {"fields": NAME_FIELDS}),
        ("Tavsifi", {"fields": ("description_uz", "description_ru", "description_en", "description_ja")}),
    )
