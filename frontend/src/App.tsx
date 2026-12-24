import { useEffect, useState, type ReactNode } from 'react';
import { ApiError, chooseStore, get, Offline, onSignedOut, post, type Me, type StoreName } from './api';
import { forget, queued, read, unsent, write } from './device';
import { BatchesPage } from './pages/Batches';
import { BillsPage, ReturnsPage } from './pages/Bills';
import { CounterPage } from './pages/Counter';
import { CountsPage } from './pages/Counts';
import { ItemsPage } from './pages/Items';
import { LabelsPage } from './pages/Labels';
import { ClosingPage, DaybookPage, ExpensesPage } from './pages/Money';
import { PartiesPage } from './pages/Parties';
import { MedicineRegisterPage, RefillsPage } from './pages/Medical';
import { BeatsPage, CollectionsPage, FieldPage } from './pages/Field';
import { PriceListsPage } from './pages/PriceLists';
import { TripsPage } from './pages/Trips';
import { OffersPage } from './pages/Offers';
import { OrdersPage } from './pages/Orders';
import { NewPurchasePage, PurchasesPage } from './pages/Purchases';
import { DuesPage, GstPage, HomePage, ProfitPage, SalesPage } from './pages/Reports';
import { BusinessPage, HistoryPage, PasswordPage, PrintingPage, RolesPage, StaffPage, StorePage } from './pages/Settings';
import { VouchersPage } from './pages/Vouchers';
import { AccountsPage, JournalsPage } from './pages/Accounts';
import { BankPage } from './pages/Bank';
import { BooksPage, TallyPage } from './pages/Books';
import { EinvoicesPage } from './pages/Government';
import { OnlineOrdersPage } from './pages/Online';
import { DeliveriesPage } from './pages/Deliveries';
import { SaleOrdersPage } from './pages/SaleOrders';
import { CommissionPage, SalespeoplePage } from './pages/Salespeople';
import { StylesPage } from './pages/Styles';
import { SerialsPage } from './pages/Serials';
import { MovesPage, StockPage } from './pages/Stock';
import { TransfersPage } from './pages/Transfers';
import { Dialog, Form, MeContext, Text } from './ui';

interface Tab { path: string; label: string; group: string; page: (props: { onStores: () => void }) => ReactNode; needs?: string[]; hidden?: boolean; severalStores?: boolean; only?: 'medical' | 'distributor' }

// Hiding a tab is only a convenience. The server checks the same permissions on every request.
const TABS: Tab[] = [
  { path: 'home', label: 'Today', group: '', page: HomePage, needs: ['reports.sales.view'] },
  { path: 'counter', label: 'Make bills', group: 'Billing', page: CounterPage, needs: ['billing.counter.edit'] },
  { path: 'bills', label: 'Bills', group: 'Billing', page: BillsPage, needs: ['billing.bills.view', 'billing.counter.edit'] },
  { path: 'sale-orders', label: 'Quotations and orders', group: 'Billing', page: SaleOrdersPage, needs: ['billing.orders.view'] },
  { path: 'deliveries', label: 'Home deliveries', group: 'Billing', page: DeliveriesPage, needs: ['billing.deliveries.view'] },
  { path: 'online-orders', label: 'Online orders', group: 'Billing', page: OnlineOrdersPage, needs: ['billing.online.view'] },
  { path: 'returns', label: 'Returns and notes', group: 'Billing', page: ReturnsPage, needs: ['billing.returns.view'] },
  { path: 'vouchers', label: 'Credit and vouchers', group: 'Billing', page: VouchersPage, needs: ['billing.vouchers.view'] },
  { path: 'refills', label: 'Refill reminders', group: 'Billing', page: RefillsPage, needs: ['medical.refills.view'], only: 'medical' },
  { path: 'offers', label: 'Offers', group: 'Billing', page: OffersPage, needs: ['billing.offers.view'] },
  { path: 'field', label: 'Take orders', group: 'Distribution', page: FieldPage, needs: ['field.orders.edit'], only: 'distributor' },
  { path: 'beats', label: 'Beats and visits', group: 'Distribution', page: BeatsPage, needs: ['field.beats.view'], only: 'distributor' },
  { path: 'collections', label: 'Collections', group: 'Distribution', page: CollectionsPage, needs: ['field.collections.view'], only: 'distributor' },
  { path: 'trips', label: 'Loading sheets', group: 'Distribution', page: TripsPage, needs: ['field.trips.view'], only: 'distributor' },
  { path: 'price-lists', label: 'Price lists', group: 'Distribution', page: PriceListsPage, needs: ['customers.prices.view'], only: 'distributor' },
  { path: 'items', label: 'Items', group: 'Goods', page: ItemsPage, needs: ['items.list.view'] },
  { path: 'styles', label: 'Sizes and colours', group: 'Goods', page: StylesPage, needs: ['items.list.view'] },
  { path: 'labels', label: 'Barcode labels', group: 'Goods', page: LabelsPage, needs: ['items.list.view'] },
  { path: 'stock', label: 'Stock on hand', group: 'Goods', page: StockPage, needs: ['stock.levels.view'] },
  { path: 'moves', label: 'Stock movements', group: 'Goods', page: MovesPage, needs: ['stock.adjustments.view'] },
  { path: 'counts', label: 'Stock counts', group: 'Goods', page: CountsPage, needs: ['stock.counts.view'] },
  { path: 'batches', label: 'Batches and expiry', group: 'Goods', page: BatchesPage, needs: ['stock.batches.view'] },
  { path: 'serials', label: 'Serials and warranty', group: 'Goods', page: SerialsPage, needs: ['stock.serials.view'] },
  { path: 'transfers', label: 'Transfers', group: 'Goods', page: TransfersPage, needs: ['stock.transfers.view'], severalStores: true },
  { path: 'orders', label: 'Purchase orders', group: 'Goods', page: OrdersPage, needs: ['purchases.orders.view'] },
  { path: 'purchases', label: 'Purchases', group: 'Goods', page: PurchasesPage, needs: ['purchases.bills.view'] },
  { path: 'new-purchase', label: 'Add supplier bill', group: 'Goods', page: NewPurchasePage, needs: ['purchases.bills.edit'], hidden: true },
  { path: 'customers', label: 'Customers', group: 'People', page: () => <PartiesPage key="customer" kind="customer" />, needs: ['customers.list.view'] },
  { path: 'suppliers', label: 'Suppliers', group: 'People', page: () => <PartiesPage key="supplier" kind="supplier" />, needs: ['suppliers.list.view'] },
  { path: 'expenses', label: 'Expenses', group: 'Money', page: ExpensesPage, needs: ['money.expenses.view'] },
  { path: 'closing', label: 'Cash closing', group: 'Money', page: ClosingPage, needs: ['money.closing.view'] },
  { path: 'daybook', label: 'Day book', group: 'Money', page: DaybookPage, needs: ['money.daybook.view'] },
  { path: 'accounts', label: 'Accounts', group: 'Money', page: AccountsPage, needs: ['money.accounts.view'] },
  { path: 'journals', label: 'Journal entries', group: 'Money', page: JournalsPage, needs: ['money.accounts.view'] },
  { path: 'bank', label: 'Bank matching', group: 'Money', page: BankPage, needs: ['money.bank.view'] },
  { path: 'sales', label: 'Sales', group: 'Reports', page: SalesPage, needs: ['reports.sales.view'] },
  { path: 'dues', label: 'Dues by age', group: 'Reports', page: DuesPage, needs: ['reports.dues.view'] },
  { path: 'register', label: 'Medicine register', group: 'Reports', page: MedicineRegisterPage, needs: ['medical.register.view'], only: 'medical' },
  { path: 'profit', label: 'Gross profit', group: 'Reports', page: ProfitPage, needs: ['reports.profit.view'] },
  { path: 'books', label: 'Profit and balance', group: 'Reports', page: BooksPage, needs: ['reports.books.view'] },
  { path: 'tally', label: 'Tally export', group: 'Reports', page: TallyPage, needs: ['reports.tally.view'] },
  { path: 'gst', label: 'GST summary', group: 'Reports', page: GstPage, needs: ['reports.gst.view'] },
  { path: 'einvoices', label: 'E-invoices', group: 'Reports', page: EinvoicesPage, needs: ['billing.einvoices.view'] },
  { path: 'commission', label: 'Commission', group: 'Reports', page: CommissionPage, needs: ['reports.commission.view'] },
  { path: 'business', label: 'Business details', group: 'Settings', page: BusinessPage, needs: ['business.details.view'] },
  { path: 'store', label: 'Stores', group: 'Settings', page: StorePage, needs: ['stores.list.view'] },
  { path: 'staff', label: 'Staff', group: 'Settings', page: StaffPage, needs: ['staff.people.view'] },
  { path: 'salespeople', label: 'Salespeople', group: 'Settings', page: SalespeoplePage, needs: ['staff.salespeople.view'] },
  { path: 'roles', label: 'Roles and permissions', group: 'Settings', page: RolesPage, needs: ['staff.roles.view'] },
  { path: 'history', label: 'Change history', group: 'Settings', page: HistoryPage, needs: ['history.changes.view'] },
  { path: 'printing', label: 'Printing', group: 'Settings', page: PrintingPage },
  { path: 'account', label: 'My account', group: 'Settings', page: PasswordPage },
];

const here = () => location.hash.replace(/^#\/?/, '').split('?')[0];

export function App() {
  const [me, setMe] = useState<Me | null>();
  const [chosen, setChosen] = useState<string | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    onSignedOut(() => { setMe(null); void forget('me'); });
    void start();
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
  const only = me.store_id ?? (me.stores.length === 1 ? me.stores[0].id : chosen);
  const store = me.stores.find((one) => one.id === only) ?? null;
  const choose = (id: string | null) => {
    chooseStore(id);
    setChosen(id);
    void write(`store:${me.business_id}`, id);
  };
  return (
    <MeContext.Provider key={me.id} value={{ me, store }}>
      <Shell me={me} store={store} onStore={choose} onStores={() => void start()} onOut={() => { void forget('me'); setMe(null); }} />
    </MeContext.Provider>
  );
}

function SignIn({ onDone, problem }: { onDone: () => void; problem: string }) {
  const [shop, setShop] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  useEffect(() => { void read<string>('shop').then((saved) => saved && setShop((typed) => typed || saved)); }, []);
  return (
    <main className="sign-in">
      <div className="card">
        <h1><img src="/icon.svg" alt="" /> RetailersWish</h1>
        <Form label="Sign in" save={async () => {
          await post('login', { shop_code: shop, username, password });
          await write('shop', shop.trim().toLowerCase());
          onDone();
        }}>
          <Text label="Shop code" value={shop} onChange={setShop} required autoComplete="organization" autoCapitalize="none" />
          <Text label="Username" value={username} onChange={setUsername} required autoComplete="username" autoCapitalize="none" />
          <Text label="Password" type="password" value={password} onChange={setPassword} required autoComplete="current-password" />
          {problem && <p className="problem">{problem}</p>}
        </Form>
      </div>
    </main>
  );
}

function Shell({ me, store, onStore, onStores, onOut }: {
  me: Me; store: StoreName | null; onStore: (id: string | null) => void; onStores: () => void; onOut: () => void;
}) {
  const tabs = TABS.filter((tab) => (!tab.needs || tab.needs.some((one) => me.permissions.includes(one)))
    && (!tab.severalStores || me.stores.length > 1) && (!tab.only || me[tab.only]));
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
  useEffect(() => { document.title = `${tab.label} · ${me.business}`; }, [tab, me.business]);
  const groups = [...new Set(tabs.map((one) => one.group))];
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
        {groups.map((group) => (
          <div key={group} className="group">
            {group && <h2>{group}</h2>}
            {tabs.filter((one) => one.group === group && !one.hidden).map((one) => (
              <a key={one.path} href={`#/${one.path}`} aria-current={one === tab ? 'page' : undefined}>{one.label}</a>
            ))}
          </div>
        ))}
        <div className="who"><b>{me.name}</b><small>{me.role}</small>
          <button onClick={() => void Promise.all([unsent(me.business_id), queued(me)]).then(([bills, orders]) => { setField(orders.length); setLeaving(bills.length); })}>Sign out</button></div>
      </nav>
      <main><Current key={`${tab.path} ${store?.id}`} onStores={onStores} /></main>
      {leaving !== undefined && (
        <Dialog title="Sign out?" onClose={() => setLeaving(undefined)}>
          <Form label="Sign out" onCancel={() => setLeaving(undefined)} save={async () => { await post('logout'); onOut(); }}>
            {leaving > 0 && <div className="warning"><b>{leaving} {leaving === 1 ? 'bill has' : 'bills have'} not reached the server.</b> They stay on
              this device, and are sent when someone from this shop opens “Make bills” here again. Do not clear this browser's data.</div>}
            {field > 0 && <div className="warning"><b>{field} of your orders, visits or collections {field === 1 ? 'has' : 'have'} not reached the server.</b> They stay on
              this device, and are sent when you open “Take orders” here again.</div>}
            <p>You need the internet and your password to sign in again.</p>
          </Form>
        </Dialog>
      )}
    </div>
  );
}
