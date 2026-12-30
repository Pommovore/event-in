import { useState } from 'react';
import type { FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { CalendarPlus } from 'lucide-react';
import { api } from '../api/client';
import type { EventOut } from '../api/types';
import { ErrorBox, errorMessage } from '../ui';

export default function EventNew() {
  const navigate = useNavigate();
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [startsAt, setStartsAt] = useState('');
  const [endsAt, setEndsAt] = useState('');
  const [visibility, setVisibility] = useState('public');
  const [tierName, setTierName] = useState('');
  const [tierPriceEur, setTierPriceEur] = useState('');
  const [maxRegistrations, setMaxRegistrations] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const body: Record<string, unknown> = {
        title,
        description,
        visibility,
        starts_at: startsAt ? new Date(startsAt).toISOString() : null,
        ends_at: endsAt ? new Date(endsAt).toISOString() : null,
      };
      if (tierName.trim()) {
        body.tier_name = tierName.trim();
        body.tier_price_cents = Math.round(parseFloat(tierPriceEur.replace(',', '.')) * 100 || 0);
      }
      body.max_registrations = maxRegistrations.trim() ? parseInt(maxRegistrations, 10) : null;
      const created = await api.post<EventOut>('/events', body);
      navigate(`/events/${created.slug}`);
    } catch (e) {
      setError(errorMessage(e));
      setBusy(false);
    }
  }

  return (
    <div className="ei-card" style={{ maxWidth: 640 }}>
      <h2 style={{ marginTop: 0 }}>
        <CalendarPlus size={20} style={{ verticalAlign: '-3px' }} /> Proposer un événement
      </h2>
      <p className="ei-muted">
        Un administrateur validera la publication (sauf si vous êtes vous-même administrateur).
      </p>
      <form onSubmit={onSubmit}>
        <label className="ei-label">Titre *</label>
        <input className="ei-input" required value={title} onChange={(e) => setTitle(e.target.value)} />
        <label className="ei-label">Description</label>
        <textarea className="ei-input" value={description} onChange={(e) => setDescription(e.target.value)} />
        <label className="ei-label">Début</label>
        <input className="ei-input" type="datetime-local" value={startsAt} onChange={(e) => setStartsAt(e.target.value)} />
        <label className="ei-label">Fin</label>
        <input className="ei-input" type="datetime-local" value={endsAt} onChange={(e) => setEndsAt(e.target.value)} />
        <label className="ei-label">Visibilité</label>
        <select className="ei-input" value={visibility} onChange={(e) => setVisibility(e.target.value)}>
          <option value="public">Publique</option>
          <option value="private">Privée (membres et invités)</option>
        </select>
        <label className="ei-label">Palier tarifaire initial (nom, optionnel)</label>
        <input className="ei-input" value={tierName} onChange={(e) => setTierName(e.target.value)} placeholder="Plein tarif" />
        <label className="ei-label">Prix du palier (€)</label>
        <input className="ei-input" value={tierPriceEur} onChange={(e) => setTierPriceEur(e.target.value)} placeholder="15,00" />
        <label className="ei-label">Limite d'inscrits (vide = illimité)</label>
        <input
          className="ei-input"
          type="number"
          min="1"
          value={maxRegistrations}
          onChange={(e) => setMaxRegistrations(e.target.value)}
          placeholder="Illimité"
        />
        <div style={{ marginTop: '1rem' }}>
          <button className="ei-btn-primary" disabled={busy}>
            {busy ? 'Envoi…' : 'Proposer l’événement'}
          </button>
        </div>
      </form>
      <ErrorBox message={error} />
    </div>
  );
}
