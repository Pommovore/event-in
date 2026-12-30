import { useCallback, useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { BarChart3, Download, Trash2, UserPlus, X } from 'lucide-react';
import { api, downloadCsv } from '../../api/client';
import type { RegistrationAdmin, RegistrationList, RegistrationStats } from '../../api/types';
import { formatRoleLabel } from '../../i18n';
import {
  Badge,
  dateTime,
  ErrorBox,
  errorMessage,
  price,
  RegistrationBadge,
  SuccessBox,
} from '../../ui';

const ASSIGNABLE_ROLES = ['event-admin', 'attendee', 'crew', 'volunteer'];

export default function AdminRegistrations() {
  const { id } = useParams<{ id: string }>();
  const [rows, setRows] = useState<RegistrationAdmin[]>([]);
  const [stats, setStats] = useState<RegistrationStats | null>(null);
  const [selected, setSelected] = useState<RegistrationAdmin | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Invitation
  const [inviteEmail, setInviteEmail] = useState('');
  const [inviteRoles, setInviteRoles] = useState<string[]>(['attendee']);
  const [inviteAmount, setInviteAmount] = useState('0');

  const load = useCallback(async () => {
    try {
      const data = await api.get<RegistrationList>(`/admin/events/${id}/registrations`);
      setRows(data.registrations);
      setStats(data.stats);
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

  // Suppression d'un participant (paiements + inscription + rôles côté backend),
  // demandée depuis la ligne du tableau ou depuis la fiche détaillée.
  async function removeParticipant(row: RegistrationAdmin) {
    const who = row.display_name ?? row.email ?? row.user_id;
    if (!window.confirm(`Supprimer définitivement ${who} de cet événement (paiements, inscription et rôles) ?`)) {
      return;
    }
    setSelected(null);
    await run(
      () => api.delete(`/admin/events/${id}/registrations/${row.id}`),
      `Participant supprimé : ${who}.`,
    );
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

      <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap', marginBottom: '1rem' }}>
        <StatCard label="Nombre d'inscrits" value={stats ? String(stats.total_registrations) : '—'} />
        <StatCard
          label="Somme versée au total (€)"
          value={stats ? price(stats.total_paid_cents) : '—'}
        />
        <StatCard
          label="Somme moyenne versée (€)"
          value={stats ? price(stats.average_paid_cents) : '—'}
        />
      </div>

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
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id}>
                  <td>
                    <button
                      type="button"
                      className="ei-link-button"
                      style={{
                        background: 'none',
                        border: 'none',
                        padding: 0,
                        color: 'var(--ei-primary)',
                        cursor: 'pointer',
                        textDecoration: 'underline',
                        textAlign: 'left',
                        font: 'inherit',
                      }}
                      title="Afficher toutes les données de l'inscription"
                      onClick={() => setSelected(row)}
                    >
                      {row.email ?? row.display_name ?? '—'}
                    </button>
                    {row.display_name && <div className="ei-muted">{row.display_name}</div>}
                  </td>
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
                  <td>
                    <button className="ei-btn-danger" onClick={() => void removeParticipant(row)}>
                      <Trash2 size={14} /> Supprimer
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {rows.length === 0 && <p className="ei-muted">Aucun participant pour le moment.</p>}
      </div>

      {selected && (
        <RegistrationDetailModal
          row={selected}
          onClose={() => setSelected(null)}
          onDelete={() => void removeParticipant(selected)}
        />
      )}
    </>
  );
}

function StatCard({ label, value }: { label: string; value: string }) {
  return (
    <div className="ei-card" style={{ flex: 1, minWidth: 180, marginBottom: 0 }}>
      <div className="ei-muted" style={{ fontSize: '0.8rem', display: 'flex', gap: '0.4rem', alignItems: 'center' }}>
        <BarChart3 size={14} /> {label}
      </div>
      <div style={{ fontSize: '1.5rem', fontWeight: 700, marginTop: '0.3rem' }}>{value}</div>
    </div>
  );
}

// Fiche détaillée d'une inscription : toutes les données (form_answers complet,
// rôles, statut, montants, dates) + bouton « Supprimer ».
function RegistrationDetailModal({
  row,
  onClose,
  onDelete,
}: {
  row: RegistrationAdmin;
  onClose: () => void;
  onDelete: () => void;
}) {
  const answers = Object.entries(row.form_answers ?? {});
  return (
    <div
      role="presentation"
      onClick={onClose}
      style={{
        position: 'fixed',
        inset: 0,
        background: 'rgba(0, 0, 0, 0.55)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        padding: '1rem',
        zIndex: 1000,
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Détail de l'inscription"
        className="ei-card"
        style={{ maxWidth: 560, width: '100%', maxHeight: '85vh', overflowY: 'auto' }}
        onClick={(e) => e.stopPropagation()}
      >
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'start' }}>
          <h3 className="ei-card-title" style={{ margin: 0 }}>
            <UserPlus size={17} style={{ verticalAlign: '-3px' }} />{' '}
            {row.display_name ?? row.email ?? 'Inscription'}
          </h3>
          <button
            type="button"
            className="ei-btn-secondary"
            aria-label="Fermer"
            title="Fermer"
            onClick={onClose}
            style={{ padding: '0.2rem 0.5rem' }}
          >
            <X size={15} />
          </button>
        </div>

        <dl style={{ display: 'grid', gridTemplateColumns: 'max-content 1fr', gap: '0.35rem 1rem', marginTop: '0.75rem' }}>
          <dt className="ei-muted">Email</dt>
          <dd style={{ margin: 0 }}>{row.email ?? '—'}</dd>
          <dt className="ei-muted">Nom affiché</dt>
          <dd style={{ margin: 0 }}>{row.display_name ?? '—'}</dd>
          <dt className="ei-muted">Identifiant utilisateur</dt>
          <dd style={{ margin: 0, wordBreak: 'break-all' }}>{row.user_id}</dd>
          <dt className="ei-muted">Identifiant inscription</dt>
          <dd style={{ margin: 0, wordBreak: 'break-all' }}>{row.id}</dd>
          <dt className="ei-muted">Rôles</dt>
          <dd style={{ margin: 0 }}>
            {row.roles.length > 0
              ? row.roles.map((role) => <Badge key={role} tone="ei-badge-muted">{formatRoleLabel(role)}</Badge>)
              : '—'}
          </dd>
          <dt className="ei-muted">Statut</dt>
          <dd style={{ margin: 0 }}><RegistrationBadge status={row.status} /></dd>
          <dt className="ei-muted">Montant dû</dt>
          <dd style={{ margin: 0 }}>{price(row.amount_due_cents)}</dd>
          <dt className="ei-muted">Montant payé</dt>
          <dd style={{ margin: 0 }}>{price(row.amount_paid_cents)}</dd>
          <dt className="ei-muted">Palier tarifaire</dt>
          <dd style={{ margin: 0, wordBreak: 'break-all' }}>{row.pricing_tier_id ?? '—'}</dd>
          <dt className="ei-muted">Décidé par</dt>
          <dd style={{ margin: 0, wordBreak: 'break-all' }}>{row.decided_by ?? '—'}</dd>
          <dt className="ei-muted">Date d'inscription</dt>
          <dd style={{ margin: 0 }}>{dateTime(row.created_at)}</dd>
          <dt className="ei-muted">Dernière mise à jour</dt>
          <dd style={{ margin: 0 }}>{dateTime(row.updated_at)}</dd>
        </dl>

        <h4 style={{ margin: '1rem 0 0.4rem' }}>Réponses au formulaire</h4>
        {answers.length === 0 ? (
          <p className="ei-muted" style={{ margin: 0 }}>Aucune réponse enregistrée.</p>
        ) : (
          <dl style={{ display: 'grid', gridTemplateColumns: 'max-content 1fr', gap: '0.35rem 1rem', margin: 0 }}>
            {answers.map(([key, value]) => (
              <div key={key} style={{ display: 'contents' }}>
                <dt className="ei-muted">{key}</dt>
                <dd style={{ margin: 0, wordBreak: 'break-word' }}>
                  {typeof value === 'object' && value !== null ? JSON.stringify(value) : String(value)}
                </dd>
              </div>
            ))}
          </dl>
        )}

        <div style={{ display: 'flex', gap: '0.6rem', marginTop: '1.25rem' }}>
          <button className="ei-btn-danger" onClick={onDelete}>
            <Trash2 size={15} /> Supprimer
          </button>
          <button className="ei-btn-secondary" onClick={onClose}>
            Fermer
          </button>
        </div>
      </div>
    </div>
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
