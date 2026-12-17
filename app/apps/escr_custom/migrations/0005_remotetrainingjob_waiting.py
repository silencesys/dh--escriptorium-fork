from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('escr_custom', '0004_backfill_trainingruns'),
    ]

    operations = [
        migrations.AddField(
            model_name='remotetrainingjob',
            name='held',
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AlterField(
            model_name='remotetrainingjob',
            name='status',
            field=models.CharField(choices=[('waiting', 'waiting'), ('queued', 'queued'), ('starting', 'starting'), ('running', 'running'), ('done', 'done'), ('failed', 'failed'), ('canceled', 'canceled')], db_index=True, default='queued', max_length=16),
        ),
    ]
