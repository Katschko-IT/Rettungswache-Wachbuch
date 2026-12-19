from django.urls import path

from wiki import views

urlpatterns = [
    path("", views.wiki_index, name="wiki_index"),
    path("neu/", views.wiki_create, name="wiki_create"),
    path("<int:pk>/", views.wiki_detail, name="wiki_detail"),
    path("<int:pk>/bearbeiten/", views.wiki_edit, name="wiki_edit"),
    path("<int:pk>/archivieren/", views.wiki_archive, name="wiki_archive"),
    path("<int:pk>/wiederherstellen/", views.wiki_restore, name="wiki_restore"),
]
