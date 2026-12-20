from django.contrib import admin

from core.admin import ReadOnlyAdmin

from .models import CoffeeEntry


@admin.register(CoffeeEntry)
class CoffeeEntryAdmin(ReadOnlyAdmin):
    list_display = ("member", "amount_cents", "reason", "created_by", "created_at")
    list_filter = ("station",)
