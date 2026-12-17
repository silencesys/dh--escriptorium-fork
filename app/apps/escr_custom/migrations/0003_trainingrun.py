import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('core', '0087_instancesettings_default_user_permissions'),
        ('escr_custom', '0002_remotetrainingjob_gpu'),
    ]

    operations = [
        migrations.CreateModel(
            name='TrainingRun',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('model_name', models.CharField(blank=True, max_length=256)),
                ('task_id', models.CharField(blank=True, db_index=True, max_length=64)),
                ('part', models.PositiveSmallIntegerField(default=1)),
                ('kind', models.CharField(blank=True, max_length=16)),
                ('architecture', models.CharField(blank=True, max_length=64)),
                ('status', models.CharField(choices=[('running', 'running'), ('done', 'done'), ('failed', 'failed'), ('canceled', 'canceled')], db_index=True, default='running', max_length=16)),
                ('message', models.TextField(blank=True)),
                ('started_at', models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
                ('finished_at', models.DateTimeField(blank=True, null=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('max_epochs', models.PositiveIntegerField(blank=True, null=True)),
                ('train_samples', models.PositiveIntegerField(blank=True, null=True)),
                ('val_samples', models.PositiveIntegerField(blank=True, null=True)),
                ('settings', models.JSONField(blank=True, default=dict)),
                ('epochs', models.JSONField(blank=True, default=list)),
                ('best_epoch', models.PositiveIntegerField(blank=True, null=True)),
                ('best_metric', models.FloatField(blank=True, null=True)),
                ('model', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='training_runs', to='core.ocrmodel')),
                ('remote_job', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='runs', to='escr_custom.remotetrainingjob')),
                ('user', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='training_runs', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ('-started_at',),
            },
        ),
    ]
