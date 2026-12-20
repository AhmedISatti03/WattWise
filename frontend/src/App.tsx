import { useEffect } from 'react';
import type { ReactNode } from 'react';
import { Link, NavLink, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import { Activity, ArrowUpRight, BarChart3, FileText, Leaf, LayoutDashboard, LogOut, Plug, Settings, ShieldCheck } from 'lucide-react';
import { Dashboard } from './pages/Dashboard';
import { BillEntry, BillReview, Bills, Consumption, Devices, Insight } from './pages/Placeholders';
import { HouseholdSettingsPage as SettingsPage } from './pages/HouseholdSettings';
import { EmptyState } from './components/ui';
import { MockApiCheck } from './pages/MockApiCheck';
import { Account } from './pages/Account';
import { useSession } from './data/session';
import { storedDemoEnabled } from './data/api';

const navigation = [
  { path: '/dashboard', label: 'Overview', mobile: 'Home', Icon: LayoutDashboard },
  { path: '/consumption', label: 'Consumption', mobile: 'Usage', Icon: BarChart3 },
  { path: '/bills', label: 'Bills', mobile: 'Bills', Icon: FileText },
  { path: '/devices', label: 'Devices', mobile: 'Devices', Icon: Plug },
];
const titles: Record<string, [string, string]> = {
  '/dashboard': ['A clearer view of your energy.', 'A little understanding goes a long way.'],
  '/consumption': ['Follow the flow.', 'Household usage and the appliances within it.'],
  '/bills': ['Your bills, in one place.', 'Historical records with a clearer context.'],
  '/bills/new': ['Start with your bill.', 'A foundation for upload and manual entry.'],
  '/bills/review': ['Check before you confirm.', 'Keep historical records accurate.'],
  '/devices': ['Stay connected.', 'Your household monitor, plugs and collector.'],
  '/settings': ['Make it your household.', 'Settings and a target that works for you.'],
  '/household/setup': ['Welcome home.', 'Set the context for meaningful estimates.'],
  '/sign-in': ['Welcome to WattWise.', 'Sign in to see your household.'],
  '/register': ['A fresh start.', 'Create your WattWise account.'],
  '/dev/mock-api-check': ['Check the shared mock connection.', 'Development verification using the shared frontend adapter.'],
};

export default function App() {
  const location = useLocation();
  const { state } = useSession();
  const ownedDemo = storedDemoEnabled && state.status === 'signed-in' && location.pathname === '/dashboard';
  const title = titles[location.pathname] || (location.pathname.startsWith('/insights/') ? ['Small insights, useful context.', 'Understand the readings behind a suggestion.'] : ['Let’s find your way.', 'This screen isn’t available.']);
  useEffect(() => { document.title = `${location.pathname === '/dashboard' ? 'Overview' : title[0]} · WattWise`; window.scrollTo(0, 0); }, [location.pathname]);
  return <div className="app"><a className="skip-link" href="#main">Skip to content</a><aside className="sidebar"><Link to="/dashboard" className="brand"><span className="brand-icon"><Leaf size={22} /></span>WattWise<span className="brand-dot">.</span></Link><div className="workspace-label">YOUR HOUSEHOLD</div><nav aria-label="Main navigation">{navigation.map(({ path, label, Icon }) => <NavLink key={path} to={path}><Icon size={19} />{label}</NavLink>)}<NavLink to="/settings"><Settings size={19} />Settings</NavLink></nav><div className="sidebar-bottom"><div className="pilot-note"><Activity size={20} /><strong>A thoughtful start.</strong><p>Frontend foundation<br />Development preview</p></div><AccountLink /></div></aside>
    <div className="workspace"><header className="topbar"><span className="breadcrumb">My home <span>/</span> {location.pathname.split('/')[1]?.replaceAll('-', ' ') || 'overview'}</span><div className="top-actions"><span className="foundation-tag"><ShieldCheck size={14} />Foundation preview</span><Link to="/settings" aria-label="Open settings" className="settings-link"><Settings size={20} /></Link></div></header>
      <main id="main" tabIndex={-1}><div className="page-heading"><div><p className="eyebrow">WATTWISE / MY HOME</p><h1>{title[0]}</h1><p className="muted">{title[1]}</p></div>{!ownedDemo && <div className="cycle-label"><span>BILLING CYCLE</span><strong>18 Oct – 16 Nov 2026</strong></div>}</div>
        {ownedDemo ? <div className="sample-banner"><span className="sample-badge">SAMPLE DATA</span><p>Stored synthetic readings for your signed-in household.</p></div> :
          <div className="sample-banner"><span className="sample-badge">SAMPLE DATA</span><p>Not real household measurements. Fixed snapshot: <strong>28 Oct 2026, 14:30 · Europe/Istanbul.</strong></p></div>}
        
        <Routes>{import.meta.env.DEV && <Route path="/dev/mock-api-check" element={<MockApiCheck />} />}<Route path="/" element={<Navigate to="/dashboard" replace />} /><Route path="/dashboard" element={<Dashboard />} /><Route path="/consumption" element={<Consumption />} /><Route path="/bills" element={<Bills />} /><Route path="/bills/new" element={<BillEntry />} /><Route path="/bills/review" element={<BillReview />} /><Route path="/devices" element={<Devices />} /><Route path="/settings" element={<SettingsPage />} /><Route path="/household/setup" element={<SettingsPage setup />} /><Route path="/sign-in" element={<Account />} /><Route path="/register" element={<Account register />} /><Route path="/insights/:id" element={<Insight />} /><Route path="*" element={<NotFound />} /></Routes>
        {import.meta.env.DEV && <Link className="text-link" to="/dev/mock-api-check">Open mock API integration check</Link>}<footer>WattWise · CENG481 <span>Built around a better understanding of home energy.</span></footer>
      </main>
    </div><nav className="mobile-nav" aria-label="Phone navigation">{navigation.map(({ path, mobile, Icon }) => <NavLink key={path} to={path}><Icon size={20} /><span>{mobile}</span></NavLink>)}<AccountLink mobile /></nav>
  </div>;
}
// Sidebar account area: shows who is signed in and offers sign-out (#21).
function AccountLink({ mobile = false }: { mobile?: boolean }) {
  const { state, signOut } = useSession();
  const navigate = useNavigate();
  if (state.status !== 'signed-in') {
    if (mobile) return <Link to="/sign-in">Sign in</Link>;
    return <Link to="/sign-in" className="account-link"><span className="avatar">WW</span><span>{state.status === 'loading' ? 'Checking session…' : 'Sign in'}<small>Your WattWise account</small></span><ArrowUpRight size={16} /></Link>;
  }
  const { email } = state.session.user;
  async function handleSignOut() {
    // signOut() clears the session state even if the request fails, so private data is never left on screen.
    await signOut().catch(() => undefined);
    navigate('/sign-in');
  }
  if (mobile) return <button type="button" className="mobile-sign-out" onClick={handleSignOut}><LogOut size={20} />Sign out</button>;
  return <div className="account-link"><span className="avatar">{email.slice(0, 2).toUpperCase()}</span><span className="account-email">{email}<small>Signed in</small></span><button type="button" className="sign-out" onClick={handleSignOut} aria-label="Sign out" title="Sign out"><LogOut size={16} /></button></div>;
}
function NotFound() { return <EmptyState title="Page not found"><p>The address may be incorrect.</p><Link to="/dashboard" className="text-link">Return to overview</Link></EmptyState>; }

import { Component } from 'react';
export class AppErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() { return this.state.failed ? <div className="state-box" role="alert"><h1>Something went wrong</h1><p>The frontend could not render this screen.</p><a className="button secondary" href="/dashboard">Reload overview</a></div> : this.props.children; }
}
