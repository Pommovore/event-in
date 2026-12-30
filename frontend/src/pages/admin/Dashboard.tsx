import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { CheckSquare, ShieldCheck, Users } from 'lucide-react';
import { api } from '../../api/client';
import type { ApprovalAction } from '../../api/approvals';
import type { AdminDashboard as DashboardData, EventOut } from '../../api/types';
import AdminDecisionModal from '../../components/AdminDecisionModal';
import { useAuth } from '../../auth/AuthContext';
import { dateTime, ErrorBox, EventStatusBadge, errorMessage } from '../../ui';

export default function AdminDashboard() {
  const { user } = useAuth();
  const [data, setData] = useState<DashboardData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [adminEvent, setAdminEvent] = useState<EventOut | null>(null);

  const load = useCallback(() => {
    api.get<DashboardData>('/admin/dashboard').then(setData).catch((e) => setError(errorMessage(e)));
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  // Bouton « Admin » (modale Approuver/Rejeter) réservé aux administrateurs de plateforme.
  const isPlatformAdmin = user?.global_role === 'admin' || user?.global_role === 'super-admin';

  function onDecisionMade(_action: ApprovalAction) {
    setAdminEvent(null);
    load();
  }

  if (error && !data) return <ErrorBox message={error} />;
  if (!data) return <p className="ei-muted">Chargement…</p>;

  return (
    <>
      <h1 className="ei-section-title">Administration</h1>
      {(data.is_super_admin || data.is_admin) && (
        <div style={{ display: 'flex', gap: '0.75rem', marginBottom: '1rem', flexWrap: 'wrap' }}>
          <Link to="/admin/approvals" className="ei-btn-secondary">
            <CheckSquare size={15} /> Approbations
          </Link>
          {data.is_super_admin && (
            <Link to="/admin/users" className="ei-btn-secondary">
              <Users size={15} /> Utilisateurs
            </Link>
          )}
        </div>
      )}
      <div className="ei-card">
        <div className="ei-table-wrap">
          <table className="ei-table">
            <thead>
              <tr>
                <th>Événement</th>
                <th>Statut</th>
                <th>Début</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {data.events.map((event) => (
                <tr key={event.id}>
                  <td>
                    <Link to={`/events/${event.slug}`}>{event.title}</Link>
                  </td>
                  <td><EventStatusBadge status={event.status} /></td>
                  <td>{dateTime(event.starts_at)}</td>
                  <td style={{ textAlign: 'right' }}>
                    {isPlatformAdmin && (
                      <button
                        className="ei-btn-secondary"
                        onClick={() => setAdminEvent(event)}
                      >
                        <ShieldCheck size={15} /> Admin
                      </button>
                    )}{' '}
                    <Link to={`/admin/events/${event.id}/edit`} className="ei-btn-secondary">Éditer</Link>{' '}
                    <Link to={`/admin/events/${event.id}/registrations`} className="ei-btn-secondary">
                      Participants
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {data.events.length === 0 && <p className="ei-muted">Aucun événement géré.</p>}
      </div>
      {adminEvent && (
        <AdminDecisionModal
          eventId={adminEvent.id}
          eventTitle={adminEvent.title}
          onCancel={() => setAdminEvent(null)}
          onDecided={onDecisionMade}
        />
      )}
    </>
  );
}
