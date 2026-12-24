"""Hilfe beim Vergeben von Rolle und Funktionen, berechnet aus dem Register der Rechte."""

from django import template

from core.administration import ROLE_ORDER, gained_by_function, gained_by_role, rights_of
from core.models import Membership

register = template.Library()


@register.inclusion_tag("core/_role_help.html")
def role_help(functions=True, admin=True):
    """``functions``/``admin``: nur zeigen, was das Formular auch vergeben kann."""
    Role = Membership.Role
    return {
        "roles": [
            {
                "label": role.label,
                "is_member": role == Role.MEMBER,
                "is_admin": role == Role.ADMIN,
                "is_auditor": role == Role.AUDITOR,
                "rights": rights_of(role) if role in {Role.MEMBER, Role.AUDITOR} else gained_by_role(role),
            }
            for role in ROLE_ORDER
            if admin or role not in {Role.ADMIN, Role.AUDITOR}
        ],
        "functions": [
            {"label": label, "rights": gained_by_function(field)} for _code, field, label in Membership.FUNCTIONS
        ]
        if functions
        else [],
    }
