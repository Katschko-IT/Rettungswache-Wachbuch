from django.urls import path

from . import views

urlpatterns = [
    path("kaffeekasse/", views.coffee, name="coffee"),
    path("kaffeekasse/bezahlt/", views.coffee_pay, name="coffee_pay"),
    path("kaffeekasse/mappe/", views.coffee_book, name="coffee_book"),
    path("kaffeekasse/mappe/<int:user_id>/bar/", views.coffee_cash_received, name="coffee_cash_received"),
    path("kaffeekasse/mappe/<int:user_id>/email/", views.coffee_email_reminder, name="coffee_email_reminder"),
    path("kaffeekasse/einstellungen/test-email/", views.coffee_test_email, name="coffee_test_email"),
    path("kaffeekasse/email/", views.coffee_email_preference, name="coffee_email_preference"),
    path("kaffeekasse/mappe/<int:user_id>/<str:period>/befreien/", views.coffee_waive, name="coffee_waive"),
    path("kaffeekasse/buchungen/", views.coffee_ledger, name="coffee_ledger"),
    path("kaffeekasse/neu/", views.coffee_create, name="coffee_create"),
    path("kaffeekasse/<int:pk>/korrigieren/", views.coffee_correct, name="coffee_correct"),
    path("kaffeekasse/teilnehmende/", views.coffee_participants, name="coffee_participants"),
    path("kaffeekasse/einstellungen/", views.coffee_settings, name="coffee_settings"),
    path("kaffeekasse/kasse/", views.coffee_cash, name="coffee_cash"),
    path("kaffeekasse/kasse/einkauf/", views.coffee_purchase, name="coffee_purchase"),
    path("kaffeekasse/kasse/bewegung/", views.coffee_movement, name="coffee_movement"),
    path("kaffeekasse/kasse/<int:pk>/korrigieren/", views.coffee_movement_correct, name="coffee_movement_correct"),
    path("kaffeekasse/kassensturz/", views.coffee_count, name="coffee_count"),
    path("kaffeekasse/export.csv", views.coffee_export, name="coffee_export"),
]
