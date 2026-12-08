from datetime import time

from django.db import migrations


def seed_week(apps, schema_editor):
    OpeningHour = apps.get_model("menu", "OpeningHour")
    OpeningHour.objects.using(schema_editor.connection.alias).bulk_create([
        OpeningHour(weekday=weekday, opens_at=time(9), closes_at=time(23))
        for weekday in range(7)
    ])


class Migration(migrations.Migration):
    dependencies = [("menu", "0002_galleryphoto_openinghour")]
    operations = [migrations.RunPython(seed_week, migrations.RunPython.noop)]
