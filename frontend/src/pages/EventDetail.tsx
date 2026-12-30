import { useEffect, useMemo, useState } from 'react';
import type { CSSProperties, FormEvent } from 'react';
import { Link, useParams } from 'react-router-dom';
import { BarChart3, CreditCard, Download, ShieldCheck, Ticket } from 'lucide-react';
import { api, apiUrl, mediaUrl } from '../api/client';
import type { ApprovalAction } from '../api/approvals';
import AdminDecisionModal from '../components/AdminDecisionModal';
import type { EventDetail, FormField } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { formatRoleLabel } from '../i18n';
import {
  dateTime,
  ErrorBox,
  EventStatusBadge,
  errorMessage,
  price,
  RegistrationBadge,
} from '../ui';

function DynamicField({
  field,
  value,
  onChange,
}: {
  field: FormField;
  value: unknown;
  onChange: (value: unknown) => void;
}) {
  const id = `field-${field.key}`;
  return (
    <div>
      {field.type !== 'checkbox' && (
        <label className="ei-label" htmlFor={id}>
          {field.label} {field.required ? '*' : ''}
        </label>
      )}
      {field.type === 'text' && (
        <input id={id} className="ei-input" value={(value as string) ?? ''} onChange={(e) => onChange(e.target.value)} />
      )}
      {field.type === 'textarea' && (
        <textarea id={id} className="ei-input" value={(value as string) ?? ''} onChange={(e) => onChange(e.target.value)} />
      )}
      {field.type === 'number' && (
        <input id={id} className="ei-input" type="number" value={(value as string) ?? ''} onChange={(e) => onChange(e.target.value)} />
      )}
      {field.type === 'email' && (
        <input id={id} className="ei-input" type="email" value={(value as string) ?? ''} onChange={(e) => onChange(e.target.value)} />
      )}
      {field.type === 'date' && (
        <input id={id} className="ei-input" type="date" value={(value as string) ?? ''} onChange={(e) => onChange(e.target.value)} />
      )}
      {field.type === 'select' && (
        <select id={id} className="ei-input" value={(value as string) ?? ''} onChange={(e) => onChange(e.target.value)}>
          <option value="">— choisir —</option>
          {field.options.map((option) => (
            <option key={option} value={option}>{option}</option>
          ))}
        </select>
      )}
      {field.type === 'checkbox' && (
        <label className="ei-label" style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
          <input
            type="checkbox"
            id={id}
            checked={Boolean(value)}
            onChange={(e) => onChange(e.target.checked)}
            style={{ width: 'auto' }}
          />
          {field.label} {field.required ? '*' : ''}
        </label>
      )}
    </div>
  );
}

export default function EventDetailPage() {
  const { slug } = useParams<{ slug: string }>();
  const { user } = useAuth();
  const [data, setData] = useState<EventDetail | null>(null);
  const [answers, setAnswers] = useState<Record<string, unknown>>({});
  const [tierId, setTierId] = useState('');
  const [initial, setInitial] = useState<{ answers: Record<string, unknown>; tierId: string }>({
    answers: {},
    tierId: '',
  });
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [adminModalOpen, setAdminModalOpen] = useState(false);

  // À chaque (re)chargement : le formulaire est pré-rempli depuis l'inscription existante
  // et sert de référence initiale pour `isDirty` (bouton grisé tant que rien n'est modifié).
  function applyLoaded(fresh: EventDetail) {
    setData(fresh);
    const loadedAnswers = fresh.registration?.form_answers ?? {};
    const loadedTier = fresh.registration?.pricing_tier_id ?? '';
    setAnswers(loadedAnswers);
    setTierId(loadedTier);
    setInitial({ answers: loadedAnswers, tierId: loadedTier });
  }

  useEffect(() => {
    if (!slug) return;
    api
      .get<EventDetail>(`/events/${slug}`)
      .then(applyLoaded)
      .catch((e) => setError(errorMessage(e)));
  }, [slug]);

  // Décoration locale : les couleurs de l'événement surchargent le skin sur cette page.
  const decoration = useMemo<CSSProperties>(() => {
    const theme = data?.theme_config ?? {};
    const style: CSSProperties = {};
    if (theme.primary_color) (style as Record<string, string>)['--ei-primary'] = theme.primary_color;
    if (theme.bg_color) (style as Record<string, string>)['--ei-bg'] = theme.bg_color;
    if (theme.text_color) (style as Record<string, string>)['--ei-text'] = theme.text_color;
    return style;
  }, [data]);

  if (error && !data) return <ErrorBox message={error} />;
  if (!data) return <p className="ei-muted">Chargement…</p>;
  const { event } = data;

  async function submitRegistration(event_: FormEvent) {
    event_.preventDefault();
    if (!slug) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const registration = await api.post(`/events/${slug}/register`, {
        pricing_tier_id: tierId || null,
        answers,
      });
      setNotice(`Inscription enregistrée (statut : ${(registration as { status: string }).status}).`);
      const fresh = await api.get<EventDetail>(`/events/${slug}`);
      applyLoaded(fresh);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  async function pay() {
    if (!slug) return;
    setBusy(true);
    setError(null);
    try {
      const result = await api.post<{ checkout_url: string }>(`/events/${slug}/pay`);
      window.location.assign(result.checkout_url);
    } catch (e) {
      setError(errorMessage(e));
      setBusy(false);
    }
  }

  // Décision d'administration (modale partagée) : la modale appelle l'API,
  // puis on recharge l'événement ici.
  function onDecisionMade(action: ApprovalAction) {
    setAdminModalOpen(false);
    setNotice(action === 'approve' ? 'Événement approuvé.' : 'Événement rejeté.');
    if (slug) {
      api
        .get<EventDetail>(`/events/${slug}`)
        .then(applyLoaded)
        .catch((e) => setError(errorMessage(e)));
    }
  }

  const reg = data.registration;
  const isDirty =
    tierId !== initial.tierId || JSON.stringify(answers) !== JSON.stringify(initial.answers);
  const remaining = reg ? reg.amount_due_cents - reg.amount_paid_cents : 0;
  const canPay = Boolean(user && reg && remaining > 0 && ['pending_payment', 'invited'].includes(reg.status));
  const capacity = data.event.max_registrations;
  const isFull = capacity !== null && event.active_registrations_count >= capacity;
  const hasActiveRegistration = Boolean(
    reg && ['confirmed', 'pending_payment', 'pending_validation'].includes(reg.status)
  );
  const banner = data.theme_config.banner_filename
    ? mediaUrl(event.id, data.theme_config.banner_filename)
    : null;
  const logo = data.theme_config.logo_filename ? mediaUrl(event.id, data.theme_config.logo_filename) : null;
  // Bouton « Admin » (modale Approuver/Rejeter) réservé aux administrateurs de plateforme,
  // y compris sur les événements `pending_approval` (décision directe depuis la fiche).
  const isPlatformAdmin = user !== null && ['admin', 'super-admin'].includes(user.global_role);
  // Bouton « Éditer » ouvert aussi aux `event-admin` de CET événement
  // (même avec `global_role === 'user'` : la page d'édition backend exige `require_event_admin`).
  const canEdit = isPlatformAdmin || data.roles.includes('event-admin');
  // La carte d'inscription est masquée uniquement sur les propositions `pending_approval` ;
  // une fois publié, le créateur/`event-admin` voit sa carte « Mon inscription : »
  // (bouton grisé tant qu'aucun champ n'est modifié, géré par `isDirty`).
  const hideRegisterCard = event.status === 'pending_approval';

  return (
    <div style={decoration}>
      {banner && (
        <div
          style={{
            backgroundImage: `url(${banner})`,
            backgroundSize: 'cover',
            backgroundPosition: 'center',
            height: 180,
            borderRadius: 'var(--ei-radius)',
            marginBottom: '1rem',
          }}
        />
      )}
      <div className="ei-card">
        <div style={{ display: 'flex', gap: '1rem', alignItems: 'center' }}>
          {logo && (
            <img src={logo} alt="" style={{ width: 64, height: 64, borderRadius: 'var(--ei-radius)', objectFit: 'cover' }} />
          )}
          <div className="ei-stack">
            <h1 style={{ margin: 0, fontSize: '1.6rem' }}>{event.title}</h1>
            <div className="ei-muted">
              {dateTime(event.starts_at)} · {event.visibility === 'public' ? 'Public' : 'Privé'}{' '}
              <EventStatusBadge status={event.status} />
            </div>
            {capacity !== null && (
              <p style={{ margin: '0.6rem 0 0' }}>
                {isFull ? (
                  <span className="ei-badge ei-badge-danger">Complet</span>
                ) : (
                  <span className="ei-badge ei-badge-muted">
                    Places : {event.active_registrations_count} / {capacity}
                  </span>
                )}
              </p>
            )}
          </div>
        </div>
        {event.description && <p style={{ whiteSpace: 'pre-wrap' }}>{event.description}</p>}
        {data.roles.length > 0 && (
          <p className="ei-muted">
            Vos rôles : {data.roles.map((role) => <span key={role} className="ei-badge ei-badge-muted" style={{ marginRight: 4 }}>{formatRoleLabel(role)}</span>)}
          </p>
        )}
        {/* Boutons d'administration en tout bas de la carte d'en-tête (après titre,
            date/statut, description et rôles). */}
        {canEdit && (
          <div className="ei-event-actions" style={{ display: 'flex', gap: '0.6rem', marginTop: '1rem' }}>
            {isPlatformAdmin && (
              <button className="ei-btn-secondary" onClick={() => setAdminModalOpen(true)}>
                <ShieldCheck size={15} /> Admin
              </button>
            )}
            <Link to={`/admin/events/${event.id}/edit`} className="ei-btn-secondary">
              Éditer
            </Link>
            <Link
              to={`/admin/events/${event.id}/registrations`}
              className="ei-btn-secondary"
            >
              <BarChart3 size={15} /> Statistiques
            </Link>
            <a
              href={apiUrl(`/admin/events/${event.id}/export.csv`)}
              className="ei-btn-secondary"
              download
            >
              <Download size={15} /> Exporter
            </a>
          </div>
        )}
      </div>

      {hideRegisterCard ? null : user ? (
        <form className="ei-card" onSubmit={submitRegistration}>
          <h3 className="ei-card-title">
            <Ticket size={17} style={{ verticalAlign: '-3px' }} />{' '}
            {reg ? 'Mon inscription :' : "S'inscrire"}
          </h3>
          {reg && (
            <p>
              <RegistrationBadge status={reg.status} />{' '}
              <span className="ei-muted">
                Due : {price(reg.amount_due_cents)} · Payé : {price(reg.amount_paid_cents)}
              </span>
            </p>
          )}
          {canPay && (
            <p>
              <button type="button" className="ei-btn-primary" onClick={() => void pay()} disabled={busy}>
                <CreditCard size={15} /> Payer avec HelloAsso ({price(remaining)})
              </button>
            </p>
          )}
          {data.amount_locked ? (
            <p className="ei-muted">Montant fixé par votre invitation : {price(reg?.amount_due_cents ?? 0)}.</p>
          ) : (
            data.pricing_tiers.length > 0 && (
              <>
                <label className="ei-label">Palier tarifaire</label>
                <select className="ei-input" value={tierId} onChange={(e) => setTierId(e.target.value)}>
                  <option value="">Gratuit</option>
                  {data.pricing_tiers.map((tier) => (
                    <option key={tier.id} value={tier.id}>
                      {tier.name} — {price(tier.price_cents)}
                    </option>
                  ))}
                </select>
              </>
            )
          )}
          {data.form_schema.map((field) => (
            <DynamicField
              key={field.key}
              field={field}
              value={answers[field.key]}
              onChange={(value) => setAnswers((prev) => ({ ...prev, [field.key]: value }))}
            />
          ))}
          <div style={{ marginTop: '1.25rem' }}>
            <button
              className="ei-btn-primary"
              disabled={busy || (isFull && !hasActiveRegistration) || (reg !== null && !isDirty)}
            >
              {busy
                ? 'Envoi…'
                : isFull && !hasActiveRegistration
                  ? 'Événement complet'
                  : reg
                    ? 'Mettre à jour mon inscription'
                    : 'Envoyer mon inscription'}
            </button>
          </div>
        </form>
      ) : (
        <div className="ei-card">
          <p className="ei-muted">
            <Link to="/auth/login">Connectez-vous</Link> pour vous inscrire à cet événement.
          </p>
        </div>
      )}
      <ErrorBox message={error} />
      {notice && <div className="ei-success">{notice}</div>}
      {adminModalOpen && (
        <AdminDecisionModal
          eventId={event.id}
          eventTitle={event.title}
          onCancel={() => setAdminModalOpen(false)}
          onDecided={onDecisionMade}
        />
      )}
    </div>
  );
}
