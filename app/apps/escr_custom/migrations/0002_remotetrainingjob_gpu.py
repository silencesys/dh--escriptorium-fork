from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('escr_custom', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='remotetrainingjob',
            name='gpu',
            field=models.CharField(blank=True, max_length=100),
        ),
    ]
