from django.apps import AppConfig

from core.app_labels import OWN_APP_LABELS, own_models  # noqa: F401  (bisheriger Importweg)


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"

    def ready(self):
        # Keep the already large core/models.py stable while registering
        # additional domains as normal models of the same Django app.
        from django.db.models import fields

        from . import (
            auth_session,  # noqa: F401
            checks,  # noqa: F401
            fleet_models,  # noqa: F401
            image_privacy,  # noqa: F401
            mpg_models,  # noqa: F401
            notification_models,  # noqa: F401
            orga_models,  # noqa: F401
            password_reset,  # noqa: F401
            privacy_models,  # noqa: F401
            push,  # noqa: F401
            wachalltag_models,  # noqa: F401
            warehouse_models,  # noqa: F401
        )
        from .i18n import BLANK_CHOICE_LABEL

        fields.BLANK_CHOICE_LABEL = BLANK_CHOICE_LABEL
