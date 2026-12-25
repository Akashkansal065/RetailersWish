"""What each person on the service's own team may do in the panel, tab by tab.

It works like the shops' own app/permissions.py: "view" opens a tab, "edit" also allows
changes. A support team can therefore look at something without being able to change it.
"""

from app.permissions import _tab

CATALOGUE = {
    "shops": {
        "label": "Shops",
        "tabs": {
            "list": _tab("Shops, their plan and how much they use", "view", "edit"),
            "notes": _tab("The team's own notes about a shop", "view", "edit"),
            "block": _tab("Approve, block and unblock shops", "edit"),
            "close": _tab("Close and reopen shops", "edit"),
        },
    },
    "users": {
        "label": "People in the shops",
        "tabs": {
            "list": _tab("People and their roles", "view"),
            "password": _tab("Set a new password", "edit"),
            "block": _tab("Block, unblock and sign out", "edit"),
            "remove": _tab("Remove people", "edit"),
        },
    },
    "money": {
        "label": "Subscriptions",
        "tabs": {
            "subscriptions": _tab("Change a shop's plan and last day, and give add-ons", "edit"),
            "payments": _tab("Payments and invoices", "view", "edit"),
            "plans": _tab("Plans, add-ons and prices", "view", "edit"),
        },
    },
    "support": {
        "label": "Support",
        "tabs": {
            "questions": _tab("Questions from shops", "view", "edit"),
            "problems": _tab("Errors that happened by themselves", "view", "edit"),
            "announcements": _tab("Announcements to every shop", "view", "edit"),
        },
    },
    "logs": {
        "label": "Logs",
        "tabs": {
            "signins": _tab("Sign-ins of the shops' people", "view"),
            "changes": _tab("Changes inside a shop, including its customers", "view"),
            "team": _tab("What our team did", "view"),
        },
    },
    "privacy": {
        "label": "Privacy",
        "tabs": {"breaches": _tab("Data breaches, and telling the shops", "view", "edit")},
    },
    "service": {
        "label": "Service",
        "tabs": {
            "keys": _tab("Keys of outside services", "view", "edit"),
            "products": _tab("The product list that all shops share", "view", "edit"),
            "settings": _tab("Sign-up, trial and invoice settings", "view", "edit"),
        },
    },
    "team": {
        "label": "Our team",
        "tabs": {
            "people": _tab("People", "view", "edit"),
            "roles": _tab("Roles and permissions", "view", "edit"),
        },
    },
}

ALL = frozenset(
    f"{feature}.{tab}.{action}"
    for feature, entry in CATALOGUE.items()
    for tab, details in entry["tabs"].items()
    for action in details["actions"]
)

STARTER_ROLES = {
    "Owner": ALL,
    "Support": {
        "shops.list.view", "shops.notes.view", "shops.notes.edit", "users.list.view",
        "users.password.edit", "money.payments.view", "money.plans.view", "support.questions.view",
        "support.questions.edit", "support.problems.view", "support.announcements.view",
        "logs.signins.view",
    },
    "Viewer": {
        "shops.list.view", "users.list.view", "money.payments.view", "money.plans.view",
        "support.questions.view", "support.problems.view", "support.announcements.view",
    },
}


def complete(permissions: list[str]) -> list[str]:
    views = {p.removesuffix("edit") + "view" for p in permissions if p.endswith(".edit")}
    return sorted((views & ALL).union(permissions))
