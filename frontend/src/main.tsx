import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import App, { AppErrorBoundary } from './App';
import { SessionProvider } from './data/session';
import './styles.css';

createRoot(document.getElementById('root')!).render(<StrictMode><AppErrorBoundary><BrowserRouter><SessionProvider><App /></SessionProvider></BrowserRouter></AppErrorBoundary></StrictMode>);
