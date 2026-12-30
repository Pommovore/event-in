import { useState } from 'react';
import { NavLink, Navigate, Route, Routes } from 'react-router-dom';
import {
  CalendarPlus,
  Home as HomeIcon,
  KeyRound,
  LogOut,
  Moon,
  ShieldCheck,
  Sun,
} from 'lucide-react';
import { useAuth } from './auth/AuthContext';
import { applySkin, currentSkin } from './skins';
import Home from './pages/Home';
import LoginPage from './pages/Login';
import VerifyPage from './pages/Verify';
import EventNew from './pages/EventNew';
import EventDetailPage from './pages/EventDetail';
import { PaymentBackPage, PaymentErrorPage, PaymentReturnPage } from './pages/PaymentPages';
import AdminDashboard from './pages/admin/Dashboard';
import AdminApprovals from './pages/admin/Approvals';
import AdminUsers from './pages/admin/Users';
import AdminEventEdit from './pages/admin/EventEdit';
import AdminRegistrations from './pages/admin/Registrations';

function ThemeSwitch() {
  const [theme, setTheme] = useState(currentSkin());
  const isLight = theme === 'light';
  const toggle = () => {
    const next = isLight ? 'dark' : 'light';
    applySkin(next);
    setTheme(next);
  };
  return (
    <button
      type="button"
      role="switch"
      aria-checked={isLight}
      aria-label={isLight ? 'Thème clair actif — activer le thème sombre' : 'Thème sombre actif — activer le thème clair'}
      title={isLight ? 'Passer au thème sombre' : 'Passer au thème clair'}
      className="ei-theme-switch"
      onClick={toggle}
    >
      <Moon className="ei-theme-icon-moon" size={28} aria-hidden="true" />
      <Sun className="ei-theme-icon-sun" size={28} aria-hidden="true" />
      <span className="ei-theme-knob" aria-hidden="true" />
    </button>
  );
}

function Nav() {
  const { user, logout } = useAuth();
  const isConsole = user && ['super-admin', 'admin'].includes(user.global_role);
  return (
    <nav className="ei-nav">
      <NavLink to="/" className="ei-brand">
        Event<span>-In</span>
      </NavLink>
      <div className="ei-nav-links">
        <NavLink to="/" end title="Accueil" aria-label="Accueil">
          <HomeIcon size={30} />
        </NavLink>
        {user && (
          <NavLink
            to="/events/new"
            title="Ajouter un événement"
            aria-label="Ajouter un événement"
          >
            <CalendarPlus size={36} />
          </NavLink>
        )}
        {isConsole && (
          <NavLink to="/admin" title="Administration" aria-label="Administration">
            <ShieldCheck size={32} />
          </NavLink>
        )}
      </div>
      <div className="ei-nav-actions">
        <ThemeSwitch />
        {user ? (
          <button className="ei-btn-secondary" onClick={() => void logout()}>
            <LogOut size={30} /> Déconnexion
          </button>
        ) : (
          <NavLink to="/auth/login" className="ei-btn-primary" style={{ textDecoration: 'none' }}>
            <KeyRound size={30} /> Connexion
          </NavLink>
        )}
      </div>
    </nav>
  );
}

export default function App() {
  const { user, loading } = useAuth();
  if (loading) return <div className="ei-page ei-muted">Chargement…</div>;
  return (
    <>
      <Nav />
      <main className="ei-page">
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/auth/login" element={user ? <Navigate to="/" replace /> : <LoginPage />} />
          <Route path="/auth/verify" element={<VerifyPage />} />
          <Route path="/events/new" element={user ? <EventNew /> : <Navigate to="/auth/login" replace />} />
          <Route path="/events/:slug" element={<EventDetailPage />} />
          <Route path="/events/:slug/payment/return" element={<PaymentReturnPage />} />
          <Route path="/events/:slug/payment/back" element={<PaymentBackPage />} />
          <Route path="/events/:slug/payment/error" element={<PaymentErrorPage />} />
          <Route path="/admin" element={<AdminDashboard />} />
          <Route path="/admin/approvals" element={<AdminApprovals />} />
          <Route path="/admin/users" element={<AdminUsers />} />
          <Route path="/admin/events/:id/edit" element={<AdminEventEdit />} />
          <Route path="/admin/events/:id/registrations" element={<AdminRegistrations />} />
          <Route path="*" element={<div className="ei-card">Page introuvable.</div>} />
        </Routes>
      </main>
    </>
  );
}
