from django import forms
from django.contrib import admin

from dpdapi.models import Alias, Domain, StalwartMailbox, User


@admin.register(Alias)
class AliasAdmin(admin.ModelAdmin):
    list_display = ("source", "destination", "active", "domain")
    list_filter = ("domain",)
    search_fields = ("source", "destination")


@admin.register(Domain)
class DomainAdmin(admin.ModelAdmin):
    pass


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    pass


class StalwartMailboxForm(forms.ModelForm):
    move_from_dovecot = forms.BooleanField(
        required=False,
        help_text="The address has a dovecot mailbox, and its mail is to go to Stalwart from now on.",
    )

    class Meta:
        model = StalwartMailbox
        fields = ("email",)

    def clean(self):
        cleaned = super().clean()
        self.instance.move_from_dovecot = cleaned.get("move_from_dovecot", False)
        return cleaned


@admin.register(StalwartMailbox)
class StalwartMailboxAdmin(admin.ModelAdmin):
    form = StalwartMailboxForm
    list_display = ("email", "domain", "created")
    list_filter = ("domain",)
    search_fields = ("email",)
