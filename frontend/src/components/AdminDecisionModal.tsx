// Modale d'administration réutilisable : approbation/refus d'un événement
// avec commentaire/motif optionnel (appel `decideEvent` puis callback `onDecided`).

import { useState } from 'react';
import { CheckCircle2, ShieldCheck, XCircle } from 'lucide-react';
import { decideEvent } from '../api/approvals';
import type { ApprovalAction } from '../api/approvals';
import { ErrorBox, errorMessage } from '../ui';

export default function AdminDecisionModal({
  eventId,
  eventTitle,
  onCancel,
  onDecided,
}: {
  eventId: string;
  eventTitle: string;
  onCancel: () => void;
  onDecided: (action: ApprovalAction) => void;
}) {
  const [action, setAction] = useState<ApprovalAction>('approve');
  const [comment, setComment] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function confirm() {
    setBusy(true);
    setError(null);
    try {
      await decideEvent(eventId, action, comment);
      onDecided(action);
    } catch (e) {
      setError(errorMessage(e));
      setBusy(false);
    }
  }

  return (
    <div
      role="presentation"
      onClick={onCancel}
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
        aria-label="Décision d'administration"
        className="ei-card"
        style={{ maxWidth: 480, width: '100%' }}
        onClick={(e) => e.stopPropagation()}
      >
        <h3 className="ei-card-title">
          <ShieldCheck size={17} style={{ verticalAlign: '-3px' }} /> Admin — {eventTitle}
        </h3>
        <fieldset style={{ border: 'none', margin: 0, padding: 0 }}>
          <legend className="ei-label">Décision</legend>
          <label className="ei-label" style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
            <input
              type="radio"
              name="admin-decision"
              checked={action === 'approve'}
              onChange={() => setAction('approve')}
              style={{ width: 'auto' }}
            />
            <CheckCircle2 size={15} /> Approuver l'événement
          </label>
          <label className="ei-label" style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
            <input
              type="radio"
              name="admin-decision"
              checked={action === 'reject'}
              onChange={() => setAction('reject')}
              style={{ width: 'auto' }}
            />
            <XCircle size={15} /> Rejeter l'événement
          </label>
        </fieldset>
        <label className="ei-label" htmlFor="admin-decision-comment">
          Message / motif (facultatif)
        </label>
        <textarea
          id="admin-decision-comment"
          className="ei-input"
          rows={4}
          value={comment}
          placeholder={
            action === 'approve'
              ? "Commentaire d'approbation (transmis à l'auteur)…"
              : 'Motif du refus (transmis à l’auteur)…'
          }
          onChange={(e) => setComment(e.target.value)}
        />
        <ErrorBox message={error} />
        <div style={{ display: 'flex', gap: '0.6rem', marginTop: '1rem' }}>
          <button
            className={action === 'approve' ? 'ei-btn-primary' : 'ei-btn-danger'}
            disabled={busy}
            onClick={() => void confirm()}
          >
            {busy ? 'Envoi…' : 'Confirmer'}
          </button>
          <button className="ei-btn-secondary" disabled={busy} onClick={onCancel}>
            Annuler
          </button>
        </div>
      </div>
    </div>
  );
}
