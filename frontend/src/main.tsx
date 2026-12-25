import { StrictMode, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { App } from './App';
import { ServiceNoticePage, ShopNoticePage, TermsPage } from './pages/Notice';
import { BillPage } from './pages/BillLink';
import { StatementPage } from './pages/StatementLink';
import { CustomerScreen } from './pages/CustomerScreen';
import { FollowPage, ShopPage } from './pages/Online';
import { Safe, watchForProblems } from './problems';
import './fonts';
import { startLanguage } from './language';
import './style.css';

/** These pages need no sign-in: a shop's page for its customers, their orders and bills, the privacy notices and the terms. */
function open(hash: string) {
  const [, page, code] = /^#\/(shop|privacy|terms)(?:\/([\w-]+))?$/.exec(hash.split('?')[0]) ?? [];
  if (hash === '#/customer-screen') return <CustomerScreen />;
  const [, bill] = /^#\/bill\/([\w-]+)$/.exec(hash.split('?')[0]) ?? [];
  if (bill) return <BillPage key={bill} token={bill} />;
  const [, statement] = /^#\/statement\/([\w-]+)$/.exec(hash.split('?')[0]) ?? [];
  if (statement) return <StatementPage key={statement} token={statement} />;
  const [, shop, order] = /^#\/order\/([\w-]+)\/([\w-]+)$/.exec(hash.split('?')[0]) ?? [];
  if (order) return <FollowPage key={order} code={shop} id={order} />;
  if (page === 'shop' && code) return <ShopPage key={code} code={code} />;
  if (page === 'privacy') return code ? <ShopNoticePage key={code} code={code} /> : <ServiceNoticePage />;
  return page === 'terms' && !code ? <TermsPage /> : null;
}

function Root() {
  const [hash, setHash] = useState(location.hash);
  useEffect(() => {
    const move = () => { setHash(location.hash); if (open(location.hash)) window.scrollTo(0, 0); };
    window.addEventListener('hashchange', move);
    return () => window.removeEventListener('hashchange', move);
  }, []);
  return open(hash) ?? <App />;
}

watchForProblems();
void startLanguage();
createRoot(document.getElementById('root')!).render(<StrictMode><Safe><Root /></Safe></StrictMode>);
if (import.meta.env.PROD && 'serviceWorker' in navigator) void navigator.serviceWorker.register('/sw.js');
