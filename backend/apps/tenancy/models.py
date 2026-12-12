from django.db import models


class Organization(models.Model):
    """
    Existing SQL-managed customer organization.
    Structural changes remain controlled by PostgreSQL infrastructure migrations.
    """

    id = models.UUIDField(primary_key=True, editable=False)
    slug = models.TextField(unique=True)
    display_name = models.TextField()
    legal_name = models.TextField(null=True, blank=True)
    business_type = models.TextField()
    status = models.TextField()
    base_currency = models.TextField()
    timezone = models.TextField()
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = '"tenancy"."organizations"'

    def __str__(self):
        return self.display_name
