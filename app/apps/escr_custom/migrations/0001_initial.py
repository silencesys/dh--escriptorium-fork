import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('core', '0087_instancesettings_default_user_permissions'),
    ]

    operations = [
        migrations.CreateModel(
            name='RemoteTrainingJob',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('uid', models.UUIDField(default=uuid.uuid4, editable=False, unique=True)),
                ('task_id', models.CharField(blank=True, db_index=True, max_length=64)),
                ('status', models.CharField(choices=[('queued', 'queued'), ('starting', 'starting'), ('running', 'running'), ('done', 'done'), ('failed', 'failed'), ('canceled', 'canceled')], db_index=True, default='queued', max_length=16)),
                ('message', models.TextField(blank=True)),
                ('token_hash', models.CharField(blank=True, max_length=64)),
                ('pod_id', models.CharField(blank=True, db_index=True, max_length=64)),
                ('pod_cost_per_hour', models.FloatField(blank=True, null=True)),
                ('pod_released_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('pod_requested_at', models.DateTimeField(blank=True, null=True)),
                ('started_at', models.DateTimeField(blank=True, null=True)),
                ('finished_at', models.DateTimeField(blank=True, null=True)),
                ('deadline', models.DateTimeField(blank=True, null=True)),
                ('pod_seen_at', models.DateTimeField(blank=True, null=True)),
                ('worker_seen_at', models.DateTimeField(blank=True, null=True)),
                ('run', models.PositiveIntegerField(default=0)),
                ('run_state', models.CharField(blank=True, max_length=16)),
                ('run_dir', models.CharField(blank=True, max_length=512)),
                ('bundle', models.JSONField(blank=True, default=dict)),
                ('events', models.JSONField(blank=True, default=list)),
                ('result', models.JSONField(blank=True, default=dict)),
                ('files', models.JSONField(blank=True, default=list)),
                ('model', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='remote_trainings', to='core.ocrmodel')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='remote_trainings', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ('-created_at',),
            },
        ),
    ]
