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
