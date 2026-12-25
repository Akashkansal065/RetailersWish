"""Keeps a list of who opened personal data, as rule 6 of the Digital Personal Data Protection
Rules asks. Changes are in the change history. This is about looking."""

from uuid import UUID

from psycopg import Connection

# Every GET route that shows people's names, phones, health or pay. A test fails when a route
# is neither here nor in that test's own list of routes without personal data.
PERSONAL = {
    "/api/customers": "Customer list",
    "/api/customers/{party_id}": "A customer's account",
    "/api/customers/{party_id}/points": "A customer's points",
    "/api/customers/{party_id}/consent": "A customer's consent",
    "/api/customers/{party_id}/last-bills": "A customer's last bills",
    "/api/late-interest": "Bills that are paid late",
    "/api/tds": "Tax taken off payments",
    "/api/cheques": "Cheques",
    "/api/contracts": "Charges that come back",
    "/api/rebates/{rebate_id}": "What customers bought in a period",
    "/api/instalments": "Dues in instalments",
    "/api/instalments/bills/{party_id}": "A customer's bills with dues",
    "/api/workshop": "Repairs and alterations",
    "/api/workshop/{order_id}": "A repair or alteration",
    "/api/rounds": "Daily deliveries",
    "/api/rounds/orders": "Customers with daily deliveries",
    "/api/rounds/to-bill": "Daily deliveries to bill",
    "/api/batches/{batch_id}/sales": "Who bought from a batch",
    "/api/shifts": "Shifts of cashiers",
    "/api/approvals": "Requests for an approval",
    "/api/approvals/{approval_id}": "A request for an approval",
    "/api/forecast": "Cash forecast",
    "/api/reports/unusual": "Unusual activity by person",
    "/api/targets": "Sales targets",
    "/api/crates": "Crates that customers have",
    "/api/licences": "Licences that end",
    "/api/keep-in-touch": "Birthdays, and customers who stay away",
    "/api/suppliers": "Supplier list",
    "/api/suppliers/{party_id}": "A supplier's account",
    "/api/counter-data": "Customers for a billing counter",
    "/api/bills": "Bill list",
    "/api/bills/{bill_id}": "A bill",
    "/api/returns": "Return list",
    "/api/returns/bill": "A bill, for a return",
    "/api/returns/{return_id}": "A return",
    "/api/sale-orders": "Quotations and customer orders",
    "/api/sale-orders/{order_id}": "A quotation or customer order",
    "/api/deliveries": "Home deliveries",
    "/api/online-orders": "Online orders",
    "/api/vouchers": "Store credit and gift vouchers",
    "/api/vouchers/{code}": "Store credit or a gift voucher",
    "/api/einvoices": "E-invoices and e-way bills",
    "/api/eway/{document_id}": "An e-way bill",
    "/api/medical/register": "Medicine register",
    "/api/medical/doctors": "Sales by doctor",
    "/api/medical/refills": "Refill reminders",
    "/api/field": "Customers of a beat",
    "/api/field/customers/{party_id}": "A customer of a beat",
    "/api/visits": "Visits to customers",
    "/api/collections": "Collections from customers",
    "/api/trips/ready": "Bills to load",
    "/api/trips/{trip_id}": "A loading sheet",
    "/api/employees": "Employee list",
    "/api/attendance": "Attendance",
    "/api/employees/{employee_id}/pay": "An employee's pay",
    "/api/employees/{employee_id}/tax": "An employee's income tax",
    "/api/employees/{employee_id}/leaving": "What an employee gets when they leave",
    "/api/employees/{employee_id}/arrears": "An employee's pay",
    "/api/employees/{employee_id}/things": "Papers and things of an employee",
    "/api/leave-requests": "Requests for leave",
    "/api/pay-returns": "Lists for the PF, ESI and tax returns",
    "/api/staff-advances": "Staff advances",
    "/api/staff-advances/{employee_id}": "An employee's advances",
    "/api/salaries": "Salaries",
    "/api/salary-payments/{employee_id}": "An employee's salary payments",
    "/api/salespeople": "Salespeople",
    "/api/reports/salespeople": "Sales by salesperson",
    "/api/users": "People who can sign in",
    "/api/sign-ins": "Sign-ins",
    "/api/sessions": "Devices signed in",
    "/api/changes": "Change history",
    "/api/serials": "Serial numbers and who bought them",
    "/api/reports/dues": "Dues by age",
    "/api/reports/gstr1": "GSTR-1 file",
    "/api/reports/tally": "Tally file",
    "/api/account-entries": "Entries of an account",
    "/api/daybook": "Day book",
    "/api/bank": "Bank matching",
    "/api/privacy-requests": "Requests about personal data",
    "/api/privacy-requests/{request_id}": "A request about personal data",
}


def note(db: Connection, business: UUID, user: UUID, what: str, subject: UUID | None, ip: str) -> None:
    """Once an hour is enough for the same person and the same thing: screens load again often."""
    db.execute(
        "INSERT INTO access_log (business_id, user_id, what, subject, ip) SELECT %(business)s, %(user)s, %(what)s, "
        "  %(subject)s, %(ip)s WHERE NOT EXISTS (SELECT FROM access_log WHERE user_id = %(user)s AND what = %(what)s "
        "  AND subject IS NOT DISTINCT FROM %(subject)s::uuid AND at > now() - interval '1 hour')",
        {"business": business, "user": user, "what": what, "subject": subject, "ip": ip},
    )


def opened(request, db: Connection, business: UUID, user: UUID, ip: str) -> None:
    """After a request that worked."""
    route = request.scope.get("route")
    what = request.method == "GET" and PERSONAL.get(getattr(route, "path", ""))
    if what:
        subject = next((value for value in map(as_uuid, request.path_params.values()) if value), None)
        note(db, business, user, what, subject, ip)


def as_uuid(value: object) -> UUID | None:
    try:
        return UUID(str(value))
    except ValueError:
        return None
