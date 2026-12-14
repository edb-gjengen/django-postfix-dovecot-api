from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from dpdapi.validators import validate_ascii


class BaseModel(models.Model):
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Alias(BaseModel):
    source = models.EmailField(max_length=254, validators=[validate_ascii])
    destination = models.EmailField(max_length=254, validators=[validate_ascii])
    domain = models.ForeignKey("dpdapi.Domain", models.CASCADE)
    active = models.BooleanField(default=True)

    class Meta:
        verbose_name_plural = "aliases"
        unique_together = ("source", "destination", "domain")

    def __str__(self):
        return f"{self.source}={self.destination}"

    def save(self, *args, **kwargs):
        self.source = self.source.strip().lower()
        self.destination = self.destination.strip().lower()

        super().save(*args, **kwargs)


class Domain(BaseModel):
    name = models.CharField(max_length=254, unique=True, validators=[validate_ascii])

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.name = self.name.strip().lower()

        super().save(*args, **kwargs)


class User(BaseModel):
    email = models.EmailField(max_length=254, unique=True, validators=[validate_ascii])
    password = models.CharField(max_length=512)
    domain = models.ForeignKey("dpdapi.Domain", models.CASCADE)

    def __str__(self):
        return self.email

    def save(self, *args, **kwargs):
        self.email = self.email.strip().lower()

        super().save(*args, **kwargs)


class StalwartMailbox(BaseModel):
    """An address whose mail goes to its mailbox on Stalwart.

    postfix reads it as the address's own alias and as its transport to Stalwart, so
    alias rows for the address only forward beside it.
    """

    email = models.EmailField(max_length=254, unique=True, validators=[validate_ascii])
    domain = models.ForeignKey("dpdapi.Domain", models.PROTECT)

    # Not stored: set by whoever moves a dovecot mailbox to Stalwart on purpose. Once the
    # mark exists postfix sends the address to Stalwart, not dovecot.
    move_from_dovecot = False

    class Meta:
        verbose_name = "Stalwart mailbox"
        verbose_name_plural = "Stalwart mailboxes"

    def __str__(self):
        return self.email

    def save(self, *args, **kwargs):
        self.email = self.email.strip().lower()

        super().save(*args, **kwargs)

    def clean(self):
        self.email = self.email.strip().lower()
        local, _, domain_name = self.email.rpartition("@")
        errors = []
        if "+" in local:
            errors.append("A tagged address follows its untagged one; mark that instead.")
        if domain_name not in settings.STALWART_DOMAINS:
            allowed = ", ".join(settings.STALWART_DOMAINS) or "none"
            errors.append(f"{domain_name} can't have Stalwart mailboxes. Allowed domains: {allowed}.")
        elif domain := Domain.objects.filter(name=domain_name).first():
            self.domain = domain
        else:
            errors.append(f"{domain_name} is not a domain here.")
        if not self.move_from_dovecot and User.objects.filter(email=self.email).exists():
            errors.append(
                f"{self.email} has a dovecot mailbox. Setting a Stalwart mailbox routes new mail there; "
                'tick "Move from dovecot" if that\'s intended.'
            )
        if errors:
            raise ValidationError({"email": errors})


class AuditEvent(models.Model):
    """One change to the tables postfix and dovecot read, made through the API or the admin, in the same
    transaction as the change. Rows are only ever added.
    """

    VIA = (("api", "API"), ("admin", "admin"))

    created = models.DateTimeField(auto_now_add=True, db_index=True)
    # A name rather than a key, so the row outlives the account
    user = models.CharField(max_length=150, help_text="The account that logged in: an API user or an admin.")
    actor = models.CharField(
        max_length=150, blank=True, help_text="The person the client says it acted for. A claim, not a login."
    )
    via = models.CharField(max_length=5, choices=VIA)
    event = models.CharField(max_length=40, db_index=True)
    version = models.PositiveSmallIntegerField(default=1)
    source = models.CharField(max_length=254, db_index=True)
    destination = models.CharField(max_length=254, blank=True, db_index=True)
    data = models.JSONField(default=dict)

    class Meta:
        ordering = ("-created", "-id")
        permissions = (("claim_actor", "Can name the person a request acts for"),)

    def __str__(self):
        return f"{self.event} {self.source}"
