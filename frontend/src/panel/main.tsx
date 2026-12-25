import { StrictMode, useEffect, useState, type ReactNode } from 'react';
import { createRoot } from 'react-dom/client';
import { ApiError, get, onSignedOut, post, type Me } from '../api';
import { RolesPage } from '../pages/Settings';
import { Safe } from '../problems';
import { Form, MeContext, Text } from '../ui';
import '../fonts';
import '../style.css';
import { AccountPage, TeamPage } from './Team';
import { AnnouncementsPage, ProblemsPage, QuestionsPage } from './Support';
import { KeysPage, SettingsPage } from './Service';
import { OverviewPage, PeoplePage, ShopsPage, SignInsPage, TeamLogPage } from './Shops';
import { AddonsPage, PaymentsPage, PlansPage } from './Money';
import { ServiceBreachesPage } from './Breaches';
import { ProductsPage } from './Products';
import { ShopPage } from './Shop';

export interface Member { id: string; username: string; name: string; role: string; two_steps: boolean; permissions: string[] }

interface Tab { path: string; label: string; group: string; page: () => ReactNode; needs?: string; hidden?: boolean }
// Hiding a tab is only a convenience. The server checks the same permissions on every request.
const TABS: Tab[] = [
  { path: 'overview', label: 'Overview', group: '', page: OverviewPage, needs: 'shops.list.view' },
  { path: 'shops', label: 'Shops', group: 'Shops', page: ShopsPage, needs: 'shops.list.view' },
  { path: 'shop', label: 'Shop', group: 'Shops', page: ShopPage, needs: 'shops.list.view', hidden: true },
  { path: 'people', label: 'People in the shops', group: 'Shops', page: PeoplePage, needs: 'users.list.view' },
  { path: 'payments', label: 'Payments', group: 'Subscriptions', page: PaymentsPage, needs: 'money.payments.view' },
  { path: 'plans', label: 'Plans and prices', group: 'Subscriptions', page: PlansPage, needs: 'money.plans.view' },
  { path: 'addons', label: 'Add-ons', group: 'Subscriptions', page: AddonsPage, needs: 'money.plans.view' },
  { path: 'questions', label: 'Questions', group: 'Support', page: QuestionsPage, needs: 'support.questions.view' },
  { path: 'problems', label: 'Errors', group: 'Support', page: ProblemsPage, needs: 'support.problems.view' },
  { path: 'announcements', label: 'Announcements', group: 'Support', page: AnnouncementsPage, needs: 'support.announcements.view' },
  { path: 'sign-ins', label: 'Sign-ins', group: 'Logs', page: SignInsPage, needs: 'logs.signins.view' },
  { path: 'log', label: 'What our team did', group: 'Logs', page: TeamLogPage, needs: 'logs.team.view' },
  { path: 'breaches', label: 'Data breaches', group: 'Privacy', page: ServiceBreachesPage, needs: 'privacy.breaches.view' },
  { path: 'products', label: 'Product list', group: 'Service', page: ProductsPage, needs: 'service.products.view' },
  { path: 'keys', label: 'Keys', group: 'Service', page: KeysPage, needs: 'service.keys.view' },
  { path: 'settings', label: 'Settings', group: 'Service', page: SettingsPage, needs: 'service.settings.view' },
  { path: 'team', label: 'Our team', group: 'Team', page: TeamPage, needs: 'team.people.view' },
  { path: 'roles', label: 'Roles and permissions', group: 'Team', page: () => <RolesPage permission="team.roles.edit" />, needs: 'team.roles.view' },
  { path: 'account', label: 'My account', group: 'Team', page: AccountPage },
];
const here = () => location.hash.replace(/^#\/?/, '').split('?')[0];

function Panel() {
  const [me, setMe] = useState<Member | null>();
  const [error, setError] = useState('');
  const start = () => get<Member>('me').then(setMe, (problem) => {
    if (!(problem instanceof ApiError && problem.status === 401)) setError(problem.message);
    setMe(null);
  });
  useEffect(() => { onSignedOut(() => setMe(null)); void start(); }, []);
  if (me === undefined) return null;
  if (!me) return <SignIn problem={error} onDone={() => { setError(''); void start(); }} />;
  // The pages shared with the shops only look at the permissions.
  const shared = { ...me, may_give: me.permissions } as unknown as Me;
  return <MeContext.Provider key={me.id} value={{ me: shared, store: null }}><Shell me={me} onOut={() => setMe(null)} /></MeContext.Provider>;
}

function SignIn({ onDone, problem }: { onDone: () => void; problem: string }) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [code, setCode] = useState<string>();
  return (
    <main className="sign-in"><div className="card">
      <h1><img src="/icon.svg" alt="" /> RetailersWish panel</h1>
      <Form label="Sign in" save={async () => {
        try {
          await post('login', { username, password, code: code ?? '' });
          onDone();
        } catch (reason) {
          if (reason instanceof ApiError && reason.status === 428) return setCode('');
          throw reason;
        }
      }}>
        <Text label="Username" value={username} onChange={setUsername} required autoComplete="username" autoCapitalize="none" />
        <Text label="Password" type="password" value={password} onChange={setPassword} required autoComplete="current-password" />
        {code !== undefined && <Text label="Code from your authenticator app" value={code} onChange={setCode} required autoFocus inputMode="numeric" autoComplete="one-time-code" maxLength={7} />}
        {problem && <p className="problem">{problem}</p>}
      </Form>
    </div></main>
  );
}

function Shell({ me, onOut }: { me: Member; onOut: () => void }) {
  const tabs = TABS.filter((tab) => !tab.needs || me.permissions.includes(tab.needs));
  const [hash, setHash] = useState(location.hash);
  const [menu, setMenu] = useState(false);
  useEffect(() => {
    const move = () => { setHash(location.hash); setMenu(false); window.scrollTo(0, 0); };
    window.addEventListener('hashchange', move);
    return () => window.removeEventListener('hashchange', move);
  }, []);
  const tab = tabs.find((one) => one.path === here()) ?? tabs[0];
  useEffect(() => { document.title = `${tab.label} · RetailersWish panel`; }, [tab]);
  const Current = tab.page;
  return (
    <div className="shell">
      <button className="menu-button" aria-expanded={menu} onClick={() => setMenu(!menu)}>☰ {tab.label}</button>
      <nav className={menu ? 'open' : ''}>
        <div className="brand">RetailersWish panel</div>
        {[...new Set(tabs.map((one) => one.group))].map((group) => (
          <div key={group} className="group">
            {group && <h2>{group}</h2>}
            {tabs.filter((one) => one.group === group && !one.hidden).map((one) => (
              <a key={one.path} href={`#/${one.path}`} aria-current={one === tab || (tab.path === 'shop' && one.path === 'shops') ? 'page' : undefined}>{one.label}</a>
            ))}
          </div>
        ))}
        <div className="who"><b>{me.name}</b><small>{me.role}</small><button onClick={() => void post('logout').finally(onOut)}>Sign out</button></div>
      </nav>
      <main><Current key={tab.path === 'shop' ? hash : tab.path} /></main>
    </div>
  );
}

createRoot(document.getElementById('root')!).render(<StrictMode><Safe><Panel /></Safe></StrictMode>);
