import { useCallback, useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { Download, UserPlus } from 'lucide-react';
import { api, downloadCsv } from '../../api/client';
import type { RegistrationAdmin } from '../../api/types';
import { formatRoleLabel } from '../../i18n';
import { Badge, ErrorBox, errorMessage, price, RegistrationBadge, SuccessBox } from '../../ui';

const ASSIGNABLE_ROLES = ['event-admin', 'attendee', 'crew', 'volunteer'];

export default function AdminRegistrations() {
  const { id } = useParams<{ id: string }>();
  const [rows, setRows] = useState<RegistrationAdmin[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Invitation
  const [inviteEmail, setInviteEmail] = useState('');
  const [inviteRoles, setInviteRoles] = useState<string[]>(['attendee']);
  const [inviteAmount, setInviteAmount] = useState('0');

  const load = useCallback(async () => {
    try {
      const data = await api.get<{ registrations: RegistrationAdmin[] }>(`/admin/events/${id}/registrations`);
      setRows(data.registrations);
    } catch (e) {
      setError(errorMessage(e));
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  async function run(action: () => Promise<void>, success: string) {
    setError(null);
    setNotice(null);
    try {
      await action();
      setNotice(success);
      await load();
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  async function invite() {
    await run(async () => {
      await api.post(`/admin/events/${id}/invite`, {
        email: inviteEmail,
        roles: inviteRoles,
        amount_cents: Math.round(parseFloat(inviteAmount.replace(',', '.')) * 100 || 0),
      });
      setInviteEmail('');
    }, 'Invitation envoyée.');
  }

  return (
    <>
      <h1 className="ei-section-title">
        Participants{' '}
        <Link to={`/admin/events/${id}/edit`} className="ei-muted" style={{ fontSize: '0.8rem' }}>
          ← éditeur
        </Link>
      </h1>
      <ErrorBox message={error} />
      <SuccessBox message={notice} />

      <div className="ei-card">
        <h3 className="ei-card-title">
          <UserPlus size={16} style={{ verticalAlign: '-2px' }} /> Inviter un participant
        </h3>
        <div style={{ display: 'flex', gap: '0.6rem', flexWrap: 'wrap', alignItems: 'end' }}>
          <div style={{ flex: 2, minWidth: 200 }}>
            <label className="ei-label">Email *</label>
            <input className="ei-input" type="email" value={inviteEmail} onChange={(e) => setInviteEmail(e.target.value)} />
          </div>
          <div style={{ flex: 1, minWidth: 120 }}>
            <label className="ei-label">Montant (€)</label>
            <input className="ei-input" value={inviteAmount} onChange={(e) => setInviteAmount(e.target.value)} />
          </div>
          <div>
            <label className="ei-label">Rôles</label>
            <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
              {ASSIGNABLE_ROLES.map((role) => (
                <label key={role} style={{ display: 'flex', gap: '0.3rem', alignItems: 'center', fontSize: '0.85rem' }}>
                  <input
                    type="checkbox"
                    checked={inviteRoles.includes(role)}
                    onChange={(e) =>
                      setInviteRoles((prev) => (e.target.checked ? [...prev, role] : prev.filter((r) => r !== role)))
                    }
                  />
                  {formatRoleLabel(role)}
                </label>
              ))}
            </div>
          </div>
          <button className="ei-btn-primary" onClick={() => void invite()} disabled={!inviteEmail || inviteRoles.length === 0}>
            Inviter
          </button>
        </div>
      </div>

      <div className="ei-card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.75rem' }}>
          <h3 className="ei-card-title" style={{ margin: 0 }}>Inscriptions et invitations</h3>
          <button
            className="ei-btn-secondary"
            onClick={() => void downloadCsv(`/admin/events/${id}/export.csv`, `inscrits-${id}.csv`).catch((e) => setError(errorMessage(e)))}
          >
            <Download size={15} /> Export CSV
          </button>
        </div>
        <div className="ei-table-wrap">
          <table className="ei-table">
            <thead>
              <tr>
                <th>Email</th>
                <th>Rôles</th>
                <th>Statut</th>
                <th>Du / Payé</th>
                <th>Décision</th>
                <th>Rôles (attribution)</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id}>
                  <td>{row.email ?? '—'}<div className="ei-muted">{row.display_name ?? ''}</div></td>
                  <td>{row.roles.map((role) => <Badge key={role} tone="ei-badge-muted">{formatRoleLabel(role)}</Badge>)}</td>
                  <td><RegistrationBadge status={row.status} /></td>
                  <td>{price(row.amount_due_cents)} / {price(row.amount_paid_cents)}</td>
                  <td>
                    <button className="ei-btn-primary" onClick={() => void run(() => api.post(`/admin/events/${id}/registrations/${row.id}/decision`, { decision: 'confirmed' }), 'Inscription validée.')}>
                      Valider
                    </button>{' '}
                    <button className="ei-btn-danger" onClick={() => void run(() => api.post(`/admin/events/${id}/registrations/${row.id}/decision`, { decision: 'rejected' }), 'Inscription refusée.')}>
                      Refuser
                    </button>
                  </td>
                  <td>
                    <RoleActions eventId={id!} row={row} onDone={load} onError={setError} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {rows.length === 0 && <p className="ei-muted">Aucun participant pour le moment.</p>}
      </div>
    </>
  );
}

function RoleActions({
  eventId,
  row,
  onDone,
  onError,
}: {
  eventId: string;
  row: RegistrationAdmin;
  onDone: () => Promise<void>;
  onError: (message: string) => void;
}) {
  const [role, setRole] = useState('attendee');

  async function act(action: 'add' | 'remove') {
    try {
      await api.post(`/admin/events/${eventId}/roles`, { target_user_id: row.user_id, role, action });
      await onDone();
    } catch (e) {
      onError(errorMessage(e));
    }
  }

  return (
    <div style={{ display: 'flex', gap: '0.4rem', alignItems: 'center' }}>
      <select className="ei-input" style={{ maxWidth: 150 }} value={role} onChange={(e) => setRole(e.target.value)}>
        {ASSIGNABLE_ROLES.map((candidate) => (
          <option key={candidate} value={candidate}>{formatRoleLabel(candidate)}</option>
        ))}
      </select>
      <button className="ei-btn-secondary" onClick={() => void act('add')}>+ </button>
      <button className="ei-btn-secondary" onClick={() => void act('remove')}>−</button>
    </div>
  );
}
