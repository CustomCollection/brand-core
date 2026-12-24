"""Tag Django Admin configuration."""

from django.contrib import admin
from unfold.admin import ModelAdmin

from .models import Tag


@admin.register(Tag)
class TagAdmin(ModelAdmin):
    list_display = ("name", "slug", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name",)
    prepopulated_fields = {"slug": ("name",)}
    list_editable = ("is_active",)
