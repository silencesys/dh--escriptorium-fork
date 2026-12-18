from django.urls import path

from . import views

urlpatterns = [
    path('training/runs/', views.RunList.as_view(), name='training-runs'),
    path('training/runs/<int:pk>/', views.RunDetail.as_view(), name='training-run'),
    path('training/runs/<int:pk>/delete/', views.RunDelete.as_view(), name='training-run-delete'),
]
