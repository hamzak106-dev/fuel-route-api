from django.contrib import admin
from django.contrib.auth.admin import GroupAdmin as BaseGroupAdmin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import Group, User
from unfold.admin import ModelAdmin
from unfold.forms import AdminPasswordChangeForm, UserChangeForm, UserCreationForm

from .models import FuelStation


@admin.register(FuelStation)
class FuelStationAdmin(ModelAdmin):
    list_display = ("name", "city", "state", "retail_price", "opis_id", "updated_at")
    list_filter = ("state",)
    search_fields = ("name", "city", "address", "=opis_id")
    ordering = ("retail_price",)
    readonly_fields = ("updated_at",)
    list_per_page = 50
    fieldsets = (
        (None, {"fields": ("opis_id", "name", "retail_price", "rack_id")}),
        ("Location", {"fields": ("address", "city", "state", ("latitude", "longitude"))}),
        ("Meta", {"fields": ("updated_at",)}),
    )


# Re-register auth models so they pick up the Unfold styling too.
admin.site.unregister(User)
admin.site.unregister(Group)


@admin.register(User)
class UserAdmin(BaseUserAdmin, ModelAdmin):
    form = UserChangeForm
    add_form = UserCreationForm
    change_password_form = AdminPasswordChangeForm


@admin.register(Group)
class GroupAdmin(BaseGroupAdmin, ModelAdmin):
    pass
