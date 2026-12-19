from django.urls import path
from sensors import views

urlpatterns = [
    path('api/sensor/', views.receive_data),
    path('dashboard/', views.dashboard, name='dashboard'),
]