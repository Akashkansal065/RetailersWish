"""Starting clean after practising. The owner asks for it here, and app/forget.py takes the
practice bills away that night, right after the backup. Items, customers, suppliers, staff and
settings stay. The law wants real books kept for years, so this is only for the first weeks."""

from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StringConstraints

from app.core import Caller, every_store, lock, needs

router = APIRouter()

See = Annotated[Caller, needs("business.details.view")]
Edit = Annotated[Caller, needs("business.details.edit")]

DAYS = 90  # after the shop was opened here

# What a business entered while it practised. Every table with a business_id is either here or in STAYS.
GOES = frozenset({
    "account_months", "alerts", "asset_steps", "assets", "attendance", "bank_lines", "bank_marks", "batches", "bill_links", "cash_closings", "cheques", "claim_steps",
    "clockings", "crate_moves", "credit_reversals", "customer_contacts", "deliveries", "delivery_events", "document_codes",
    "document_lines", "document_offers", "documents", "expense_shares", "expense_taxes", "field_collection_ends", "field_collections", "field_visits",
    "gst_choices", "gst_file_rows", "gst_files", "instalment_payments", "instalment_plans", "instalments", "journal_lines", "journals",
    "late_interest", "leave_requests", "low_told", "money_entries", "number_series", "online_order_ends", "online_orders", "online_steps", "party_entries",
    "payment_requests", "payslip_cancels", "payslips", "point_entries", "prescriptions", "price_asks", "productions", "purchase_charges",
    "purchase_order_ends", "purchase_order_lines", "purchase_orders", "rebates_given", "receipt_ends", "receipt_lines", "receipts",
    "refill_calls", "repacks", "returns_sent", "sale_order_ends", "sale_order_lines", "sale_orders", "serial_moves", "shift_ends", "shifts", "staff_entries",
    "staff_extras", "standing_bills", "standing_marks", "statement_links", "stock_count_ends", "stock_count_entries", "stock_counts",
    "stock_moves", "stock_request_ends", "stock_request_lines", "stock_requests", "stock_totals", "tds_payments", "transfer_lines",
    "transfer_receipt_lines", "transfer_receipts", "transfers", "trip_bills", "trips", "voucher_entries", "vouchers", "work_orders",
    "work_steps", "work_undone",
})
STAYS = frozenset({
    "access_log", "accounts", "agreements", "assistant_uses", "bank_rules", "beats", "breaches", "change_log", "clean_starts", "consents",
    "contract_visits", "contracts", "counters", "crate_kinds", "employees", "error_log", "expense_limits", "holidays", "item_barcodes",
    "item_photos", "items", "member_levels", "offer_items", "offers", "parties", "pay_terms", "plan_payments", "portal_sessions", "price_list_items",
    "price_lists", "privacy_request_events", "privacy_requests", "push_devices", "rebates", "recipes", "refill_stops", "repeating_expenses", "repeating_journals", "roles",
    "sales_targets", "salespeople", "sent_messages", "sessions", "shop_keys", "shop_notes", "sign_ins", "staff_things", "standing_orders",
    "store_levels", "stores", "subscription_addons", "subscriptions", "supplier_items", "supplier_links", "tds_kinds", "ticket_messages", "tickets", "two_steps", "users",
})

# Signs that this was not practice. The nightly job looks once more.
REAL = (
    f"SELECT CASE WHEN b.created_at < now() - interval '{DAYS} days' THEN 'The shop has been open here for more than {DAYS} days. The law asks you to keep its books.' "
    "  WHEN b.locked_until IS NOT NULL THEN 'Months of the books are locked, so they were in real use.' "
    "  WHEN EXISTS (SELECT FROM document_codes c WHERE c.business_id = b.id) THEN 'Bills have an e-invoice or an e-way bill, so the government knows them.' "
    "  WHEN EXISTS (SELECT FROM payment_requests p WHERE p.business_id = b.id AND p.paid_at IS NOT NULL) THEN 'Customers have paid through Razorpay.' "
    "  ELSE '' END AS why FROM businesses b WHERE b.id = %s"
)


@router.get("/api/clean-start")
def clean_start(caller: See):
    with every_store(caller):
        return {
            "allowed": caller.is_owner, "why": caller.db.execute(REAL, (caller.business_id,)).fetchone()["why"],
            "last": caller.db.execute(
                "SELECT asked_at, done_at, problem FROM clean_starts WHERE cancelled_at IS NULL OR problem <> '' ORDER BY asked_at DESC LIMIT 1").fetchone(),
            "until": caller.db.execute("SELECT created_at FROM businesses").fetchone()["created_at"] + timedelta(days=DAYS),
            **caller.db.execute(
                "SELECT (SELECT count(*) FROM documents WHERE kind = 'sale') AS bills, (SELECT count(*) FROM documents WHERE kind = 'purchase') "
                "  AS purchases, (SELECT count(*) FROM money_entries) AS money").fetchone(),
        }


class CleanStart(BaseModel):
    code: Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=60)]  # typed once more, to be sure


@router.post("/api/clean-start", status_code=204)
def ask(body: CleanStart, caller: Edit):
    if not caller.is_owner:
        raise HTTPException(403, "Only an owner can do this")
    if body.code != caller.db.execute("SELECT code FROM businesses").fetchone()["code"]:
        raise HTTPException(422, "This is not the code of your shop")
    lock(caller, "clean start")
    with every_store(caller):
        if why := caller.db.execute(REAL, (caller.business_id,)).fetchone()["why"]:
            raise HTTPException(409, why)
    caller.db.execute(
        "INSERT INTO clean_starts (business_id, user_id) VALUES (%s, %s) "
        "ON CONFLICT (business_id) WHERE cancelled_at IS NULL AND done_at IS NULL DO NOTHING", (caller.business_id, caller.user_id))


@router.delete("/api/clean-start", status_code=204)
def cancel(caller: Edit):
    """Keeping everything is safe, so this does not need an owner."""
    caller.db.execute("UPDATE clean_starts SET cancelled_at = now() WHERE cancelled_at IS NULL AND done_at IS NULL")
