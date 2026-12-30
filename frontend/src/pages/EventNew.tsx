import { useState } from 'react';
import type { FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { CalendarPlus, Plus, Trash2 } from 'lucide-react';
import { api } from '../api/client';
import type { EventOut, PricingTierInput } from '../api/types';
import { ErrorBox, errorMessage } from '../ui';

interface TierRow {
  name: string;
  priceEur: string;
}

export default function EventNew() {
  const navigate = useNavigate();
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [startsAt, setStartsAt] = useState('');
  const [endsAt, setEndsAt] = useState('');
  const [visibility, setVisibility] = useState('public');
  const [tiers, setTiers] = useState<TierRow[]>([]);
  const [maxRegistrations, setMaxRegistrations] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function addTier() {
    setTiers((current) => [...current, { name: '', priceEur: '' }]);
  }

  function updateTier(index: number, patch: Partial<TierRow>) {
    setTiers((current) => current.map((row, i) => (i === index ? { ...row, ...patch } : row)));
  }

  function removeTier(index: number) {
    setTiers((current) => current.filter((_, i) => i !== index));
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const pricingTiers: PricingTierInput[] = tiers
        .filter((row) => row.name.trim())
        .map((row) => ({
          name: row.name.trim(),
          price_cents: Math.round(parseFloat(row.priceEur.replace(',', '.')) * 100 || 0),
        }));
      const body: Record<string, unknown> = {
        title,
        description,
        visibility,
        starts_at: startsAt ? new Date(startsAt).toISOString() : null,
        ends_at: endsAt ? new Date(endsAt).toISOString() : null,
        pricing_tiers: pricingTiers,
        max_registrations: maxRegistrations.trim() ? parseInt(maxRegistrations, 10) : null,
      };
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

        <label className="ei-label">Paliers tarifaires</label>
        {tiers.length === 0 && (
          <p className="ei-muted" style={{ margin: '0.25rem 0' }}>
            Aucun palier tarifaire — la participation est gratuite.
          </p>
        )}
        {tiers.map((row, index) => (
          <div
            key={index}
            style={{ display: 'flex', gap: '0.5rem', alignItems: 'flex-end', flexWrap: 'wrap', marginTop: '0.5rem' }}
          >
            <div style={{ flex: '2 1 160px' }}>
              <label className="ei-label" htmlFor={`tier-name-${index}`}>
                Nom du palier {index + 1}
              </label>
              <input
                id={`tier-name-${index}`}
                className="ei-input"
                value={row.name}
                onChange={(e) => updateTier(index, { name: e.target.value })}
                placeholder="Plein tarif"
              />
            </div>
            <div style={{ flex: '1 1 100px' }}>
              <label className="ei-label" htmlFor={`tier-price-${index}`}>
                Prix (€)
              </label>
              <input
                id={`tier-price-${index}`}
                className="ei-input"
                inputMode="decimal"
                value={row.priceEur}
                onChange={(e) => updateTier(index, { priceEur: e.target.value })}
                placeholder="15,00"
              />
            </div>
            <button
              type="button"
              className="ei-btn-danger"
              onClick={() => removeTier(index)}
              aria-label={`Supprimer le palier ${index + 1}`}
              style={{ marginBottom: 0 }}
            >
              <Trash2 size={16} style={{ verticalAlign: '-3px' }} /> Supprimer
            </button>
          </div>
        ))}
        <div style={{ marginTop: '0.75rem' }}>
          <button type="button" className="ei-btn-secondary" onClick={addTier}>
            <Plus size={16} style={{ verticalAlign: '-3px' }} /> Ajouter un palier tarifaire
          </button>
        </div>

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
