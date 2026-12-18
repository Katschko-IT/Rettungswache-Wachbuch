from django.urls import path

from safety import views

urlpatterns = [
    path("", views.safety_dashboard, name="safety_dashboard"),
    path("unterweisungen/", views.safety_trainings, name="safety_trainings"),
    path("unterweisungen/neu/", views.safety_form_create, name="safety_form_create"),
    path("vorlagen/uebernehmen/", views.safety_presets_install, name="safety_presets_install"),
    path("unterweisungen/<int:pk>/", views.safety_training_detail, name="safety_training_detail"),
    path(
        "unterweisungen/<int:pk>/bestaetigen/",
        views.safety_training_confirm,
        name="safety_training_confirm",
    ),
    path("unterweisungen/<int:pk>/bearbeiten/", views.safety_form_edit, name="safety_form_edit"),
    path("unterweisungen/<int:pk>/termin/", views.safety_session_create, name="safety_session_create"),
    path("unterweisungen/<int:pk>/stand/", views.safety_training_status, name="safety_training_status"),
    path(
        "unterweisungen/<int:pk>/termine/<int:session_pk>/liste/",
        views.safety_session_signlist,
        name="safety_session_signlist",
    ),
]
