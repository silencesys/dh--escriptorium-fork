from django.urls import path

from . import views

urlpatterns = [
    # ahead of upstream's: its name, user-models, still leads here
    path('models/', views.Models.as_view()),
    path('model/<int:pk>/', views.ModelDetail.as_view(), name='model-detail'),
    path('model/<int:pk>/public/', views.ModelPublic.as_view(), name='model-public'),
]
