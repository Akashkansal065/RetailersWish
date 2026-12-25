export class ApiError extends Error {
  /** Set when a second person has to agree first, together with the request that was stopped. */
  approval?: { kind: string; target: string | null; text: string };
  body?: unknown;
  constructor(readonly status: number, message: string) { super(message); }
}
/** The server could not be reached. */
export class Offline extends Error {
  constructor() { super('No connection to the server. Check the internet and try again.'); }
}

export interface Me {
  id: string; username: string; name: string; role: string; business: string;
  shop_code: string; business_id: string; permissions: string[];
  store_id: string | null; // the only store this person works in, or null for every store
  stores: StoreName[];
  visit_places: boolean; // Visits outside note where the phone was.
  medical: boolean; distributor: boolean; // What the shop sells, which decides the tabs it needs.
  banks?: { id: string; name: string }[]; // Bank accounts besides the main one.
  on_payroll: boolean; // Someone pays this person through the payroll, so they can see their own pay.
  may_give: string[]; // what this person may put into a role, whatever the plan is
  subscription: Standing; notices: { id: string; text: string }[]; new_password_due: boolean;
  privacy?: { terms: boolean; breaches: number }; // The terms wait for the owner, and open data breaches.
}
export interface Standing {
  state: 'free' | 'active' | 'grace' | 'ended'; plan: string; trial: boolean; ends_on: string | null;
  last_grace_day: string | null; days_left: number | null; support_phone: string; support_email: string;
}
export interface StoreName { id: string; name: string }

let chosenStore: string | null = null;
/** From now on every request is about this store, or about all of them. */
export const chooseStore = (id: string | null) => { chosenStore = id; };

let signedOut = () => {};
export const onSignedOut = (action: () => void) => { signedOut = action; };

function problem(status: number, body: unknown): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail) && detail[0]) {
    const field = String(detail[0].loc?.at(-1) ?? '').replaceAll('_', ' ');
    return `Check ${field}: ${String(detail[0].msg).replace(/^Value error, /, '')}`;
  }
  return `The server could not do this (error ${status})`;
}

export async function request<T>(method: string, path: string, body?: unknown, wait?: number): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api/${path}`, {
      method,
      headers: {
        ...(body === undefined || body instanceof Blob ? {} : { 'Content-Type': 'application/json' }),
        ...(chosenStore ? { 'X-Store': chosenStore } : {}),
      },
      body: body === undefined || body instanceof Blob ? body : JSON.stringify(body),
      signal: AbortSignal.timeout(wait ?? (body instanceof Blob ? 120_000 : 20_000)),
    });
  } catch {
    throw new Offline();
  }
  if (response.status === 204) return undefined as T;
  if (response.ok && response.headers.get('Content-Type')?.includes('xml')) return await response.text() as T;
  const json = await response.json().catch(() => null);
  if (response.ok) return json as T;
  if (response.status === 401 && path !== 'login') signedOut();
  // The web server in front answers these itself while the app restarts.
  if ([502, 503, 504].includes(response.status)) throw new Offline();
  throw Object.assign(new ApiError(response.status, problem(response.status, json)), { approval: json?.approval, body });
}

export const get = <T>(path: string) => request<T>('GET', path);
export const post = <T = void>(path: string, body?: unknown, wait?: number) => request<T>('POST', path, body, wait);
export const put = (path: string, body: unknown) => request<void>('PUT', path, body);
export const patch = (path: string, body: unknown) => request<void>('PATCH', path, body);
export const remove = (path: string) => request<void>('DELETE', path);

export interface Item {
  id: string; name: string; barcode: string | null; unit: string; hsn: string; gst_bp: number;
  price: number; mrp: number | null; cost?: number | null; avg_cost?: number | null; low_stock: number; active: boolean; stock?: number;
  category: string; brand: string; style: string; size: string; colour: string;
  wholesale_price: number | null; wholesale_qty: number | null;
  tracks_batches: boolean; tracks_serials: boolean; warranty_months: number; is_service: boolean; online: boolean;
  salt: string; schedule: '' | 'H' | 'H1' | 'X'; rack: string; scale_code: string | null; photo?: number | null;
  pack: number; // Tablets in a strip, or 1 for goods that are not sold loose.
  case_size: number; scheme_buy: number; scheme_free: number;
  barcodes?: { code: string; qty: number }[]; held?: number; lead_days?: number | null; order_min?: number;
  ask_price?: boolean; discount_limit?: number | null; no_commission?: boolean; no_gst?: 'nil' | 'exempt' | 'outside'; shelf_days?: number | null;
  parts?: { item_id: string; qty: number }[]; // Of a kit, which has no stock of its own.
}
export interface Business {
  code?: string; privacy?: boolean; // A privacy contact is set, so bills show the way to the notice.
  name: string; gst_scheme: 'regular' | 'composition' | 'unregistered'; gstin: string | null;
  state_code: string; phone: string; bill_footer: string; discount_limit: number; credit_days: number;
  upi_id: string; link_orders: boolean; online: 'off' | 'chosen' | 'all'; online_note: string;
  medical: boolean; distributor: boolean; scale_prefix: string; scale_holds: 'weight' | 'price'; // The labels of a weighing scale.
  visit_places: boolean; online_pay: boolean;
  let_go_limit: number; usual_credit: number | null; overdue_ignore: number; stock_check: 'off' | 'warn' | 'stop'; hsn_digits: 4 | 6; late_marks: number | null; point_days: number | null; late_bp: number; late_free: number; quote_terms: string; order_terms: string;
  cleaned_at?: string | null; // The practice bills from before are gone.
  pays?: boolean; // Razorpay can tell a counter that the money came.
  rx_ask: 'all' | 'H1'; // Which medicines need a prescription on the bill.
  return_limit: number | null; correction_limit: number | null; price_cut_limit: number | null; // From here on someone has to approve.
  point_spend: number; point_value: number; // One point for this many paise spent, and what it pays.
}
export interface Customer { id: string; name: string; phone: string; gstin: string | null; wholesale?: boolean; credit_left?: number | null; points?: number;
  address?: string; drug_licence?: string; credit_days?: number | null; price_list_id?: string | null; overdue?: number; birthday?: string; level_id?: string | null; member_until?: string | null }
export interface PriceList { id: string; name: string; base: 'price' | 'wholesale'; less_bp: number; active: boolean; items: Record<string, number> }
/** Who prescribed the medicines on a bill, and for whom. */
export interface Prescription {
  patient: string; patient_address: string; phone: string; doctor: string; doctor_reg: string; doctor_address: string;
  day: string | null; refill_on: string | null; refill_ok?: boolean; guardian?: string; guardian_proof?: string;
}
export interface Doctor { doctor: string; doctor_reg: string; doctor_address: string }
export interface Payment { method: string; amount: number }
export interface Line {
  item_id: string; name: string; hsn: string; unit: string; gst_bp: number; qty: number;
  price: number; discount: number; free?: number; batch_id?: string | null; serials?: string[];
  warranty?: string | null; // The last day.
}
/** What a bill prints about the goods besides their price. */
export interface Goods { brand?: string; pack?: number; schedule?: string; batches?: { number: string; expires: string | null; mrp: number | null; qty: number }[] }
export interface Batch { stopped?: boolean; id: string; item_id: string; number: string; expires: string | null; price: number | null; mrp: number | null; qty: number }
export interface Delivery { address: string; phone: string; due: string | null }
export interface OfferUsed { id?: string; name: string; amount: number }
export interface Credit { code: string; amount: number }
export type Kind = 'sale' | 'sale_return' | 'sale_credit' | 'sale_debit' | 'purchase' | 'purchase_return' | 'purchase_credit' | 'purchase_debit';
/** A saved bill, purchase, return or note as the server sends it. */
export interface Document {
  id: string; kind: Kind; store: string; own_gstin?: string | null; store_address: string; // The GSTIN it was made under.
  number: string; at: string; made_by: string; party_id: string | null;
  party_name: string; party_gstin: string | null; place: string; gst_scheme: Business['gst_scheme'];
  original_number: string | null; supplier_ref: string | null; supplier_date: string | null;
  discount: number; taxable: number; cgst: number; sgst: number; igst: number; round_off: number;
  total: number; note: string; flags: string[]; payments: (Payment & { code?: string | null })[];
  party_ref?: string; offers?: OfferUsed[]; points?: number; // Points earned with this bill.
  rx?: Prescription | null; due?: string | null; drug_licence?: string; pharmacist?: string; fssai?: string;
  party_address?: string; party_licence?: string;
  party_phone: string; codes: { kind: 'einvoice' | 'eway'; number: string; ack: string; day: string | null; qr: string }[];
  advance?: number; salesperson?: string | null; order_number?: string | null; delivery_address?: string | null;
  charges?: { id: string; name: string; amount: number; by_what: string; at: string; by: string }[]; receipts?: string[]; // Of a purchase.
  changes: { id: string; kind: Kind; number: string; at: string; total: number }[];
  lines: (Line & Goods & { line: number; taxable: number; cgst: number; sgst: number; igst: number; total: number; returned: number; batch?: string })[];
}
