from django.urls import path

from . import views

app_name = 'core'

urlpatterns = [
    path('', views.home, name='home'),
    path('health/', views.health, name='health'),
    path('favicon.ico', views.favicon, name='favicon'),
    path('site.webmanifest', views.webmanifest, name='webmanifest'),
    path('robots.txt', views.robots, name='robots'),
    path('sitemap.xml', views.sitemap, name='sitemap'),
    path('privacy/', views.privacy, name='privacy'),
    path('terms/', views.terms, name='terms'),
    path('csp-report/', views.csp_report, name='csp_report'),
    path('offline/', views.offline_page, name='offline'),
    path('ai.txt', views.ai_txt, name='ai_txt'),
    path('llms.txt', views.llms_txt, name='llms_txt'),
]
