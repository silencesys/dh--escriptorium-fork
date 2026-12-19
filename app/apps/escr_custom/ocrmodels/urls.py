from django.urls import path

from . import views

urlpatterns = [
    # ahead of upstream's: its name, user-models, still leads here
    path('models/', views.Models.as_view()),
    path('model/<int:pk>/', views.ModelDetail.as_view(), name='model-detail'),
    path('model/<int:pk>/cancel_training/', views.ModelStopTraining.as_view(), name='model-cancel-training'),
    path('model/<int:pk>/public/', views.ModelPublic.as_view(), name='model-public'),
    path('model/<int:pk>/rights/', views.ModelRightsPage.as_view()),
    path('model/<int:pk>/share/', views.ModelShare.as_view(), name='model-share'),
    path('model/<int:modelPk>/share/<int:pk>/remove/', views.ModelUnshare.as_view(), name='model-unshare'),
]
