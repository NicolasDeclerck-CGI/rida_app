import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("actions", "0016_todo_task")]

    operations = [
        migrations.AddField(
            model_name="todotask",
            name="is_recurring",
            field=models.BooleanField(default=False, verbose_name="Rendre périodique"),
        ),
        migrations.AddField(
            model_name="todotask",
            name="recurrence_frequency",
            field=models.CharField(blank=True, choices=[("weekly", "Hebdomadaire"), ("monthly", "Mensuelle"), ("custom", "Tous les x jours")], max_length=10, verbose_name="Fréquence"),
        ),
        migrations.AddField(
            model_name="todotask",
            name="custom_interval_days",
            field=models.PositiveSmallIntegerField(blank=True, null=True, verbose_name="Intervalle en jours"),
        ),
        migrations.AddField(
            model_name="todotask",
            name="recurrence_parent",
            field=models.OneToOneField(blank=True, editable=False, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="next_occurrence", to="actions.todotask"),
        ),
    ]
