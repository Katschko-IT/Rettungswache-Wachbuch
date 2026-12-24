from django.urls import path

from . import administration_views as views
from . import chat_views, checklists_admin_views, masterdata_views

urlpatterns = [
    path("", views.administration, name="administration"),
    path("rollen/", views.administration_roles, name="administration_roles"),
    path("checklisten/", checklists_admin_views.administration_checklists, name="administration_checklists"),
    path(
        "checklisten/neu/",
        checklists_admin_views.administration_checklist_create,
        name="administration_checklist_create",
    ),
    path(
        "checklisten/<int:pk>/",
        checklists_admin_views.administration_checklist_edit,
        name="administration_checklist_edit",
    ),
    path("chat-meldungen/", chat_views.administration_chat_reports, name="administration_chat_reports"),
    path(
        "chat-meldungen/<int:pk>/erledigt/",
        chat_views.administration_chat_report_close,
        name="administration_chat_report_close",
    ),
    path("lagerorte/", masterdata_views.administration_locations, name="administration_locations"),
    path("lagerorte/neu/", masterdata_views.administration_location_create, name="administration_location_create"),
    path("lagerorte/<int:pk>/", masterdata_views.administration_location_edit, name="administration_location_edit"),
    path("desinfektionsmittel/", masterdata_views.administration_disinfectants, name="administration_disinfectants"),
    path(
        "desinfektionsmittel/neu/",
        masterdata_views.administration_disinfectant_create,
        name="administration_disinfectant_create",
    ),
    path(
        "desinfektionsmittel/<int:pk>/",
        masterdata_views.administration_disinfectant_edit,
        name="administration_disinfectant_edit",
    ),
]
