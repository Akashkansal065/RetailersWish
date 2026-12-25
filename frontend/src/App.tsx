import { useEffect, useState, type ReactNode } from 'react';
import { renewAlerts, stopAlerts } from './alerts';
import { ApiError, chooseStore, get, Offline, onSignedOut, post, type Me, type StoreName } from './api';
import { forget, queued, read, sendBills, unsent, write } from './device';
import { day } from './format';
import { Menu } from './menu';
import { AccountPage } from './pages/Account';
import { ConnectionsPage } from './pages/Connections';
import { AssistantPage } from './pages/Assistant';
import { AdminPage, HelpPage, SignInsPage } from './pages/Admin';
import { BatchesPage } from './pages/Batches';
import { BillsPage, ReturnsPage } from './pages/Bills';
import { CounterPage } from './pages/Counter';
import { CountsPage } from './pages/Counts';
import { ItemsPage } from './pages/Items';
import { MoveInPage } from './pages/MoveIn';
import { LabelsPage } from './pages/Labels';
import { CashiersPage } from './pages/Cashiers';
import { ClosingPage, DaybookPage, ExpensesPage } from './pages/Money';
import { AdvancesPage, AttendancePage, EmployeesPage, MyPayPage, PayReturnsPage, SalariesPage } from './pages/Payroll';
import { PartiesPage } from './pages/Parties';
import { OpenedPage, PrivacyPage, RequestsPage, ShopBreachesPage } from './pages/Privacy';
import { InstalmentsPage, TouchPage } from './pages/Members';
import { ChequesPage } from './pages/Cheques';
import { MedicineRegisterPage, RefillsPage } from './pages/Medical';
import { BeatsPage, CollectionsPage, FieldPage } from './pages/Field';
import { PriceListsPage } from './pages/PriceLists';
import { TripsPage } from './pages/Trips';
import { OffersPage } from './pages/Offers';
import { OrdersPage } from './pages/Orders';
import { NewPurchasePage, PurchasesPage } from './pages/Purchases';
import { DuesPage, GstPage, HomePage, ProfitPage, SalesPage } from './pages/Reports';
import { BusinessPage, HistoryPage, PrintingPage, RolesPage, StaffPage, StorePage } from './pages/Settings';
import { SignIn } from './pages/SignIn';
import { NewPasswordPage } from './pages/SignUp';
import { SubscriptionPage } from './pages/Subscription';
import { VouchersPage } from './pages/Vouchers';
import { AccountsPage, JournalsPage } from './pages/Accounts';
import { BankPage } from './pages/Bank';
import { GstReturnsPage, SlowStockPage, SupplierPricesPage } from './pages/Insights';
import { ClaimsPage, CratesPage, TargetsPage } from './pages/FollowUp';
import { RoundsPage, WorkshopPage } from './pages/Services';
import { BooksPage, TallyPage } from './pages/Books';
import { EinvoicesPage } from './pages/Government';
import { GstMatchPage } from './pages/GstMatch';
import { OnlineOrdersPage } from './pages/Online';
import { DeliveriesPage } from './pages/Deliveries';
import { SaleOrdersPage } from './pages/SaleOrders';
import { CommissionPage, SalespeoplePage } from './pages/Salespeople';
import { StylesPage } from './pages/Styles';
import { SerialsPage } from './pages/Serials';
import { MovesPage, StockPage } from './pages/Stock';
import { RepacksPage } from './pages/Repacks';
import { RecipesPage } from './pages/Recipes';
import { ReceiptsPage } from './pages/Receipts';
import { StockRequestsPage } from './pages/StockRequests';
import { ShiftsPage } from './pages/Shifts';
import { EquipmentPage } from './pages/Equipment';
import { CashFlowPage, StockDaysPage } from './pages/MoreReports';
import { StoreProfitPage } from './pages/StoreProfit';
import { TransfersPage } from './pages/Transfers';
import { Dialog, Form, MeContext } from './ui';

interface Tab {
  path: string; label: string; group: string; words?: string; page: (props: { onStores: () => void }) => ReactNode; needs?: string[];
  hidden?: boolean; severalStores?: boolean; onPayroll?: boolean; only?: 'medical' | 'distributor';
}

// Hiding a tab is only a convenience. The server checks the same permissions on every request.
const TABS: Tab[] = [
  { path: 'home', label: 'Today', group: '', page: HomePage, needs: ['reports.sales.view'] },
  { path: 'assistant', label: 'Ask about your shop', group: '', page: AssistantPage, needs: ['reports.assistant.view'] },
  { path: 'counter', label: 'Make bills', group: 'Billing', page: CounterPage, needs: ['billing.counter.edit'] },
  { path: 'bills', label: 'Bills', group: 'Billing', page: BillsPage, needs: ['billing.bills.view', 'billing.counter.edit'] },
  { path: 'sale-orders', label: 'Quotations and orders', group: 'Billing', words: 'estimate booking', page: SaleOrdersPage, needs: ['billing.orders.view'] },
  { path: 'deliveries', label: 'Home deliveries', group: 'Billing', page: DeliveriesPage, needs: ['billing.deliveries.view'] },
  { path: 'online-orders', label: 'Online orders', group: 'Billing', page: OnlineOrdersPage, needs: ['billing.online.view'] },
  { path: 'returns', label: 'Returns and notes', group: 'Billing', words: 'refund credit note', page: ReturnsPage, needs: ['billing.returns.view'] },
  { path: 'vouchers', label: 'Credit and vouchers', group: 'Billing', page: VouchersPage, needs: ['billing.vouchers.view'] },
  { path: 'refills', label: 'Refill reminders', group: 'Billing', words: 'medicine', page: RefillsPage, needs: ['medical.refills.view'], only: 'medical' },
  { path: 'offers', label: 'Offers', group: 'Billing', page: OffersPage, needs: ['billing.offers.view'] },
  { path: 'field', label: 'Take orders', group: 'Distribution', words: 'salesman', page: FieldPage, needs: ['field.orders.edit'], only: 'distributor' },
  { path: 'beats', label: 'Beats and visits', group: 'Distribution', page: BeatsPage, needs: ['field.beats.view'], only: 'distributor' },
  { path: 'collections', label: 'Collections', group: 'Distribution', page: CollectionsPage, needs: ['field.collections.view'], only: 'distributor' },
  { path: 'trips', label: 'Loading sheets', group: 'Distribution', page: TripsPage, needs: ['field.trips.view'], only: 'distributor' },
  { path: 'price-lists', label: 'Price lists', group: 'Distribution', page: PriceListsPage, needs: ['customers.prices.view'], only: 'distributor' },
  { path: 'crates', label: 'Crates and bottles', group: 'Distribution', page: CratesPage, needs: ['field.crates.view'], only: 'distributor' },
  { path: 'workshop', label: 'Repairs and alterations', group: 'Services', page: WorkshopPage, needs: ['services.workshop.view'] },
  { path: 'rounds', label: 'Daily deliveries', group: 'Services', page: RoundsPage, needs: ['services.rounds.view'] },
  { path: 'items', label: 'Items', group: 'Goods', words: 'products price MRP import', page: ItemsPage, needs: ['items.list.view'] },
  { path: 'styles', label: 'Sizes and colours', group: 'Goods', page: StylesPage, needs: ['items.list.view'] },
  { path: 'labels', label: 'Barcode labels', group: 'Goods', words: 'sticker print', page: LabelsPage, needs: ['items.list.view'] },
  { path: 'stock', label: 'Stock on hand', group: 'Goods', words: 'inventory', page: StockPage, needs: ['stock.levels.view'] },
  { path: 'moves', label: 'Stock movements', group: 'Goods', words: 'adjust damage wastage', page: MovesPage, needs: ['stock.adjustments.view'] },
  { path: 'repacks', label: 'Repacking', group: 'Goods', page: RepacksPage, needs: ['stock.adjustments.view'] },
  { path: 'recipes', label: 'Kits and recipes', group: 'Goods', page: RecipesPage, needs: ['items.list.edit', 'stock.adjustments.view'] },
  { path: 'counts', label: 'Stock counts', group: 'Goods', page: CountsPage, needs: ['stock.counts.view'] },
  { path: 'batches', label: 'Batches and expiry', group: 'Goods', page: BatchesPage, needs: ['stock.batches.view'] },
  { path: 'serials', label: 'Serials and warranty', group: 'Goods', page: SerialsPage, needs: ['stock.serials.view'] },
  { path: 'transfers', label: 'Transfers', group: 'Goods', page: TransfersPage, needs: ['stock.transfers.view'], severalStores: true },
  { path: 'requests', label: 'Requests between stores', group: 'Goods', page: StockRequestsPage, needs: ['stock.transfers.view'], severalStores: true },
  { path: 'orders', label: 'Purchase orders', group: 'Goods', words: 'reorder', page: OrdersPage, needs: ['purchases.orders.view'] },
  { path: 'receipts', label: 'Goods without a bill', group: 'Goods', page: ReceiptsPage, needs: ['purchases.bills.view'] },
  { path: 'purchases', label: 'Purchases', group: 'Goods', page: PurchasesPage, needs: ['purchases.bills.view'] },
  { path: 'claims', label: 'Claims to suppliers', group: 'Goods', page: ClaimsPage, needs: ['purchases.bills.view'] },
  { path: 'new-purchase', label: 'Add supplier bill', group: 'Goods', page: NewPurchasePage, needs: ['purchases.bills.edit'], hidden: true },
  { path: 'customers', label: 'Customers', group: 'People', words: 'udhaar khata dues credit payment', page: () => <PartiesPage key="customer" kind="customer" />, needs: ['customers.list.view'] },
  { path: 'instalments', label: 'Instalments', group: 'People', page: InstalmentsPage, needs: ['customers.instalments.view'] },
  { path: 'cheques', label: 'Cheques', group: 'People', page: ChequesPage, needs: ['customers.payments.edit', 'suppliers.payments.edit'] },
  { path: 'keep-in-touch', label: 'Keep in touch', group: 'People', page: TouchPage, needs: ['customers.touch.view'] },
  { path: 'suppliers', label: 'Suppliers', group: 'People', words: 'dues payment', page: () => <PartiesPage key="supplier" kind="supplier" />, needs: ['suppliers.list.view'] },
  { path: 'attendance', label: 'Attendance', group: 'Payroll', page: AttendancePage, needs: ['staff.attendance.view'] },
  { path: 'advances', label: 'Advances', group: 'Payroll', page: AdvancesPage, needs: ['staff.advances.view'] },
  { path: 'salaries', label: 'Salaries', group: 'Payroll', words: 'payslip wages', page: SalariesPage, needs: ['staff.salaries.view'] },
  { path: 'pay-returns', label: 'PF, ESI and tax returns', group: 'Payroll', page: PayReturnsPage, needs: ['staff.salaries.view'] },
  { path: 'employees', label: 'Employees', group: 'Payroll', page: EmployeesPage, needs: ['staff.employees.view'] },
  { path: 'my-pay', label: 'My pay', group: 'Payroll', page: MyPayPage, onPayroll: true },
  { path: 'expenses', label: 'Expenses', group: 'Money', words: 'rent TDS spending', page: ExpensesPage, needs: ['money.expenses.view'] },
  { path: 'shifts', label: 'Shifts', group: 'Money', page: ShiftsPage, needs: ['billing.counter.edit', 'money.closing.view'] },
  { path: 'closing', label: 'Cash closing', group: 'Money', words: 'drawer till', page: ClosingPage, needs: ['money.closing.view'] },
  { path: 'daybook', label: 'Day book', group: 'Money', page: DaybookPage, needs: ['money.daybook.view'] },
  { path: 'accounts', label: 'Accounts', group: 'Money', words: 'ledger trial balance', page: AccountsPage, needs: ['money.accounts.view'] },
  { path: 'journals', label: 'Journal entries', group: 'Money', page: JournalsPage, needs: ['money.accounts.view'] },
  { path: 'equipment', label: 'Equipment', group: 'Money', words: 'assets depreciation', page: EquipmentPage, needs: ['money.accounts.view'] },
  { path: 'bank', label: 'Bank matching', group: 'Money', words: 'statement reconcile', page: BankPage, needs: ['money.bank.view'] },
  { path: 'sales', label: 'Sales', group: 'Reports', page: SalesPage, needs: ['reports.sales.view'] },
  { path: 'dues', label: 'Dues by age', group: 'Reports', words: 'udhaar ageing', page: DuesPage, needs: ['reports.dues.view'] },
  { path: 'register', label: 'Medicine register', group: 'Reports', words: 'H1 schedule', page: MedicineRegisterPage, needs: ['medical.register.view'], only: 'medical' },
  { path: 'profit', label: 'Gross profit', group: 'Reports', page: ProfitPage, needs: ['reports.profit.view'] },
  { path: 'books', label: 'Profit and balance', group: 'Reports', words: 'balance sheet loss', page: BooksPage, needs: ['reports.books.view'] },
  { path: 'store-profit', label: 'Profit by store', group: 'Reports', page: StoreProfitPage, needs: ['reports.books.view'], severalStores: true },
  { path: 'cash-flow', label: 'Money in and out', group: 'Reports', page: CashFlowPage, needs: ['reports.books.view'] },
  { path: 'stock-days', label: 'Stock on a day', group: 'Reports', page: StockDaysPage, needs: ['stock.adjustments.view'] },
  { path: 'slow-stock', label: 'Slow stock', group: 'Reports', words: 'dead', page: SlowStockPage, needs: ['stock.adjustments.view'] },
  { path: 'supplier-prices', label: 'Supplier prices', group: 'Reports', page: SupplierPricesPage, needs: ['items.cost.view'] },
  { path: 'tally', label: 'Tally export', group: 'Reports', words: 'accountant', page: TallyPage, needs: ['reports.tally.view'] },
  { path: 'gst', label: 'GST summary', group: 'Reports', words: 'tax HSN', page: GstPage, needs: ['reports.gst.view'] },
  { path: 'gst-returns', label: 'GST returns', group: 'Reports', words: 'GSTR-1 GSTR-3B GSTR-9 CMP-08', page: GstReturnsPage, needs: ['reports.gst.view'] },
  { path: 'gst-match', label: 'Match with GST portal', group: 'Reports', words: 'GSTR-2B ITC', page: GstMatchPage, needs: ['purchases.gst.view'] },
  { path: 'einvoices', label: 'E-invoices', group: 'Reports', page: EinvoicesPage, needs: ['billing.einvoices.view'] },
  { path: 'cashiers', label: 'Compare cashiers', group: 'Reports', words: 'theft fraud discounts returns', page: CashiersPage, needs: ['reports.sales.view'] },
  { path: 'commission', label: 'Commission', group: 'Reports', page: CommissionPage, needs: ['reports.commission.view'] },
  { path: 'targets', label: 'Sales targets', group: 'Reports', page: TargetsPage, needs: ['reports.commission.view'] },
  { path: 'admin', label: 'Overview', group: 'Admin', page: AdminPage, needs: ['subscription.plan.view', 'staff.people.edit'] },
  { path: 'business', label: 'Business details', group: 'Admin', words: 'GSTIN shop scheme', page: BusinessPage, needs: ['business.details.view'] },
  { path: 'connections', label: 'Connections', group: 'Admin', words: 'WhatsApp Razorpay SMS', page: ConnectionsPage, needs: ['business.connections.view'] },
  { path: 'store', label: 'Stores', group: 'Admin', words: 'branch', page: StorePage, needs: ['stores.list.view'] },
  { path: 'move-in', label: 'Move from other software', group: 'Admin', words: 'import Tally Vyapar Marg Busy Excel opening balance', page: MoveInPage, needs: ['items.list.edit'] },
  { path: 'staff', label: 'Staff', group: 'Admin', words: 'users cashier login', page: StaffPage, needs: ['staff.people.view'] },
  { path: 'roles', label: 'Roles and permissions', group: 'Admin', page: () => <RolesPage />, needs: ['staff.roles.view'] },
  { path: 'salespeople', label: 'Salespeople', group: 'Admin', page: SalespeoplePage, needs: ['staff.salespeople.view'] },
  { path: 'sign-ins', label: 'Sign-ins and devices', group: 'Admin', words: 'devices log out', page: SignInsPage, needs: ['staff.signins.view'] },
  { path: 'history', label: 'Change history', group: 'Admin', page: HistoryPage, needs: ['history.changes.view'] },
  { path: 'subscription', label: 'Subscription', group: 'Admin', page: ({ onStores }) => <SubscriptionPage onPaid={onStores} />, needs: ['subscription.plan.view'] },
  { path: 'data-privacy', label: 'Privacy', group: 'Privacy', page: PrivacyPage, needs: ['privacy.notice.view'] },
  { path: 'data-requests', label: 'People’s requests', group: 'Privacy', page: RequestsPage, needs: ['privacy.requests.view'] },
  { path: 'breaches', label: 'Data breaches', group: 'Privacy', page: ShopBreachesPage, needs: ['privacy.breaches.view'] },
  { path: 'opened', label: 'Who opened data', group: 'Privacy', page: OpenedPage, needs: ['privacy.access.view'] },
  { path: 'printing', label: 'Printing', group: 'Settings', words: 'printer scale drawer', page: PrintingPage },
  { path: 'account', label: 'My account', group: 'Settings', page: AccountPage },
  { path: 'help', label: 'Help', group: 'Settings', page: HelpPage },
];

const here = () => location.hash.replace(/^#\/?/, '').split('?')[0];

export function App() {
  const [me, setMe] = useState<Me | null>();
  const [chosen, setChosen] = useState<string | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    onSignedOut(() => { setMe(null); void forget('me'); });
    // Back from paying at Razorpay. The page asks the server whether the money came.
    if (new URLSearchParams(location.search).has('paid')) history.replaceState(null, '', '/#/subscription?paid');
    void start();
    // A counter can stay open for weeks, and has to notice announcements and the plan's end.
    const timer = setInterval(() => void get<Me>('me').then((fresh) => { setMe(fresh); return write('me', fresh); }, () => {}), 30 * 60_000);
    return () => clearInterval(timer);
  }, []);

  async function open(signedIn: Me) {
    // Someone limited to a store needs no choice: the server knows it.
    const saved = signedIn.store_id ? null : await read<string>(`store:${signedIn.business_id}`);
    const store = signedIn.stores.some((one) => one.id === saved) ? saved! : null;
    chooseStore(store);
    setChosen(store);
    setMe(signedIn);
  }

  async function start() {
    chooseStore(null);
    try {
      const signedIn = await get<Me>('me');
      await write('me', signedIn);
      await open(signedIn);
    } catch (problem) {
      if (problem instanceof Offline) {
        const saved = await read<Me>('me'); // Someone was signed in here, so billing can go on.
        if (saved) return open(saved);
      }
      if (!(problem instanceof ApiError && problem.status === 401)) setError((problem as Error).message);
      setMe(null);
    }
  }

  if (me === undefined) return null;
  if (!me) return <SignIn problem={error} onDone={() => { setError(''); void start(); }} />;
  if (me.new_password_due) return <NewPasswordPage me={me} onDone={() => void start()} />;
  const only = me.store_id ?? (me.stores.length === 1 ? me.stores[0].id : chosen);
  const store = me.stores.find((one) => one.id === only) ?? null;
  const choose = (id: string | null) => {
    chooseStore(id);
    setChosen(id);
    void write(`store:${me.business_id}`, id);
  };
  return (
    <MeContext.Provider key={me.id} value={{ me, store }}>
      <Shell me={me} store={store} onStore={choose} onStores={() => void start()} onOut={() => {
        // Customers' names and phones do not stay on a device that nobody is signed in to. Unsent work does.
        for (const key of ['me', `data:${me.business_id}`, `field:${me.business_id}/${me.id}`]) void forget(key);
        setMe(null);
      }} />
    </MeContext.Provider>
  );
}

function Notices({ me }: { me: Me }) {
  const { state, trial, ends_on, last_grace_day, days_left, support_phone, support_email } = me.subscription;
  // Bills made here before the end still go to the server, though "Make bills" is gone.
  useEffect(() => { if (state === 'ended') void sendBills(me).catch(() => {}); }, [me, state]);
  const what = trial ? 'free trial' : 'subscription';
  const contact = [support_phone, support_email].filter(Boolean).join(' or ');
  const renew = me.permissions.includes('subscription.plan.edit')
    ? <a href="#/subscription">{trial ? 'Choose a plan' : 'Renew it'}</a> : 'Ask the owner to renew it.';
  return <>
    {state === 'ended' && <div className="warning" role="status"><b>The {what} ended on {day(ends_on!)}.</b> You can see and save everything, but not change it.{' '}
      {renew}{contact && <> Questions? {contact}</>}</div>}
    {state === 'grace' && <div className="warning" role="status"><b>The {what} ended on {day(ends_on!)}.</b> Everything still works until {day(last_grace_day!)}. {renew}</div>}
    {state === 'active' && days_left! <= 7 && me.permissions.includes('subscription.plan.view') && (
      <div className="bar" role="status"><span>The {what} ends {days_left === 1 ? 'today' : `on ${day(ends_on!)}`}.</span> {renew}</div>)}
    {me.privacy?.terms && <div className="bar" role="status"><span>Please read and accept the terms on personal data.</span> <a href="#/data-privacy">Open</a></div>}
    {Boolean(me.privacy?.breaches) && <div className="warning" role="status"><b>{me.privacy!.breaches === 1 ? 'A data breach is' : `${me.privacy!.breaches} data breaches are`} open.</b> The Board and the people affected have to know without delay. <a href="#/breaches">Open</a></div>}
    {me.notices.map((one) => <div key={one.id} className="bar" role="status">{one.text}</div>)}
  </>;
}

function Shell({ me, store, onStore, onStores, onOut }: {
  me: Me; store: StoreName | null; onStore: (id: string | null) => void; onStores: () => void; onOut: () => void;
}) {
  const tabs = TABS.filter((tab) => (!tab.needs || tab.needs.some((one) => me.permissions.includes(one)))
    && (!tab.severalStores || me.stores.length > 1) && (!tab.onPayroll || me.on_payroll) && (!tab.only || me[tab.only]));
  const [path, setPath] = useState(here);
  const [menu, setMenu] = useState(false);
  const [leaving, setLeaving] = useState<number>();
  const [field, setField] = useState(0);
  useEffect(() => {
    const move = () => { setPath(here()); setMenu(false); window.scrollTo(0, 0); };
    window.addEventListener('hashchange', move);
    return () => window.removeEventListener('hashchange', move);
  }, []);
  const tab = tabs.find((one) => one.path === path) ?? tabs[0];
  useEffect(() => { void renewAlerts(me.id).catch(() => {}); }, [me.id]);
  useEffect(() => { document.title = `${tab.label} · ${me.business}`; }, [tab, me.business]);
  const Current = tab.page;
  return (
    <div className="shell">
      <button className="menu-button" aria-expanded={menu} onClick={() => setMenu(!menu)}>☰ {tab.label}</button>
      <nav className={menu ? 'open' : ''}>
        <div className="brand">{me.business}</div>
        {me.stores.length > 1 && (me.store_id ? <div className="store">{store?.name}</div> : (
          <select className="store" aria-label="Store" value={store?.id ?? ''} onChange={(event) => onStore(event.target.value || null)}>
            <option value="">All stores</option>
            {me.stores.map((one) => <option key={one.id} value={one.id}>{one.name}</option>)}
          </select>
        ))}
        <Menu tabs={tabs} path={tab.path} person={me.id} />
        <div className="who"><b>{me.name}</b><small>{me.role}</small>
          <button onClick={() => void Promise.all([unsent(me.business_id), queued(me)]).then(([bills, orders]) => { setField(orders.length); setLeaving(bills.length); })}>Sign out</button></div>
      </nav>
      <main><Notices me={me} /><Current key={`${tab.path} ${store?.id}`} onStores={onStores} /></main>
      {leaving !== undefined && (
        <Dialog title="Sign out?" onClose={() => setLeaving(undefined)}>
          <Form label="Sign out" onCancel={() => setLeaving(undefined)} save={async () => { await stopAlerts().catch(() => {}); await post('logout'); onOut(); }}>
            {leaving > 0 && <div className="warning"><b>{leaving} {leaving === 1 ? 'bill has' : 'bills have'} not reached the server.</b> They stay on
              this device, and are sent when someone from this shop opens “Make bills” here again. Do not clear this browser's data.</div>}
            {field > 0 && <div className="warning"><b>{field} of your orders, visits or collections {field === 1 ? 'has' : 'have'} not reached the server.</b> They stay on
              this device, and are sent when you open “Take orders” here again.</div>}
            <p>You need the internet to sign in again.</p>
          </Form>
        </Dialog>
      )}
    </div>
  );
}
