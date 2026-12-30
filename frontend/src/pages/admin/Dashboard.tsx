import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { CheckSquare, Users } from 'lucide-react';
import { api } from '../../api/client';
import type { AdminDashboard as DashboardData } from '../../api/types';
import { dateTime, ErrorBox, EventStatusBadge, errorMessage } from '../../ui';

export default function AdminDashboard() {
  const [data, setData] = useState<DashboardData | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.get<DashboardData>('/admin/dashboard').then(setData).catch((e) => setError(errorMessage(e)));
  }, []);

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
    </>
  );
}
