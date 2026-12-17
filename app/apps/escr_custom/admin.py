from django.contrib import admin

from .remote.models import RemoteTrainingJob
from .runs.models import TrainingRun


@admin.register(RemoteTrainingJob)
class RemoteTrainingJobAdmin(admin.ModelAdmin):
    """Read only: trainings on RunPod, their pods and how they ended. Pods are
    managed by the worker and the reaper, which alone hold the RunPod key."""
    list_display = ('pk', 'user', 'model', 'status', 'gpu', 'pod_id', 'pod_cost_per_hour',
                    'created_at', 'started_at', 'finished_at', 'pod_released_at')
    list_filter = ('status',)
    search_fields = ('user__username', 'pod_id', 'task_id')
    exclude = ('token_hash',)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(TrainingRun)
class TrainingRunAdmin(admin.ModelAdmin):
    """Read only: each training's epochs, as the training pages show them."""
    list_display = ('pk', 'user', 'model_name', 'kind', 'status', 'best_metric', 'started_at', 'finished_at')
    list_filter = ('status', 'kind')
    search_fields = ('user__username', 'model_name', 'task_id')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
