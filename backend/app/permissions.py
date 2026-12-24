"""What each role may do, down to the tab.

A permission is "feature.tab.action". "view" opens the tab and its data, and
"edit" also allows changes. To add a tab, list it here and use its permission on
the routes behind it. Roles belong to each shop and are stored in the database.
"""

CATALOGUE = {
    "business": {
        "label": "Business",
        "tabs": {"details": {"label": "Details", "actions": ("view", "edit")}},
    },
    "stores": {
        "label": "Stores",
        "tabs": {"list": {"label": "Store list", "actions": ("view", "edit")}},
    },
    "staff": {
        "label": "Staff",
        "tabs": {
            "people": {"label": "People", "actions": ("view", "edit")},
            "roles": {"label": "Roles and permissions", "actions": ("view", "edit")},
        },
    },
    "history": {
        "label": "Change history",
        "tabs": {"changes": {"label": "Changes", "actions": ("view",)}},
    },
}

ALL = frozenset(
    f"{feature}.{tab}.{action}"
    for feature, entry in CATALOGUE.items()
    for tab, details in entry["tabs"].items()
    for action in details["actions"]
)

# The change history shows old and new values, so each entry also needs the view
# permission of the tab that its data belongs to.
HISTORY_NEEDS = {
    "businesses": "business.details.view",
    "stores": "stores.list.view",
    "users": "staff.people.view",
    "roles": "staff.roles.view",
}

# Every new business starts with these. All except Owner can be changed.
STARTER_ROLES = {
    "Owner": ALL,
    "Manager": {
        "business.details.view", "stores.list.view", "stores.list.edit",
        "staff.people.view", "staff.people.edit", "staff.roles.view",
    },
    "Cashier": {"business.details.view", "stores.list.view"},
    "Accountant": {"business.details.view", "stores.list.view", "history.changes.view"},
}


def complete(permissions: list[str]) -> list[str]:
    """Editing a tab is useless without seeing it, so "edit" always brings "view"."""
    views = {p.removesuffix("edit") + "view" for p in permissions if p.endswith(".edit")}
    return sorted(views.union(permissions))
