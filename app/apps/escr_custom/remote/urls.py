from django.urls import path

from . import views

RUN = 'runner/<uuid:uid>/run/<int:run>/'

urlpatterns = [
    path('runner/<uuid:uid>/run/', views.RunView.as_view(), name='remote-runner-next'),
    path(RUN + 'bundle/', views.BundleView.as_view(), name='remote-runner-bundle'),
    path(RUN + 'heartbeat/', views.HeartbeatView.as_view(), name='remote-runner-heartbeat'),
    path(RUN + 'files/<str:name>/', views.FileView.as_view(), name='remote-runner-file'),
    path(RUN + 'files/<str:name>/complete/', views.FileCompleteView.as_view(),
         name='remote-runner-file-complete'),
    path(RUN + 'epoch/', views.EpochView.as_view(), name='remote-runner-epoch'),
    path(RUN + 'done/', views.DoneView.as_view(), name='remote-runner-done'),
    path(RUN + 'fail/', views.FailView.as_view(), name='remote-runner-fail'),
]
