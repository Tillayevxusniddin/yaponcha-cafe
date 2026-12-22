from django.contrib import admin

from .models import Category, Product, SubCategory

admin.site.site_header = "Yaponcha Anime Cafe"
admin.site.index_title = "Menyuni boshqarish"

NAME_FIELDS = ("name_uz", "name_ru", "name_en", "name_ja")


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name_uz", "position")
    search_fields = NAME_FIELDS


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
        if obj and obj.iiko_mappings.exists():
            return ("price",)
        return super().get_readonly_fields(request, obj)

    fieldsets = (
        (None, {"fields": ("category", "subcategory", "price", "cover", "status", "position")}),
        ("Nomi", {"fields": NAME_FIELDS}),
        ("Tavsifi", {"fields": ("description_uz", "description_ru", "description_en", "description_ja")}),
    )
