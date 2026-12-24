import { StrictMode, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { App } from './App';
import { ServiceNoticePage, ShopNoticePage, TermsPage } from './pages/Notice';
import { ShopPage } from './pages/Online';
import { Safe, watchForProblems } from './problems';
import './style.css';

/** These pages need no sign-in: a shop's page for its customers, the privacy notices and the terms. */
function open(hash: string) {
  const [, page, code] = /^#\/(shop|privacy|terms)(?:\/([\w-]+))?$/.exec(hash.split('?')[0]) ?? [];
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
createRoot(document.getElementById('root')!).render(<StrictMode><Safe><Root /></Safe></StrictMode>);
if (import.meta.env.PROD && 'serviceWorker' in navigator) void navigator.serviceWorker.register('/sw.js');
