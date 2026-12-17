import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("actions", "0013_clients")]

    operations = [
        migrations.CreateModel(
            name="UsefulLink",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=180, verbose_name="Nom")),
                ("url", models.URLField(max_length=500, verbose_name="Lien")),
                ("description", models.TextField(blank=True, verbose_name="Description")),
                ("project", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="useful_links", to="actions.project", verbose_name="Projet")),
            ],
            options={
                "verbose_name": "lien utile",
                "verbose_name_plural": "liens utiles",
                "ordering": ["name"],
            },
        ),
    ]
