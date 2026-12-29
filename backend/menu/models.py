from uuid import uuid4

from django.conf import settings
from django.core.validators import RegexValidator
from django.core.exceptions import ValidationError
from django.db import models, router, transaction
from django.db.models.deletion import ProtectedError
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
    iiko_scope = models.CharField(max_length=180, blank=True, editable=False)
    iiko_uuid = models.UUIDField(null=True, editable=False)

    class Meta(MenuEntry.Meta):
        constraints = [models.UniqueConstraint(fields=("iiko_scope", "iiko_uuid"), name="storefront_iiko_category_key")]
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
        ARCHIVED = "archived", "Arxivlangan"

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
    status = models.CharField("Holat", max_length=8, choices=Status.choices, default=Status.DRAFT)
    iiko_scope = models.CharField(max_length=180, blank=True, editable=False)
    iiko_uuid = models.UUIDField(null=True, editable=False)
    iiko_name = models.CharField(max_length=255, blank=True, editable=False)
    iiko_offers = models.JSONField(default=list, blank=True, editable=False)
    iiko_available = models.BooleanField(default=False, editable=False)

    class Meta(MenuEntry.Meta):
        constraints = [models.UniqueConstraint(fields=("iiko_scope", "iiko_uuid"), name="storefront_iiko_product_key")]
        verbose_name = "Mahsulot"
        verbose_name_plural = "Mahsulotlar"

    def clean(self):
        super().clean()
        if self.subcategory_id and self.category_id != self.subcategory.category_id:
            raise ValidationError({"subcategory": "Tanlangan subkategoriya ushbu kategoriyaga tegishli emas."})
        if self.pk and self.status != self.Status.ARCHIVED and type(self).objects.filter(
            pk=self.pk, status=self.Status.ARCHIVED,
        ).exists():
            raise ValidationError({"status": "Arxivdagi mahsulot saqlanadi."})
        if self.iiko_uuid and self.status == self.Status.PUBLIC:
            if any(
                not getattr(self, f"{field}_{language}").strip()
                for field in ("name", "description") for language in LANGUAGES
            ):
                raise ValidationError({"status": "Nashr qilishdan oldin tarjima va tavsiflarni to‘ldiring."})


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
    if sender is Product and (instance.iiko_uuid or instance.status == Product.Status.ARCHIVED):
        raise ProtectedError("Saqlanadigan katalog mahsuloti.", [instance])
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


class IikoCatalogSnapshot(models.Model):
    organization_id = models.UUIDField()
    organization_name = models.CharField(max_length=255)
    started_at = models.DateTimeField()
    synchronized_at = models.DateTimeField(auto_now_add=True)
    is_active = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("organization_id",), condition=models.Q(is_active=True),
                                    name="iiko_one_active_catalog"),
        ]
        indexes = [models.Index(fields=("organization_id", "-synchronized_at"))]


class IikoCatalogItem(models.Model):
    snapshot = models.ForeignKey(IikoCatalogSnapshot, related_name="items", on_delete=models.CASCADE)
    product_uuid = models.UUIDField()
    article = models.CharField(max_length=64, blank=True)
    name = models.CharField(max_length=255)
    alternate_name = models.CharField(max_length=255, blank=True)
    group_uuid = models.UUIDField(null=True)
    group_name = models.CharField(max_length=255, blank=True)
    product_type = models.CharField(max_length=32)
    base_price = models.DecimalField(max_digits=16, decimal_places=4, null=True)
    sizes = models.JSONField(default=list, blank=True)
    requires_modifiers = models.BooleanField(default=False)

    class Meta:
        ordering = ("name", "product_uuid")
        constraints = [
            models.UniqueConstraint(fields=("snapshot", "product_uuid"), name="iiko_catalog_item_uuid"),
            models.CheckConstraint(condition=models.Q(base_price__gte=0) | models.Q(base_price__isnull=True),
                                   name="iiko_catalog_nonnegative_base"),
        ]
        indexes = [models.Index(fields=("snapshot", "article"))]


class IikoProductMapping(models.Model):
    class ReviewReason(models.TextChoices):
        MAPPING_CHANGED = "mapping_changed", "Bog‘lash o‘zgardi"
        PRICE_CHANGED = "price_changed", "Bazaviy narx o‘zgardi"
        CATALOG_CHANGED = "catalog_changed", "Katalog tafsilotlari o‘zgardi"
        MISSING = "missing", "iiko katalogida topilmadi"
        REVOKED = "revoked", "Tasdiq bekor qilindi"

    IDENTITY_FIELDS = ("product_id", "organization_id", "variant_key", "product_uuid", "size_uuid")

    product = models.ForeignKey(Product, related_name="iiko_mappings", on_delete=models.PROTECT)
    organization_id = models.UUIDField()
    product_uuid = models.UUIDField()
    size_uuid = models.UUIDField(null=True, blank=True)
    variant_key = models.CharField(max_length=40, default="default", validators=[
        RegexValidator(r"\A[a-z0-9]+(?:[-_][a-z0-9]+)*\Z"),
    ])
    is_approved = models.BooleanField(default=False)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    review_reason = models.CharField(max_length=20, choices=ReviewReason.choices, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    approved_external_digest = models.CharField(max_length=64, blank=True)
    catalog_review_reason = models.CharField(max_length=20, choices=ReviewReason.choices, blank=True)

    class Meta:
        permissions = [("approve_iikoproductmapping", "Can approve and revoke iiko product mappings")]
        constraints = [
            models.UniqueConstraint(fields=("organization_id", "product", "variant_key"),
                                    name="iiko_unique_local_variant"),
            models.CheckConstraint(
                condition=(
                    models.Q(is_approved=True, approved_by__isnull=False, approved_at__isnull=False, review_reason="")
                    | models.Q(is_approved=False, approved_by__isnull=True, approved_at__isnull=True)
                ),
                name="iiko_mapping_approval_consistent",
            ),
            models.CheckConstraint(condition=models.Q(variant_key__regex=r"^[a-z0-9]+([-_][a-z0-9]+)*$"),
                                   name="iiko_mapping_valid_variant"),
        ]
        indexes = [models.Index(fields=("organization_id", "product_uuid"))]

    def reset_approval(self, reason):
        self.is_approved = False
        self.approved_by = None
        self.approved_at = None
        self.review_reason = reason
        self.approved_external_digest = ""
        self.catalog_review_reason = ""

    def save(self, *args, **kwargs):
        using = kwargs.get("using") or router.db_for_write(type(self), instance=self)
        with transaction.atomic(using=using):
            if not self._state.adding:
                fields = kwargs.get("update_fields")
                previous = type(self).objects.using(using).select_for_update().values(*self.IDENTITY_FIELDS).get(pk=self.pk)
                changed = any(
                    (fields is None or field in fields or self._meta.get_field(field).name in fields)
                    and previous[field] != getattr(self, field)
                    for field in self.IDENTITY_FIELDS
                )
                if changed:
                    self.reset_approval(self.ReviewReason.MAPPING_CHANGED)
                    if fields is not None:
                        kwargs["update_fields"] = set(fields) | {
                            "is_approved", "approved_by", "approved_at", "review_reason", "approved_external_digest",
                            "catalog_review_reason",
                        }
            return super().save(*args, **kwargs)


class IikoExternalMenuSnapshot(models.Model):
    organization_id = models.UUIDField()
    menu_id = models.CharField(max_length=64)
    menu_name = models.CharField(max_length=255)
    price_category_id = models.UUIDField(null=True)
    started_at = models.DateTimeField()
    synchronized_at = models.DateTimeField()
    digest = models.CharField(max_length=64)
    is_active = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("organization_id", "menu_id", "price_category_id"),
                                    condition=models.Q(is_active=True), nulls_distinct=False,
                                    name="iiko_one_active_external_menu"),
        ]


class IikoExternalMenuItem(models.Model):
    snapshot = models.ForeignKey(IikoExternalMenuSnapshot, related_name="items", on_delete=models.CASCADE)
    product_uuid = models.UUIDField()
    name = models.CharField(max_length=255)
    article = models.CharField(max_length=64, blank=True)
    product_type = models.CharField(max_length=32)
    sku = models.CharField(max_length=64, blank=True)
    menu_item_id = models.UUIDField()
    menu_item_size_id = models.UUIDField()
    size_uuid = models.UUIDField(null=True)
    size_name = models.CharField(max_length=255, blank=True)
    category_id = models.UUIDField()
    category_name = models.CharField(max_length=255)
    base_price = models.DecimalField(max_digits=16, decimal_places=4, null=True)
    menu_price = models.DecimalField(max_digits=16, decimal_places=4)
    is_hidden = models.BooleanField(default=False)
    has_modifier_schema = models.BooleanField(default=False)
    modifier_groups = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ("name", "menu_item_size_id")
        constraints = [
            models.UniqueConstraint(fields=("snapshot", "menu_item_size_id"), name="iiko_external_item_size_key"),
            models.CheckConstraint(condition=models.Q(menu_price__gte=0)
                                   & (models.Q(base_price__gte=0) | models.Q(base_price__isnull=True)),
                                   name="iiko_external_nonnegative_prices"),
        ]
        indexes = [models.Index(fields=("snapshot", "product_uuid", "size_uuid"))]


class IikoTableReservation(models.Model):
    organization_id = models.UUIDField()
    terminal_group_id = models.UUIDField()
    table_uuid = models.UUIDField()
    attempt_uuid = models.UUIDField(unique=True)
    expires_at = models.DateTimeField()
    protected = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("organization_id", "terminal_group_id", "table_uuid"),
                name="iiko_unique_table_reservation",
            ),
        ]


class Order(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending"
        SUBMITTING = "submitting"
        PROCESSING = "processing"
        CONFIRMED = "confirmed"
        FAILED = "failed"
        UNKNOWN = "unknown"

    public_number = models.CharField(max_length=24, unique=True)
    order_uuid = models.UUIDField(default=uuid4, unique=True, editable=False)
    idempotency_key = models.UUIDField(unique=True, editable=False)
    access_grant_id = models.UUIDField(null=True, unique=True, editable=False)
    request_fingerprint = models.CharField(max_length=64)
    organization_id = models.UUIDField()
    terminal_group_id = models.UUIDField()
    table_uuid = models.UUIDField(null=True)
    order_type_id = models.UUIDField()
    customer_name = models.CharField(max_length=80, blank=True)
    comment = models.CharField(max_length=400, blank=True)
    total_amount = models.DecimalField(max_digits=14, decimal_places=2)
    currency = models.CharField(max_length=3, default="UZS")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    correlation_id = models.UUIDField(null=True)
    error_code = models.CharField(max_length=40, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    submitted_at = models.DateTimeField(null=True)
    confirmed_at = models.DateTimeField(null=True)
    last_checked_at = models.DateTimeField(null=True)
    reconcile_lease_until = models.DateTimeField(null=True)
    next_check_at = models.DateTimeField(null=True)
    reconcile_attempts = models.PositiveIntegerField(default=0)
    submission_session_digest = models.CharField(max_length=64, blank=True)
    cart_digest = models.CharField(max_length=64, blank=True)
    pos_status = models.CharField(max_length=12, blank=True, default="")
    pos_status_checked_at = models.DateTimeField(null=True)

    class Meta:
        indexes = [
            models.Index(fields=("status", "last_checked_at")),
            models.Index(fields=("status", "next_check_at")),
            models.Index(fields=("submission_session_digest", "cart_digest", "created_at")),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(status__in=(
                "pending", "submitting", "processing", "confirmed", "failed", "unknown",
            )), name="order_known_status"),
            models.CheckConstraint(condition=models.Q(total_amount__gt=0), name="order_positive_total"),
        ]
        permissions = [("reconcile_order", "Can reconcile order status")]


class OrderItem(models.Model):
    order = models.ForeignKey(Order, related_name="items", on_delete=models.PROTECT)
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    product_name = models.JSONField()
    variant_key = models.CharField(max_length=40)
    product_uuid = models.UUIDField()
    size_uuid = models.UUIDField(null=True)
    quantity = models.PositiveSmallIntegerField()
    unit_price = models.DecimalField(max_digits=14, decimal_places=2)
    total_price = models.DecimalField(max_digits=14, decimal_places=2)
    mapping_version = models.DateTimeField()
    approved_digest = models.CharField(max_length=64)
    external_snapshot = models.ForeignKey(IikoExternalMenuSnapshot, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("order", "product", "variant_key"), name="order_unique_item_variant"),
            models.CheckConstraint(condition=models.Q(quantity__gte=1, quantity__lte=99, unit_price__gt=0,
                                                        total_price__gt=0), name="order_item_positive_values"),
        ]


class OrderRateBucket(models.Model):
    key = models.CharField(max_length=128, primary_key=True)
    count = models.PositiveIntegerField(default=0)
    expires_at = models.DateTimeField(db_index=True)


class IikoCatalogSyncState(models.Model):
    scope = models.CharField(max_length=180, primary_key=True)
    last_attempt_at = models.DateTimeField()
    last_full_attempt_at = models.DateTimeField(null=True)
    last_success_at = models.DateTimeField(null=True)
    retry_at = models.DateTimeField(null=True)
    result = models.CharField(max_length=24)
    rate_limit_count = models.PositiveSmallIntegerField(default=0)
    storefront_import_enabled = models.BooleanField(default=False)
    storefront_published_at = models.DateTimeField(null=True)


class OrderSecurityPolicy(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    version = models.UUIDField(default=uuid4, editable=False)
    # Kept for compatibility with the deployed schema and code rollback.
    pin_generation = models.UUIDField(default=uuid4, editable=False)
    pin_hash = models.CharField(max_length=128, blank=True, editable=False)
    pin_created_at = models.DateTimeField(null=True)
    pin_expires_at = models.DateTimeField(null=True)
    location_enabled = models.BooleanField(default=False)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True)
    radius_m = models.PositiveSmallIntegerField(default=100)
    max_accuracy_m = models.PositiveSmallIntegerField(default=50)

    class Meta:
        permissions = [("rotate_order_pin", "Can rotate the cafe order PIN")]
        constraints = [
            models.CheckConstraint(condition=models.Q(id=1), name="order_security_single_policy"),
            models.CheckConstraint(condition=models.Q(latitude__range=(-90, 90)) | models.Q(latitude__isnull=True),
                                   name="order_security_latitude_range"),
            models.CheckConstraint(condition=models.Q(longitude__range=(-180, 180)) | models.Q(longitude__isnull=True),
                                   name="order_security_longitude_range"),
            models.CheckConstraint(condition=models.Q(radius_m__range=(1, 500), max_accuracy_m__range=(1, 200)),
                                   name="order_security_distance_limits"),
        ]


class OrderSecurityAudit(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    event = models.CharField(max_length=20, choices=(("pin_rotated", "PIN rotated"), ("policy_changed", "Policy changed")))
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
