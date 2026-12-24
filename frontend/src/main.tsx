import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { App } from './App';
import { ShopPage } from './pages/Online';
import { Safe, watchForProblems } from './problems';
import './style.css';

// The shop's page for its customers needs no sign-in.
const shop = /^#\/shop\/([\w-]+)/.exec(location.hash)?.[1];
watchForProblems();
createRoot(document.getElementById('root')!).render(<StrictMode><Safe>{shop ? <ShopPage code={shop} /> : <App />}</Safe></StrictMode>);
if (import.meta.env.PROD && 'serviceWorker' in navigator) void navigator.serviceWorker.register('/sw.js');
