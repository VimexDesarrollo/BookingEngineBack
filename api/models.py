import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class Residence(models.Model):

    class Status(models.TextChoices):
        DRAFT    = "draft",    "Draft"
        ACTIVE   = "active",   "Active"
        PAUSED   = "paused",   "Paused"
        ARCHIVED = "archived", "Archived"

    # Identity
    id   = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    slug = models.SlugField(unique=True, max_length=160)
    nom  = models.CharField(
        max_length=20,
        null=True,
        blank=True,
        unique=True,
        db_index=True,
        help_text="Código interno único de la propiedad (ej. ATH114, PALM77).",
    )

    # Ownership
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="residences",
    )
    owner_display_name = models.CharField(max_length=120, default="Vimex Property Team")

    # Editorial state — controls visibility on the public site
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.DRAFT,
        db_index=True,
    )

    # Core info
    name              = models.CharField(max_length=200)
    short_description = models.TextField(blank=True)
    description       = models.TextField(blank=True)

    # Location
    destination      = models.CharField(max_length=120, db_index=True)
    zone             = models.CharField(max_length=120, blank=True)   # colonia / neighborhood
    address          = models.CharField(max_length=200, blank=True)   # private full address
    latitude         = models.FloatField()
    longitude        = models.FloatField()
    map_location_url = models.URLField(blank=True)

    # Property specs
    category  = models.CharField(max_length=120)
    bedrooms  = models.PositiveSmallIntegerField(default=1)
    beds      = models.PositiveSmallIntegerField()
    bathrooms = models.DecimalField(max_digits=3, decimal_places=1, default=1)
    guests    = models.PositiveSmallIntegerField()
    amenities = models.JSONField(default=list, blank=True)

    # Pricing & stay rules
    nightly_rate_usd             = models.PositiveIntegerField(db_index=True)
    promotional_nightly_rate_usd = models.PositiveIntegerField(null=True, blank=True)
    pricelabs_listing_id         = models.CharField(max_length=120, blank=True)
    min_nights                   = models.PositiveSmallIntegerField(default=1)
    check_in_time    = models.TimeField(null=True, blank=True)
    check_out_time   = models.TimeField(null=True, blank=True)

    # Media
    image_url     = models.URLField()
    image_gallery = models.JSONField(default=list, blank=True)

    # Rating — denormalized, updated when Reviews model exists
    average_rating = models.DecimalField(
        max_digits=3,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(5)],
    )
    review_count = models.PositiveIntegerField(default=0)

    # Audit
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "residences"
        indexes = [
            models.Index(fields=["destination", "status"]),
            models.Index(fields=["nightly_rate_usd"]),
        ]

    def __str__(self) -> str:
        return self.name


class Booking(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        CONFIRMED = "confirmed", "Confirmed"
        CANCELLED = "cancelled", "Cancelled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    residence = models.ForeignKey(
        Residence,
        on_delete=models.CASCADE,
        related_name="bookings",
    )
    check_in = models.DateField(db_index=True)
    check_out = models.DateField(db_index=True)
    guests = models.PositiveSmallIntegerField(default=1)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)

    # Datos del huésped — guardados al momento de reservar
    guest_name  = models.CharField(max_length=200, blank=True)
    guest_email = models.EmailField(blank=True)
    guest_phone = models.CharField(max_length=50, blank=True)

    # Precio acordado — snapshot del momento de la reserva
    total_price_usd = models.PositiveIntegerField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "bookings"
        indexes = [
            models.Index(fields=["residence", "check_in", "check_out"]),
            models.Index(fields=["status"]),
        ]

    def __str__(self) -> str:
        return f"{self.residence.slug} {self.check_in.isoformat()}->{self.check_out.isoformat()}"
