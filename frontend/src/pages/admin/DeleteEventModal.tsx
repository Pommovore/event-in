// Modale de confirmation de suppression définitive d'un événement :
// appelle `DELETE /admin/events/{id}` puis callback `onDeleted(titre)`.

import { useState } from 'react';
import { AlertTriangle, Trash2 } from 'lucide-react';
import { api } from '../../api/client';
import type { EventDeleted } from '../../api/types';
import { ErrorBox, errorMessage } from '../../ui';

export default function DeleteEventModal({
  eventId,
  eventTitle,
  onCancel,
  onDeleted,
}: {
  eventId: string;
  eventTitle: string;
  onCancel: () => void;
  onDeleted: (title: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function confirm() {
    setBusy(true);
    setError(null);
    try {
      const result = await api.delete<EventDeleted>(`/admin/events/${eventId}`);
      onDeleted(result.title || eventTitle);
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
        aria-label="Confirmation de suppression"
        className="ei-card"
        style={{ maxWidth: 480, width: '100%' }}
        onClick={(e) => e.stopPropagation()}
      >
        <h3 className="ei-card-title">
          <AlertTriangle size={17} style={{ verticalAlign: '-3px', color: '#be123c' }} />{' '}
          Supprimer « {eventTitle} » ?
        </h3>
        <p>
          <strong>Cette suppression est définitive.</strong> L'événement ainsi que toutes ses
          données seront supprimés sans possibilité de retour en arrière : inscriptions et
          participants, paiements, paliers tarifaires, rôles, formulaire, décoration et médias
          (icône, bannière).
        </p>
        <ErrorBox message={error} />
        <div style={{ display: 'flex', gap: '0.6rem', marginTop: '1rem' }}>
          <button className="ei-btn-danger" disabled={busy} onClick={() => void confirm()}>
            <Trash2 size={15} /> {busy ? 'Suppression…' : 'Confirmer la suppression'}
          </button>
          <button className="ei-btn-secondary" disabled={busy} onClick={onCancel}>
            Annuler
          </button>
        </div>
      </div>
    </div>
  );
}
