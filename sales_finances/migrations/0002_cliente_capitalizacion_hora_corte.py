import datetime

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("sales_finances", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="cliente",
            name="capitalizacion",
            field=models.CharField(
                choices=[
                    ("DIARIA", "Diaria"), ("QUINCENAL", "Quincenal"), ("MENSUAL", "Mensual"),
                    ("BIMESTRAL", "Bimestral"), ("TRIMESTRAL", "Trimestral"),
                    ("SEMESTRAL", "Semestral"), ("ANUAL", "Anual"),
                ],
                default="MENSUAL",
                help_text="Solo aplica cuando la tasa de interes es nominal",
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name="cliente",
            name="hora_corte",
            field=models.TimeField(default=datetime.time(23, 59), help_text="Hora del dia de corte"),
        ),
    ]
