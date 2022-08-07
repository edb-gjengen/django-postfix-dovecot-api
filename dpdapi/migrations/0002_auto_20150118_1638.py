from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("dpdapi", "0001_initial"),
    ]

    operations = [
        migrations.AlterUniqueTogether(
            name="alias",
            unique_together={("source", "destination", "domain")},
        ),
    ]
