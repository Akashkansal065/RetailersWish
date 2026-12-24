import { useEffect, useState, type ReactNode } from 'react';
import { ApiError, get, Offline, onSignedOut, post, type Me } from './api';
import { forget, read, unsent, write } from './device';
import { BillsPage, ReturnsPage } from './pages/Bills';
import { CounterPage } from './pages/Counter';
import { ItemsPage } from './pages/Items';
import { LabelsPage } from './pages/Labels';
import { ClosingPage, DaybookPage, ExpensesPage } from './pages/Money';
import { PartiesPage } from './pages/Parties';
import { NewPurchasePage, PurchasesPage } from './pages/Purchases';
import { GstPage, HomePage, ProfitPage, SalesPage } from './pages/Reports';
import { BusinessPage, HistoryPage, PasswordPage, PrintingPage, RolesPage, StaffPage, StorePage } from './pages/Settings';
import { MovesPage, StockPage } from './pages/Stock';
import { Dialog, Form, MeContext, Text } from './ui';

interface Tab { path: string; label: string; group: string; page: () => ReactNode; needs?: string[]; hidden?: boolean }

// Hiding a tab is only a convenience. The server checks the same permissions on every request.
const TABS: Tab[] = [
  { path: 'home', label: 'Today', group: '', page: HomePage, needs: ['reports.sales.view'] },
  { path: 'counter', label: 'Make bills', group: 'Billing', page: CounterPage, needs: ['billing.counter.edit'] },
  { path: 'bills', label: 'Bills', group: 'Billing', page: BillsPage, needs: ['billing.bills.view', 'billing.counter.edit'] },
  { path: 'returns', label: 'Returns', group: 'Billing', page: ReturnsPage, needs: ['billing.returns.view'] },
  { path: 'items', label: 'Items', group: 'Goods', page: ItemsPage, needs: ['items.list.view'] },
  { path: 'labels', label: 'Barcode labels', group: 'Goods', page: LabelsPage, needs: ['items.list.view'] },
  { path: 'stock', label: 'Stock on hand', group: 'Goods', page: StockPage, needs: ['stock.levels.view'] },
  { path: 'moves', label: 'Stock movements', group: 'Goods', page: MovesPage, needs: ['stock.adjustments.view'] },
  { path: 'purchases', label: 'Purchases', group: 'Goods', page: PurchasesPage, needs: ['purchases.bills.view'] },
  { path: 'new-purchase', label: 'Add supplier bill', group: 'Goods', page: NewPurchasePage, needs: ['purchases.bills.edit'], hidden: true },
  { path: 'customers', label: 'Customers', group: 'People', page: () => <PartiesPage key="customer" kind="customer" />, needs: ['customers.list.view'] },
  { path: 'suppliers', label: 'Suppliers', group: 'People', page: () => <PartiesPage key="supplier" kind="supplier" />, needs: ['suppliers.list.view'] },
  { path: 'expenses', label: 'Expenses', group: 'Money', page: ExpensesPage, needs: ['money.expenses.view'] },
  { path: 'closing', label: 'Cash closing', group: 'Money', page: ClosingPage, needs: ['money.closing.view'] },
  { path: 'daybook', label: 'Day book', group: 'Money', page: DaybookPage, needs: ['money.daybook.view'] },
  { path: 'sales', label: 'Sales', group: 'Reports', page: SalesPage, needs: ['reports.sales.view'] },
  { path: 'profit', label: 'Gross profit', group: 'Reports', page: ProfitPage, needs: ['reports.profit.view'] },
  { path: 'gst', label: 'GST summary', group: 'Reports', page: GstPage, needs: ['reports.gst.view'] },
  { path: 'business', label: 'Business details', group: 'Settings', page: BusinessPage, needs: ['business.details.view'] },
  { path: 'store', label: 'Store', group: 'Settings', page: StorePage, needs: ['stores.list.view'] },
  { path: 'staff', label: 'Staff', group: 'Settings', page: StaffPage, needs: ['staff.people.view'] },
  { path: 'roles', label: 'Roles and permissions', group: 'Settings', page: RolesPage, needs: ['staff.roles.view'] },
  { path: 'history', label: 'Change history', group: 'Settings', page: HistoryPage, needs: ['history.changes.view'] },
  { path: 'printing', label: 'Printing', group: 'Settings', page: PrintingPage },
  { path: 'account', label: 'My account', group: 'Settings', page: PasswordPage },
];

const here = () => location.hash.replace(/^#\/?/, '').split('?')[0];

export function App() {
  const [me, setMe] = useState<Me | null>();
  const [error, setError] = useState('');

  useEffect(() => {
    onSignedOut(() => { setMe(null); void forget('me'); });
    void start();
  }, []);

  async function start() {
    try {
      const signedIn = await get<Me>('me');
      await write('me', signedIn);
      setMe(signedIn);
    } catch (problem) {
      if (problem instanceof Offline) {
        const saved = await read<Me>('me'); // Someone was signed in here, so billing can go on.
        if (saved) return setMe(saved);
      }
      if (!(problem instanceof ApiError && problem.status === 401)) setError((problem as Error).message);
      setMe(null);
    }
  }

  if (me === undefined) return null;
  if (!me) return <SignIn problem={error} onDone={() => { setError(''); void start(); }} />;
  return <MeContext.Provider key={me.id} value={me}><Shell me={me} onOut={() => { void forget('me'); setMe(null); }} /></MeContext.Provider>;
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

function Shell({ me, onOut }: { me: Me; onOut: () => void }) {
  const tabs = TABS.filter((tab) => !tab.needs || tab.needs.some((one) => me.permissions.includes(one)));
  const [path, setPath] = useState(here);
  const [menu, setMenu] = useState(false);
  const [leaving, setLeaving] = useState<number>();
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
        {groups.map((group) => (
          <div key={group} className="group">
            {group && <h2>{group}</h2>}
            {tabs.filter((one) => one.group === group && !one.hidden).map((one) => (
              <a key={one.path} href={`#/${one.path}`} aria-current={one === tab ? 'page' : undefined}>{one.label}</a>
            ))}
          </div>
        ))}
        <div className="who"><b>{me.name}</b><small>{me.role}</small>
          <button onClick={() => void unsent(me.business_id).then((bills) => setLeaving(bills.length))}>Sign out</button></div>
      </nav>
      <main><Current key={tab.path} /></main>
      {leaving !== undefined && (
        <Dialog title="Sign out?" onClose={() => setLeaving(undefined)}>
          <Form label="Sign out" onCancel={() => setLeaving(undefined)} save={async () => { await post('logout'); onOut(); }}>
            {leaving > 0 && <div className="warning"><b>{leaving} {leaving === 1 ? 'bill has' : 'bills have'} not reached the server.</b> They stay on
              this device, and are sent when someone from this shop opens “Make bills” here again. Do not clear this browser's data.</div>}
            <p>You need the internet and your password to sign in again.</p>
          </Form>
        </Dialog>
      )}
    </div>
  );
}
