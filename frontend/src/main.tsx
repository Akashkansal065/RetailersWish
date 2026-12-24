import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { App } from './App';
import { ShopPage } from './pages/Online';
import './style.css';

// The shop's page for its customers needs no sign-in.
const shop = /^#\/shop\/([\w-]+)/.exec(location.hash)?.[1];
createRoot(document.getElementById('root')!).render(<StrictMode>{shop ? <ShopPage code={shop} /> : <App />}</StrictMode>);
if (import.meta.env.PROD && 'serviceWorker' in navigator) void navigator.serviceWorker.register('/sw.js');
