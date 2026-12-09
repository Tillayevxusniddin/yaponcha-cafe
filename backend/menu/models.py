from django.core.exceptions import ValidationError
from django.db import models, router, transaction
from django.db.models.signals import pre_delete
from django.dispatch import receiver

LANGUAGES = ("uz", "ru", "en", "ja")


class MenuEntry(models.Model):
    name_uz = models.CharField("Nomi (UZ)", max_length=160)
    name_ru = models.CharField("Nomi (RU)", max_length=160)
    name_en = models.CharField("Nomi (EN)", max_length=160)
    name_ja = models.CharField("Nomi (JA)", max_length=160)
    position = models.PositiveIntegerField("Tartib", default=0)

    class Meta:
        abstract = True
        ordering = ("position", "pk")

    def __str__(self):
        return self.name_uz


class Category(MenuEntry):
    class Meta(MenuEntry.Meta):
        verbose_name = "Kategoriya"
        verbose_name_plural = "Kategoriyalar"


class SubCategory(MenuEntry):
    category = models.ForeignKey(
        Category, verbose_name="Kategoriya", related_name="subcategories", on_delete=models.CASCADE
    )

    class Meta(MenuEntry.Meta):
        verbose_name = "Subkategoriya"
        verbose_name_plural = "Subkategoriyalar"

    def __str__(self):
        return f"{self.category} / {self.name_uz}"

    def clean(self):
        super().clean()
        if self.pk and self.category_id and self.products.exclude(category_id=self.category_id).exists():
            raise ValidationError(
                {"category": "Avval shu subkategoriyadagi mahsulotlarni boshqa bo‘limga ko‘chiring."}
            )


class CoverEntry(MenuEntry):
    class Meta(MenuEntry.Meta):
        abstract = True

    def save(self, *, force_insert=False, force_update=False, using=None, update_fields=None):
        using = using or router.db_for_write(type(self), instance=self)
        save_options = {
            "force_insert": force_insert, "force_update": force_update,
            "using": using, "update_fields": update_fields,
        }
        if self.pk is None or (update_fields is not None and "cover" not in update_fields):
            return super().save(**save_options)

        with transaction.atomic(using=using):
            previous = self.saved_cover(using)
            super().save(**save_options)
            if previous != self.cover.name:
                delete_unused_cover(self.cover.storage, previous, using)

    def saved_cover(self, using):
        return (type(self).objects.using(using).select_for_update()
                .filter(pk=self.pk).values_list("cover", flat=True).first())


class Product(CoverEntry):
    class Status(models.TextChoices):
        DRAFT = "draft", "Qoralama"
        PUBLIC = "public", "Ommaviy"

    category = models.ForeignKey(
        Category, verbose_name="Kategoriya", related_name="products", on_delete=models.PROTECT
    )
    subcategory = models.ForeignKey(
        SubCategory, verbose_name="Subkategoriya", related_name="products",
        on_delete=models.PROTECT, null=True, blank=True,
    )
    description_uz = models.TextField("Tavsif (UZ)")
    description_ru = models.TextField("Tavsif (RU)")
    description_en = models.TextField("Tavsif (EN)")
    description_ja = models.TextField("Tavsif (JA)")
    price = models.PositiveIntegerField("Narx (so‘m)")
    cover = models.ImageField("Muqova rasmi", upload_to="products/")
    status = models.CharField("Holat", max_length=6, choices=Status.choices, default=Status.DRAFT)

    class Meta(MenuEntry.Meta):
        verbose_name = "Mahsulot"
        verbose_name_plural = "Mahsulotlar"

    def clean(self):
        super().clean()
        if self.subcategory_id and self.category_id != self.subcategory.category_id:
            raise ValidationError({"subcategory": "Tanlangan subkategoriya ushbu kategoriyaga tegishli emas."})


class GalleryPhoto(CoverEntry):
    cover = models.ImageField("Rasm", upload_to="gallery/")

    class Meta(MenuEntry.Meta):
        verbose_name = "Galereya rasmi"
        verbose_name_plural = "Galereya rasmlari"


def delete_unused_cover(storage, name, using):
    if not name:
        return

    def remove():
        # The seed reuses one physical file across multiple products.
        if not any(model.objects.using(using).filter(cover=name).exists() for model in (Product, GalleryPhoto)):
            storage.delete(name)

    transaction.on_commit(remove, using=using, robust=True)


@receiver(pre_delete, sender=Product)
@receiver(pre_delete, sender=GalleryPhoto)
def remove_deleted_cover(sender, instance, using, **kwargs):
    delete_unused_cover(instance.cover.storage, instance.saved_cover(using), using)


class OpeningHour(models.Model):
    class Day(models.IntegerChoices):
        MONDAY = 0, "Dushanba"
        TUESDAY = 1, "Seshanba"
        WEDNESDAY = 2, "Chorshanba"
        THURSDAY = 3, "Payshanba"
        FRIDAY = 4, "Juma"
        SATURDAY = 5, "Shanba"
        SUNDAY = 6, "Yakshanba"

    weekday = models.PositiveSmallIntegerField("Hafta kuni", choices=Day.choices, unique=True, null=True, blank=True)
    date = models.DateField("Istisno sanasi", unique=True, null=True, blank=True)
    is_closed = models.BooleanField("Yopiq", default=False)
    opens_at = models.TimeField("Ochilish", null=True, blank=True)
    closes_at = models.TimeField("Yopilish", null=True, blank=True)

    class Meta:
        verbose_name = "Ish vaqti"
        verbose_name_plural = "Ish vaqtlari"
        ordering = ("weekday", "date")
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(weekday__in=range(7), weekday__isnull=False, date__isnull=True)
                    | models.Q(weekday__isnull=True, date__isnull=False)
                ),
                name="opening_hour_weekday_or_date",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(is_closed=True, opens_at__isnull=True, closes_at__isnull=True)
                    | models.Q(is_closed=False, opens_at__isnull=False, closes_at__gt=models.F("opens_at"), closes_at__isnull=False)
                ),
                name="opening_hour_closed_or_valid_interval",
            ),
        ]

    def clean(self):
        super().clean()
        if (self.weekday is None) == (self.date is None):
            raise ValidationError({"__all__": "Hafta kuni yoki istisno sanasini tanlang."})
        if self.is_closed:
            if self.opens_at is not None or self.closes_at is not None:
                raise ValidationError({"opens_at": "Yopiq kun uchun vaqt maydonlarini bo‘sh qoldiring."})
        elif self.opens_at is None or self.closes_at is None or self.closes_at <= self.opens_at:
            raise ValidationError({"closes_at": "Yopilish vaqti ochilish vaqtidan keyin bo‘lishi kerak."})
