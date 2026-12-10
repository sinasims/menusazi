from django.urls import path

from . import views

urlpatterns = [
    path('', views.login_view, name='auth_login'),
    path('verify/', views.verify_view, name='auth_verify'),
    path('logout/', views.logout_view, name='auth_logout'),
    # Alias for settings.LOGIN_URL ('/auth/login/') — same view, no duplicate logic.
    path('login/', views.login_view, name='auth_login_alias'),
]
