import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("actions", "0017_todo_recurrence")]

    operations = [
        migrations.CreateModel(
            name="TodoComment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("text", models.TextField(verbose_name="Commentaire")),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="Ajouté le")),
                ("task", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="comments", to="actions.todotask", verbose_name="Tâche")),
            ],
            options={
                "verbose_name": "commentaire ToDo",
                "verbose_name_plural": "commentaires ToDo",
                "ordering": ["-created_at", "-id"],
            },
        ),
    ]
