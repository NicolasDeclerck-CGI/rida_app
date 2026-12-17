from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("actions", "0018_todo_comments")]

    operations = [
        migrations.RemoveField(
            model_name="flashreport",
            name="steering",
        ),
    ]
