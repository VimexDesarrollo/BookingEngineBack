from django.contrib import admin

from .models import Residence


@admin.register(Residence)
class ResidenceAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "destination", "category", "owner_display_name", "owner", "nightly_rate_usd")
    search_fields = ("id", "name", "destination", "category", "owner_display_name", "owner__username", "owner__email")
    list_filter = ("destination", "category")
