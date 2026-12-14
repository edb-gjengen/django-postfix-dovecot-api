from django import forms
from django.contrib import admin
from django.db import transaction

from dpdapi import audit
from dpdapi.models import Alias, AuditEvent, Domain, StalwartMailbox, User


def domain_ids(obj):
    return [obj.pk] if isinstance(obj, Domain) else [obj.domain_id]


class AuditedAdmin(admin.ModelAdmin):
    """Records each save and delete in the audit log, after locking the domain as the API does. The admin's add,
    change and delete views already run in a transaction; the delete action doesn't, so delete_queryset takes one.
    list_editable would go through save_model and be recorded; an inline would not, so add none without recording it.
    """

    def save_model(self, request, obj, form, change):
        ctx = audit.admin_context(request)
        audit.lock_domains(domain_ids(obj))
        before = audit.snapshot(type(obj).objects.get(pk=obj.pk)) if change else None
        super().save_model(request, obj, form, change)
        if before is None:
            audit.created(ctx, obj, **self.created_extra(obj))
        else:
            audit.changed(ctx, before, obj)

    def created_extra(self, _obj):
        return {}

    def delete_model(self, request, obj):
        audit.lock_domains(domain_ids(obj))
        audit.deleted(audit.admin_context(request), obj)
        super().delete_model(request, obj)

    @transaction.atomic
    def delete_queryset(self, request, queryset):
        ctx = audit.admin_context(request)
        audit.lock_domains([i for obj in queryset for i in domain_ids(obj)])
        rows = list(queryset.all())
        for obj in rows:
            audit.deleted(ctx, obj)
        super().delete_queryset(request, queryset)


@admin.register(Alias)
class AliasAdmin(AuditedAdmin):
    list_display = ("source", "destination", "active", "domain")
    list_filter = ("domain",)
    search_fields = ("source", "destination")


@admin.register(Domain)
class DomainAdmin(AuditedAdmin):
    pass


@admin.register(User)
class UserAdmin(AuditedAdmin):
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
class StalwartMailboxAdmin(AuditedAdmin):
    form = StalwartMailboxForm
    list_display = ("email", "domain", "created")
    list_filter = ("domain",)
    search_fields = ("email",)

    def created_extra(self, obj):
        return {"move_from_dovecot": obj.move_from_dovecot}


@admin.register(AuditEvent)
class AuditEventAdmin(admin.ModelAdmin):
    list_display = ("created", "event", "source", "destination", "user", "actor", "via")
    list_filter = ("event", "via")
    search_fields = ("source", "destination", "user", "actor")

    def has_add_permission(self, _request):
        return False

    def has_change_permission(self, _request, _obj=None):
        return False

    def has_delete_permission(self, _request, _obj=None):
        return False
