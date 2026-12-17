from django.core.validators import MinValueValidator
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("actions", "0023_jirafilter")]

    operations = [
        migrations.CreateModel(
            name="JiraParticipantCoefficient",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("participant_name", models.CharField(max_length=180, unique=True, verbose_name="Participant Jira")),
                ("hours_per_day", models.DecimalField(decimal_places=2, max_digits=6, validators=[MinValueValidator(0.01)], verbose_name="Heures par jour")),
            ],
            options={
                "verbose_name": "coefficient de conversion Jira",
                "verbose_name_plural": "coefficients de conversion Jira",
                "ordering": ["participant_name"],
            },
        ),
    ]
