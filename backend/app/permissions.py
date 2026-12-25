"""What each role may do, down to the tab.

A permission is "feature.tab.action". "view" opens the tab and its data, and
"edit" also allows changes. To add a tab, list it here and use its permission on
the routes behind it. Roles belong to each shop and are stored in the database.
"""

def _tab(label, *actions):
    return {"label": label, "actions": actions}


CATALOGUE = {
    "billing": {
        "label": "Billing",
        "tabs": {
            "counter": _tab("Make bills", "edit"),
            "bills": _tab("Everyone's bills", "view"),
            "orders": _tab("Quotations and customer orders", "view", "edit"),
            "deliveries": _tab("Home deliveries", "view", "edit"),
            "online": _tab("Orders from the online page", "view", "edit"),
            "einvoices": _tab("E-invoices", "view", "edit"),
            "ewaybills": _tab("E-way bills", "view", "edit"),
            "offers": _tab("Offers and combos", "view", "edit"),
            "discounts": _tab("Discounts above the limit", "edit"),
            "returns": _tab("Customer returns, credit and debit notes", "view", "edit"),
            "vouchers": _tab("Store credit and gift vouchers", "view", "edit"),
        },
    },
    "items": {
        "label": "Items",
        "tabs": {
            "list": _tab("Items and selling prices", "view", "edit"),
            "cost": _tab("Cost price", "view"),
        },
    },
    "stock": {
        "label": "Stock",
        "tabs": {
            "levels": _tab("Stock on hand", "view"),
            "adjustments": _tab("Stock movements and corrections", "view", "edit"),
            "batches": _tab("Batches and expiry dates", "view", "edit"),
            "serials": _tab("Serial numbers and warranty", "view", "edit"),
            "counts": _tab("Stock counts", "view", "edit"),
            "transfers": _tab("Transfers between stores", "view", "edit"),
            "restock": _tab("Restocking all stores together", "view", "edit"),
        },
    },
    "purchases": {
        "label": "Purchases",
        "tabs": {
            "orders": _tab("Purchase orders", "view", "edit"),
            "bills": _tab("Supplier bills, returns and corrections", "view", "edit"),
            "gst": _tab("Matching with GSTR-2B from the GST portal", "view", "edit"),
        },
    },
    "customers": {
        "label": "Customers",
        "tabs": {
            "list": _tab("Customers and dues", "view", "edit"),
            "payments": _tab("Receive payments", "edit"),
            "limits": _tab("Prices, credit limits, and credit above the limit", "edit"),
            "points": _tab("Loyalty point corrections", "edit"),
            "prices": _tab("Price lists", "view", "edit"),
            "instalments": _tab("Dues in instalments", "view", "edit"),
            "touch": _tab("Birthdays, and customers who stay away", "view", "edit"),
        },
    },
    "suppliers": {
        "label": "Suppliers",
        "tabs": {
            "list": _tab("Suppliers and dues", "view", "edit"),
            "payments": _tab("Pay suppliers", "edit"),
        },
    },
    "medical": {
        "label": "Medical store",
        "tabs": {
            "register": _tab("Prescription and Schedule H1 register", "view"),
            "refills": _tab("Refill reminders", "view", "edit"),
        },
    },
    "field": {
        "label": "Distribution",
        "tabs": {
            "orders": _tab("Take orders and collect money on own beats", "edit"),
            "beats": _tab("Beats, and everyone's visits", "view", "edit"),
            "collections": _tab("Money that salespeople collected", "view", "edit"),
            "trips": _tab("Loading sheets and trips", "view", "edit"),
            "crates": _tab("Crates and bottles that come back", "view", "edit"),
        },
    },
    "services": {
        "label": "Services",
        "tabs": {
            "workshop": _tab("Repairs and alterations", "view", "edit"),
            "rounds": _tab("Daily deliveries, such as milk", "view", "edit"),
        },
    },
    "money": {
        "label": "Money",
        "tabs": {
            "expenses": _tab("Expenses", "view", "edit"),
            "closing": _tab("Cash closing, and what each cashier took", "view", "edit"),
            "daybook": _tab("Day book", "view"),
            "accounts": _tab("Accounts and journal entries", "view", "edit"),
            "bank": _tab("Matching with the bank statement", "view", "edit"),
            "forecast": _tab("Cash forecast", "view", "edit"),
            "lock": _tab("Lock and open finished months", "edit"),
        },
    },
    "reports": {
        "label": "Reports",
        "tabs": {
            "sales": _tab("Sales", "view"),
            "profit": _tab("Gross profit", "view"),
            "gst": _tab("GST summary", "view"),
            "books": _tab("Profit and loss, balance sheet", "view"),
            "tally": _tab("Tally export", "view"),
            "commission": _tab("Sales and commission by salesperson", "view"),
            "dues": _tab("Dues by age", "view"),
            "assistant": _tab("Ask the assistant about the shop", "view"),
            "unusual": _tab("Unusual activity by person", "view"),
        },
    },
    "approvals": {
        "label": "Approvals",
        "tabs": {"requests": _tab("Approve what is above a limit", "view", "edit")},
    },
    "business": {"label": "Business", "tabs": {
        "details": _tab("Details", "view", "edit"),
        "connections": _tab("Own accounts with Razorpay, WhatsApp and the e-invoice portal", "view", "edit"),
    }},
    "stores": {"label": "Stores", "tabs": {"list": _tab("Store list", "view", "edit")}},
    "staff": {
        "label": "Staff",
        "tabs": {
            "people": _tab("People", "view", "edit"),
            "salespeople": _tab("Salespeople", "view", "edit"),
            "employees": _tab("Employees, without their pay", "view", "edit"),
            "attendance": _tab("Attendance", "view", "edit"),
            "advances": _tab("Advances to staff", "view", "edit"),
            "salaries": _tab("Salaries and payslips", "view", "edit"),
            "roles": _tab("Roles and permissions", "view", "edit"),
            "signins": _tab("Sign-ins, and signing people out", "view", "edit"),
        },
    },
    "subscription": {
        "label": "Subscription",
        "tabs": {"plan": _tab("Plan, payments and invoices", "view", "edit")},
    },
    "privacy": {
        "label": "Privacy",
        "tabs": {
            "notice": _tab("Privacy notice, contact and how long data is kept", "view", "edit"),
            "requests": _tab("People's requests, and everything held about one person", "view", "edit"),
            "breaches": _tab("Data breaches", "view", "edit"),
            "access": _tab("Who opened personal data", "view"),
        },
    },
    "help": {"label": "Help", "tabs": {"requests": _tab("Everyone's questions to support", "view")}},
    "history": {"label": "Change history", "tabs": {"changes": _tab("Changes", "view")}},
}

ALL = frozenset(
    f"{feature}.{tab}.{action}"
    for feature, entry in CATALOGUE.items()
    for tab, details in entry["tabs"].items()
    for action in details["actions"]
)

# These reach past one store, so people limited to a store never have them,
# whatever their role says.
WHOLE_BUSINESS = frozenset({
    "business.details.edit", "business.connections.view", "business.connections.edit", "stores.list.edit", "staff.roles.edit", "reports.gst.view",
    "money.forecast.view", "money.forecast.edit",
    "money.accounts.view", "money.accounts.edit", "money.bank.view", "money.bank.edit",
    "money.lock.edit", "stock.restock.view", "stock.restock.edit", "purchases.gst.view", "purchases.gst.edit", "reports.books.view", "reports.tally.view",
    "history.changes.view", "staff.signins.view", "staff.signins.edit",
    "subscription.plan.view", "subscription.plan.edit", "help.requests.view",
    "privacy.notice.view", "privacy.notice.edit", "privacy.requests.view", "privacy.requests.edit",
    "privacy.breaches.view", "privacy.breaches.edit", "privacy.access.view",
})

# A plan can never leave these tabs out. Without them nobody could run the shop or pay.
IN_EVERY_PLAN = frozenset({
    "billing.counter", "billing.bills", "items.list", "business.details", "stores.list",
    "staff.people", "staff.roles", "staff.signins", "subscription.plan", "help.requests",
    "history.changes",
    # The law asks for these whatever a shop pays.
    "privacy.notice", "privacy.requests", "privacy.breaches", "privacy.access",
})

# After the subscription has ended people can still look at everything, and do only this.
KEPT_AFTER_END = frozenset({
    "subscription.plan.edit", "staff.signins.edit", "privacy.notice.edit", "privacy.requests.edit",
    "privacy.breaches.edit",
})

# The change history shows old and new values, so each entry also needs the view
# permission of every tab that its data belongs to. Ledger tables are not listed:
# they are never edited, so they have no history.
HISTORY_NEEDS = {
    "businesses": {"business.details.view"},
    "clean_starts": {"business.details.view"},
    "stores": {"stores.list.view"},
    "users": {"staff.people.view"},
    "roles": {"staff.roles.view"},
    "items": {"items.list.view"},  # The cost is removed without items.cost.view.
    "store_levels": {"stock.levels.view"},
    "repeating_expenses": {"money.expenses.view"},
    "repeating_journals": {"money.accounts.view"},
    "salespeople": {"staff.salespeople.view"},
    "employees": {"staff.employees.view", "staff.advances.view"},
    "batches": {"stock.batches.view"},
    "accounts": {"money.accounts.view"},
    "offers": {"billing.offers.view"},
    "shop_keys": {"business.connections.view"},
    "work_orders": {"services.workshop.view"},
    "standing_orders": {"services.rounds.view"},
    "sales_targets": {"staff.salespeople.view"},
    "crate_kinds": {"field.crates.view"},
    "member_levels": {"billing.offers.view"},
    "instalment_plans": {"customers.instalments.view"},
    "parties": {"customers.list.view", "suppliers.list.view"},
    "subscriptions": {"subscription.plan.view"},
    "subscription_addons": {"subscription.plan.view"},
    "plan_payments": {"subscription.plan.view"},
    "price_lists": {"customers.prices.view"},
    "price_list_items": {"customers.prices.view"},
    "beats": {"field.beats.view"},
    "breaches": {"privacy.breaches.view"},
    "recipes": {"items.list.view"},
    "item_barcodes": {"items.list.view"},
    "bank_rules": {"money.bank.view"},
    "assets": {"money.accounts.view"},
    "cash_plans": {"money.forecast.view"},
    "holidays": {"staff.attendance.view"},
    "staff_extras": {"staff.salaries.view"},
    "credit_reversals": {"money.accounts.view"},
    "tds_kinds": {"money.expenses.view"},
    "price_asks": {"purchases.orders.view"},
    "cheques": {"customers.list.view", "suppliers.list.view"},
    "expense_limits": {"money.expenses.view"},
    "contracts": {"services.rounds.view"},
    "contract_visits": {"services.rounds.view"},
    "rebates": {"billing.offers.view"},
    "leave_requests": {"staff.attendance.view"},
    "staff_things": {"staff.employees.view"},
}

_CASHIER = {
    "billing.counter.edit", "items.list.view", "stock.levels.view", "customers.list.view",
    "business.details.view", "stores.list.view", "stock.serials.view",
    "billing.orders.view", "billing.orders.edit", "billing.deliveries.view",
    "billing.deliveries.edit",
}

# Added when a shop says that it is a distributor.
FIELD_SALESPERSON = {"field.orders.edit"}

# Every new business starts with these. All except Owner can be changed.
STARTER_ROLES = {
    "Owner": ALL,
    "Manager": _CASHIER | {
        "billing.online.view", "billing.online.edit", "billing.einvoices.view", "billing.einvoices.edit",
        "billing.ewaybills.view", "billing.ewaybills.edit",
        "billing.bills.view", "billing.offers.view", "billing.offers.edit", "billing.discounts.edit", "billing.returns.view",
        "billing.returns.edit", "billing.vouchers.view", "billing.vouchers.edit", "items.list.edit", "items.cost.view", "stock.adjustments.view",
        "stock.adjustments.edit", "stock.transfers.view", "stock.transfers.edit", "stock.batches.view",
        "stock.batches.edit", "stock.serials.view", "stock.serials.edit", "stock.counts.view",
        "stock.counts.edit",
        "purchases.orders.view",
        "purchases.orders.edit", "purchases.bills.view", "purchases.bills.edit",
        "customers.list.edit", "customers.payments.edit", "customers.limits.edit",
        "customers.points.edit", "customers.instalments.view", "customers.instalments.edit",
        "customers.touch.view", "customers.touch.edit", "suppliers.list.view",
        "suppliers.list.edit", "suppliers.payments.edit", "money.expenses.view",
        "money.expenses.edit", "money.closing.view", "money.closing.edit", "money.daybook.view",
        "reports.sales.view", "reports.profit.view", "reports.gst.view", "reports.commission.view",
        "staff.salespeople.view", "staff.salespeople.edit", "stores.list.edit",
        "staff.people.view", "staff.people.edit", "staff.roles.view",
        # Not the salaries. An owner who wants a manager to pay them can add that.
        "staff.employees.view", "staff.employees.edit", "staff.attendance.view",
        "staff.attendance.edit", "staff.advances.view", "staff.advances.edit",
        "medical.register.view", "medical.refills.view", "medical.refills.edit",
        "customers.prices.view", "customers.prices.edit", "reports.dues.view",
        "field.orders.edit", "field.beats.view", "field.beats.edit", "field.collections.view",
        "field.collections.edit", "field.trips.view", "field.trips.edit", "field.crates.view", "field.crates.edit",
        "services.workshop.view", "services.workshop.edit", "services.rounds.view", "services.rounds.edit",
        "privacy.notice.view", "privacy.requests.view", "privacy.requests.edit",
        "approvals.requests.view", "approvals.requests.edit",
        "stock.restock.view", "stock.restock.edit",
    },
    "Cashier": _CASHIER,
    "Accountant": {p for p in ALL if p.endswith(".view")} - {
        "staff.people.view", "staff.roles.view", "staff.salespeople.view", "business.connections.view",
        "staff.signins.view", "help.requests.view",
        "privacy.notice.view", "privacy.requests.view", "privacy.breaches.view", "privacy.access.view",
        # What patients take is not an accountant's business.
        "medical.register.view", "medical.refills.view",
    } | {"money.accounts.edit", "money.bank.edit", "money.lock.edit", "purchases.gst.edit"},
}


def complete(permissions: list[str]) -> list[str]:
    """Editing a tab is useless without seeing it, so "edit" brings "view" where the tab has one."""
    views = {p.removesuffix("edit") + "view" for p in permissions if p.endswith(".edit")}
    return sorted((views & ALL).union(permissions))


def without_tabs(permissions: frozenset[str], left_out: list[str]) -> frozenset[str]:
    """Take away the tabs, given as "feature.tab", that a plan does not have."""
    gone = set(left_out) - IN_EVERY_PLAN
    return frozenset(one for one in permissions if one.rsplit(".", 1)[0] not in gone)
