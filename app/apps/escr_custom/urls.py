"""
Upstream's URLs, with ours in front of them: our API under /api/custom/, and
our versions of some of upstream's pages (same paths, so upstream's names and
links still lead to them).
"""
from django.contrib.admin.views.decorators import staff_member_required
from django.urls import include, path

from escriptorium.urls import urlpatterns as upstream_urlpatterns

from .account.views import ApiKey, Files, Invitations, Profile, Team, Teams
from .instance.views import Home, Leaderboard, instance_status
from .tasks.views import CancelWaiting, MyTasks, StopTraining, TaskDetail

urlpatterns = [
    path('', Home.as_view()),
    path('api/custom/', include('escr_custom.training.urls')),
    path('api/custom/', include('escr_custom.covers.urls')),
    path('api/custom/remote-training/', include('escr_custom.remote.urls')),
    path('quotas/', MyTasks.as_view()),
    path('quotas/<int:pk>/', TaskDetail.as_view()),
    path('quotas/instance/', staff_member_required(Leaderboard.as_view())),
    path('instance/status/', instance_status),
    path('quotas/runpod/<int:pk>/cancel/', CancelWaiting.as_view(), name='remote-training-cancel'),
    path('quotas/<int:pk>/stop/', StopTraining.as_view(), name='training-stop'),
    path('', include('escr_custom.runs.urls')),
    path('', include('escr_custom.ocrmodels.urls')),
    path('profile/', Profile.as_view()),
    path('profile/apikey/', ApiKey.as_view()),
    path('profile/files/', Files.as_view()),
    path('profile/teams/', Teams.as_view()),
    path('profile/invitations/', Invitations.as_view()),
    path('teams/<int:pk>/', Team.as_view()),
    *upstream_urlpatterns,
]
