import { useCallback, useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowDown, ArrowUp, CheckCircle2, Plus, RefreshCw, Save, Trash2, Upload } from 'lucide-react';
import { ApiError, api } from '../../api/client';
import type { AdminEventDetail, PricingTier } from '../../api/types';
import DeleteEventModal from './DeleteEventModal';
import { ErrorBox, errorMessage, price, SuccessBox } from '../../ui';

const FIELD_TYPES = ['text', 'textarea', 'number', 'email', 'select', 'checkbox', 'date'];

interface DraftField {
  key: string;
  label: string;
  type: string;
  required: boolean;
  options: string;
}

function toDraft(field: Record<string, unknown>): DraftField {
  return {
    key: String(field.key ?? ''),
    label: String(field.label ?? ''),
    type: String(field.type ?? 'text'),
    required: Boolean(field.required),
    options: Array.isArray(field.options) ? (field.options as string[]).join(', ') : '',
  };
}

export default function AdminEventEdit() {
  const { id } = useParams<{ id: string }>();
  const [detail, setDetail] = useState<AdminEventDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [conflict, setConflict] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deletedTitle, setDeletedTitle] = useState<string | null>(null);

  // Infos générales
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [visibility, setVisibility] = useState('public');
  const [startsAt, setStartsAt] = useState('');
  const [endsAt, setEndsAt] = useState('');
  const [manualValidation, setManualValidation] = useState(false);
  const [maxRegistrations, setMaxRegistrations] = useState('');

  // Éditeur de formulaire dynamique
  const [fields, setFields] = useState<DraftField[]>([]);

  // Thème
  const [primaryColor, setPrimaryColor] = useState('');
  const [bgColor, setBgColor] = useState('');
  const [textColor, setTextColor] = useState('');
  const [iconFile, setIconFile] = useState<File | null>(null);
  const [bannerFile, setBannerFile] = useState<File | null>(null);

  const load = useCallback(async () => {
    if (!id) return;
    try {
      const data = await api.get<AdminEventDetail>(`/admin/events/${id}`);
      setDetail(data);
      setTitle(data.event.title);
      setDescription(data.event.description ?? '');
      setVisibility(data.event.visibility);
      setStartsAt(data.event.starts_at ? toLocalInput(data.event.starts_at) : '');
      setEndsAt(data.event.ends_at ? toLocalInput(data.event.ends_at) : '');
      setManualValidation(data.event.manual_validation_only);
      setMaxRegistrations(data.event.max_registrations === null ? '' : String(data.event.max_registrations));
      setFields((data.form_schema as unknown as Record<string, unknown>[]).map(toDraft));
      setPrimaryColor(data.theme_config.primary_color ?? '');
      setBgColor(data.theme_config.bg_color ?? '');
      setTextColor(data.theme_config.text_color ?? '');
      setConflict(false);
    } catch (e) {
      setError(errorMessage(e));
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  if (deletedTitle) {
    return (
      <div className="ei-card" style={{ maxWidth: 560 }}>
        <h1 className="ei-card-title">
          <CheckCircle2 size={18} style={{ verticalAlign: '-3px', color: '#1a7f4b' }} />{' '}
          Événement supprimé
        </h1>
        <p>
          L'événement <strong>« {deletedTitle} »</strong> a été définitivement supprimé, ainsi que
          ses inscriptions, paiements, paliers tarifaires, rôles et médias.
        </p>
        <div style={{ display: 'flex', gap: '0.6rem', marginTop: '1rem' }}>
          <Link className="ei-btn-primary" to="/admin">
            Retour à l'administration
          </Link>
          <Link className="ei-btn-secondary" to="/">
            Retour à l'accueil
          </Link>
        </div>
      </div>
    );
  }
  if (error && !detail) return <ErrorBox message={error} />;
  if (!detail) return <p className="ei-muted">Chargement…</p>;

  async function saveInfo(event_: FormEvent) {
    event_.preventDefault();
    setError(null);
    setNotice(null);
    try {
      await api.patch(`/admin/events/${id}`, {
        title,
        description,
        visibility,
        starts_at: startsAt ? new Date(startsAt).toISOString() : null,
        ends_at: endsAt ? new Date(endsAt).toISOString() : null,
        manual_validation_only: manualValidation,
        max_registrations: maxRegistrations.trim() ? parseInt(maxRegistrations, 10) : null,
        expected_updated_at: detail!.event.updated_at,
      });
      setNotice('Informations enregistrées.');
      await load();
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        setConflict(true);
        setError(
          "Conflit d'édition : l'événement a été modifié entre-temps par quelqu'un d'autre. " +
            'Rechargez la page pour repartir de la dernière version avant de renvoyer.',
        );
      } else {
        setError(errorMessage(e));
      }
    }
  }

  async function addTier(name: string, priceEur: string, sortOrder: number) {
    setError(null);
    try {
      await api.post(`/admin/events/${id}/tiers`, {
        name,
        price_cents: Math.round(parseFloat(priceEur.replace(',', '.')) * 100 || 0),
        sort_order: sortOrder,
      });
      await load();
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  async function patchTier(tier: PricingTier, body: Record<string, unknown>) {
    try {
      await api.patch(`/admin/events/${id}/tiers/${tier.id}`, body);
      await load();
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  async function saveSchema() {
    setError(null);
    setNotice(null);
    try {
      const payload = fields.map((field) => ({
        key: field.key,
        label: field.label,
        type: field.type,
        required: field.required,
        options: field.type === 'select' ? field.options.split(',').map((o) => o.trim()).filter(Boolean) : [],
      }));
      await api.put(`/admin/events/${id}/form-schema`, { fields: payload });
      setNotice('Formulaire enregistré.');
      await load();
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  function moveField(index: number, delta: number) {
    setFields((prev) => {
      const next = [...prev];
      const target = index + delta;
      if (target < 0 || target >= next.length) return prev;
      [next[index], next[target]] = [next[target], next[index]];
      return next;
    });
  }

  async function saveTheme(event_: FormEvent) {
    event_.preventDefault();
    setError(null);
    setNotice(null);
    const form = new FormData();
    if (primaryColor) form.append('primary_color', primaryColor);
    if (bgColor) form.append('bg_color', bgColor);
    if (textColor) form.append('text_color', textColor);
    if (iconFile) form.append('icon', iconFile, iconFile.name);
    if (bannerFile) form.append('banner', bannerFile, bannerFile.name);
    try {
      await api.postForm(`/admin/events/${id}/theme`, form);
      setNotice('Décoration enregistrée.');
      setIconFile(null);
      setBannerFile(null);
      await load();
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  return (
    <>
      <h1 className="ei-section-title">Éditer — {detail.event.title}</h1>
      <ErrorBox message={error} />
      <SuccessBox message={notice} />
      {conflict && (
        <button className="ei-btn-secondary" onClick={() => void load()} style={{ marginBottom: '1rem' }}>
          <RefreshCw size={15} /> Recharger la dernière version
        </button>
      )}

      <form className="ei-card" onSubmit={saveInfo}>
        <h3 className="ei-card-title">Informations générales</h3>
        <label className="ei-label">Titre *</label>
        <input className="ei-input" required value={title} onChange={(e) => setTitle(e.target.value)} />
        <label className="ei-label">Description</label>
        <textarea className="ei-input" value={description} onChange={(e) => setDescription(e.target.value)} />
        <label className="ei-label">Visibilité</label>
        <select className="ei-input" value={visibility} onChange={(e) => setVisibility(e.target.value)}>
          <option value="public">Publique</option>
          <option value="private">Privée</option>
        </select>
        <label className="ei-label">Début</label>
        <input className="ei-input" type="datetime-local" value={startsAt} onChange={(e) => setStartsAt(e.target.value)} />
        <label className="ei-label">Fin</label>
        <input className="ei-input" type="datetime-local" value={endsAt} onChange={(e) => setEndsAt(e.target.value)} />
        <label className="ei-label" style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
          <input type="checkbox" checked={manualValidation} onChange={(e) => setManualValidation(e.target.checked)} style={{ width: 'auto' }} />
          Validation manuelle uniquement (refuser le paiement automatique)
        </label>
        <label className="ei-label">Limite d'inscrits (vide = illimité)</label>
        <input
          className="ei-input"
          type="number"
          min="1"
          value={maxRegistrations}
          onChange={(e) => setMaxRegistrations(e.target.value)}
          placeholder="Illimité"
        />
        <div style={{ marginTop: '1rem', display: 'flex', gap: '0.6rem' }}>
          <button className="ei-btn-primary" disabled={conflict}>
            <Save size={15} /> Enregistrer
          </button>
          <button type="button" className="ei-btn-danger" onClick={() => setConfirmDelete(true)}>
            <Trash2 size={15} /> Supprimer
          </button>
        </div>
      </form>

      <div className="ei-card">
        <h3 className="ei-card-title">Paliers tarifaires</h3>
        <table className="ei-table">
          <thead>
            <tr><th>Nom</th><th>Prix</th><th>Ordre</th><th>Actif</th><th></th></tr>
          </thead>
          <tbody>
            {detail.pricing_tiers.map((tier) => (
              <TierRow key={tier.id} tier={tier} onPatch={patchTier} />
            ))}
          </tbody>
        </table>
        <NewTierForm onAdd={addTier} />
      </div>

      <div className="ei-card">
        <h3 className="ei-card-title">Formulaire d'inscription</h3>
        {fields.map((field, index) => (
          <div key={index} style={{ display: 'flex', gap: '0.5rem', alignItems: 'end', flexWrap: 'wrap', marginBottom: '0.5rem' }}>
            <div style={{ flex: 1, minWidth: 120 }}>
              <label className="ei-label">Clé</label>
              <input className="ei-input" value={field.key} onChange={(e) => updateAt(fields, setFields, index, { key: e.target.value })} />
            </div>
            <div style={{ flex: 1, minWidth: 120 }}>
              <label className="ei-label">Libellé</label>
              <input className="ei-input" value={field.label} onChange={(e) => updateAt(fields, setFields, index, { label: e.target.value })} />
            </div>
            <div>
              <label className="ei-label">Type</label>
              <select className="ei-input" value={field.type} onChange={(e) => updateAt(fields, setFields, index, { type: e.target.value })}>
                {FIELD_TYPES.map((type) => <option key={type} value={type}>{type}</option>)}
              </select>
            </div>
            {field.type === 'select' && (
              <div style={{ flex: 1, minWidth: 140 }}>
                <label className="ei-label">Options (séparées par virgule)</label>
                <input className="ei-input" value={field.options} onChange={(e) => updateAt(fields, setFields, index, { options: e.target.value })} />
              </div>
            )}
            <label className="ei-label" style={{ display: 'flex', gap: '0.4rem', alignItems: 'center' }}>
              <input type="checkbox" checked={field.required} onChange={(e) => updateAt(fields, setFields, index, { required: e.target.checked })} style={{ width: 'auto' }} />
              Requis
            </label>
            <div style={{ display: 'flex', gap: '0.25rem' }}>
              <button type="button" className="ei-btn-secondary" onClick={() => moveField(index, -1)}><ArrowUp size={14} /></button>
              <button type="button" className="ei-btn-secondary" onClick={() => moveField(index, 1)}><ArrowDown size={14} /></button>
              <button type="button" className="ei-btn-danger" onClick={() => setFields(fields.filter((_, i) => i !== index))}><Trash2 size={14} /></button>
            </div>
          </div>
        ))}
        <div style={{ display: 'flex', gap: '0.6rem', marginTop: '0.75rem' }}>
          <button className="ei-btn-secondary" onClick={() => setFields([...fields, { key: '', label: '', type: 'text', required: false, options: '' }])}>
            <Plus size={15} /> Ajouter un champ
          </button>
          <button className="ei-btn-primary" onClick={() => void saveSchema()}>
            <Save size={15} /> Enregistrer le formulaire
          </button>
        </div>
      </div>

      <form className="ei-card" onSubmit={saveTheme}>
        <h3 className="ei-card-title">Décoration</h3>
        <div style={{ display: 'flex', gap: '1rem', flexWrap: 'wrap' }}>
          <div>
            <label className="ei-label">Couleur principale</label>
            <input className="ei-input" type="color" value={toColorInput(primaryColor)} onChange={(e) => setPrimaryColor(e.target.value)} />
          </div>
          <div>
            <label className="ei-label">Fond</label>
            <input className="ei-input" type="color" value={toColorInput(bgColor)} onChange={(e) => setBgColor(e.target.value)} />
          </div>
          <div>
            <label className="ei-label">Texte</label>
            <input className="ei-input" type="color" value={toColorInput(textColor)} onChange={(e) => setTextColor(e.target.value)} />
          </div>
          <div>
            <label className="ei-label">Icône (PNG/JPG/WebP)</label>
            <input className="ei-input" type="file" accept="image/png,image/jpeg,image/webp" onChange={(e) => setIconFile(e.target.files?.[0] ?? null)} />
          </div>
          <div>
            <label className="ei-label">Bannière</label>
            <input className="ei-input" type="file" accept="image/png,image/jpeg,image/webp" onChange={(e) => setBannerFile(e.target.files?.[0] ?? null)} />
          </div>
        </div>
        <div style={{ marginTop: '1rem' }}>
          <button className="ei-btn-primary">
            <Upload size={15} /> Appliquer la décoration
          </button>
        </div>
      </form>

      {confirmDelete && (
        <DeleteEventModal
          eventId={detail.event.id}
          eventTitle={detail.event.title}
          onCancel={() => setConfirmDelete(false)}
          onDeleted={(title) => {
            setConfirmDelete(false);
            setDeletedTitle(title);
          }}
        />
      )}
    </>
  );
}

function updateAt(
  fields: DraftField[],
  setFields: (value: DraftField[]) => void,
  index: number,
  patch: Partial<DraftField>,
) {
  setFields(fields.map((field, i) => (i === index ? { ...field, ...patch } : field)));
}

function toColorInput(value: string): string {
  return /^#[0-9a-fA-F]{6}$/.test(value) ? value : '#000000';
}

function toLocalInput(iso: string): string {
  const date = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function TierRow({ tier, onPatch }: { tier: PricingTier; onPatch: (tier: PricingTier, body: Record<string, unknown>) => Promise<void> }) {
  const [name, setName] = useState(tier.name);
  const [priceEur, setPriceEur] = useState((tier.price_cents / 100).toFixed(2));
  return (
    <tr>
      <td><input className="ei-input" style={{ maxWidth: 160 }} value={name} onChange={(e) => setName(e.target.value)} /></td>
      <td><input className="ei-input" style={{ maxWidth: 100 }} value={priceEur} onChange={(e) => setPriceEur(e.target.value)} /></td>
      <td>{tier.sort_order}</td>
      <td>
        <input type="checkbox" checked={tier.is_active} onChange={(e) => void onPatch(tier, { is_active: e.target.checked })} />
      </td>
      <td style={{ textAlign: 'right' }}>
        <span className="ei-muted" style={{ marginRight: 8 }}>{price(tier.price_cents)}</span>
        <button
          className="ei-btn-primary"
          onClick={() => void onPatch(tier, { name, price_cents: Math.round(parseFloat(priceEur.replace(',', '.')) * 100 || 0) })}
        >
          OK
        </button>
      </td>
    </tr>
  );
}

function NewTierForm({ onAdd }: { onAdd: (name: string, priceEur: string, sortOrder: number) => Promise<void> }) {
  const [name, setName] = useState('');
  const [priceEur, setPriceEur] = useState('0');
  return (
    <form
      style={{ display: 'flex', gap: '0.5rem', marginTop: '0.75rem', flexWrap: 'wrap' }}
      onSubmit={(e) => {
        e.preventDefault();
        if (!name.trim()) return;
        void onAdd(name.trim(), priceEur || '0', 0);
        setName('');
        setPriceEur('0');
      }}
    >
      <input className="ei-input" style={{ maxWidth: 200 }} placeholder="Nouveau palier" value={name} onChange={(e) => setName(e.target.value)} />
      <input className="ei-input" style={{ maxWidth: 110 }} placeholder="Prix €" value={priceEur} onChange={(e) => setPriceEur(e.target.value)} />
      <button className="ei-btn-secondary"><Plus size={15} /> Ajouter</button>
    </form>
  );
}
