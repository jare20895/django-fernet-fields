from django.db import models

from django_fernet_fields import EncryptedTextField


class Patient(models.Model):
    name = models.CharField(max_length=100)
    notes = EncryptedTextField(null=True, blank=True)

    class Meta:
        app_label = "demo_app"
