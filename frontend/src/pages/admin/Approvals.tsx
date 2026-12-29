import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { CheckCircle2, XCircle } from 'lucide-react';
import { api } from '../../api/client';
import type { Approval } from '../../api/types';
import { dateTime, ErrorBox, errorMessage, SuccessBox } from '../../ui';

export default function AdminApprovals() {
  const [pending, setPending] = useState<Approval[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  async function load() {
    try {
      const data = await api.get<{ pending: Approval[] }>('/admin/approvals');
      setPending(data.pending);
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function decide(eventId: string, action: 'approve' | 'reject') {
    setError(null);
    setNotice(null);
    try {
      await api.post(`/admin/events/${eventId}/${action}`);
      setNotice(action === 'approve' ? 'Événement publié.' : 'Événement refusé.');
      await load();
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  return (
    <>
      <h1 className="ei-section-title">File d'approbation</h1>
      <ErrorBox message={error} />
      <SuccessBox message={notice} />
      {pending.length === 0 && <p className="ei-muted">Aucun événement en attente.</p>}
      {pending.map(({ event, creator_email }) => (
        <div className="ei-card" key={event.id}>
          <h3 className="ei-card-title">
            <Link to={`/events/${event.slug}`}>{event.title}</Link>
          </h3>
          <p className="ei-muted">
            Proposé par {creator_email ?? '—'} · {dateTime(event.created_at)}
          </p>
          {event.description && <p>{event.description}</p>}
          <div style={{ display: 'flex', gap: '0.6rem' }}>
            <button className="ei-btn-primary" onClick={() => void decide(event.id, 'approve')}>
              <CheckCircle2 size={15} /> Approuver
            </button>
            <button className="ei-btn-danger" onClick={() => void decide(event.id, 'reject')}>
              <XCircle size={15} /> Refuser
            </button>
          </div>
        </div>
      ))}
    </>
  );
}
