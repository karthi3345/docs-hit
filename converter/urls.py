from django.urls import path
from . import views

urlpatterns = [
    path('', views.home, name='home'),
    path('contact/', views.contact, name='contact'),
    path('contact/sent/', views.contact_done, name='contact_done'),
    path('tool/<slug:slug>/', views.tool_view, name='tool'),
]
