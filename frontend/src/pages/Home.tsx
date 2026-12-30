import { Link } from 'react-router-dom';
import { CalendarDays } from 'lucide-react';
import { api } from '../api/client';
import type { EventList, EventOut } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { useEffect, useState } from 'react';
import { formatRoleLabel } from '../i18n';
import { dateTime, ErrorBox, EventStatusBadge, errorMessage } from '../ui';

// Signalétique « jeu d'échecs » : priorité event-admin > crew > volunteer > attendee
// (les rôles `invited-<statut>` et `wait-for-<statut>` sont mappés sur leur rôle
// de base) ; sans rôle = non inscrit.
const EVENT_SYMBOLS: Record<string, { glyph: string; label: string }> = {
  'event-admin': { glyph: '♚', label: formatRoleLabel('event-admin') },
  crew: { glyph: '♛', label: formatRoleLabel('crew') },
  volunteer: { glyph: '♞', label: formatRoleLabel('volunteer') },
  attendee: { glyph: '♟', label: formatRoleLabel('attendee') },
};
const NO_ROLE_SYMBOL = { glyph: '∅', label: 'Non inscrit' };
const ROLE_PRIORITY = ['event-admin', 'crew', 'volunteer', 'attendee'];

function symbolFor(roles: string[], registrationStatus: string | null) {
  const base = roles.map((role) => role.replace(/^(?:invited|wait-for)-/, ''));
  for (const role of ROLE_PRIORITY) {
    if (base.includes(role)) return { ...EVENT_SYMBOLS[role], mine: true };
  }
  // Inscription active sans rôle (ex. paiement en attente avant confirmation) :
  // rôle effectif « participant » (♟) plutôt que ∅.
  if (registrationStatus && !['rejected', 'cancelled'].includes(registrationStatus)) {
    return { ...EVENT_SYMBOLS.attendee, mine: true };
  }
  return { ...NO_ROLE_SYMBOL, mine: false };
}

// Couleur du médaillon selon l'état de l'utilisateur sur l'événement :
// ∅ = non inscrit ; doré = paiement en attente ; rouge = proposition en attente
// d'approbation (`wait-for-*`) ; orange = invité ; rouge = refusé ;
// vert = participation validée (confirmé ou rôle actif).
function toneFor(roles: string[], registrationStatus: string | null, mine: boolean): string {
  if (!mine) return 'ei-symbol-public';
  if (registrationStatus === 'pending_payment') return 'ei-symbol-warn';
  const hasInvitedRole = roles.some((role) => role.startsWith('invited-'));
  const hasWaitForRole = roles.some((role) => role.startsWith('wait-for-'));
  const hasActiveRole = roles.some(
    (role) => !role.startsWith('invited-') && !role.startsWith('wait-for-'),
  );
  if (hasWaitForRole && !hasActiveRole) return 'ei-symbol-wait-for';
  if (registrationStatus === 'invited' || (hasInvitedRole && !hasActiveRole)) {
    return 'ei-symbol-invited';
  }
  if (registrationStatus === 'rejected') return 'ei-symbol-rejected';
  return 'ei-symbol-ok';
}

function EventCard({ event }: { event: EventOut }) {
  const symbol = symbolFor(event.my_roles ?? [], event.my_registration_status);
  const tone = toneFor(event.my_roles ?? [], event.my_registration_status, symbol.mine);
  return (
    <div className="ei-card ei-event-row">
      <div
        className={`ei-event-symbol ${tone}`}
        aria-label={symbol.label}
        title={symbol.label}
      >
        {symbol.glyph}
      </div>
      <div style={{ flex: 1, minWidth: 0 }}>
        <div
          style={{ display: 'flex', justifyContent: 'space-between', gap: '0.75rem', flexWrap: 'wrap' }}
        >
          <div>
            <h3 className="ei-card-title">
              <Link to={`/events/${event.slug}`} style={{ textDecoration: 'none' }}>
                {event.title}
              </Link>
            </h3>
            <div className="ei-muted">
              <CalendarDays size={14} style={{ verticalAlign: '-2px' }} /> {dateTime(event.starts_at)}
            </div>
            {event.description && <p style={{ margin: '0.5rem 0 0' }}>{event.description}</p>}
          </div>
          <div style={{ display: 'flex', alignItems: 'flex-start' }}>
            <EventStatusBadge status={event.status} />
          </div>
        </div>
      </div>
    </div>
  );
}

export default function Home() {
  const { user } = useAuth();
  const [data, setData] = useState<EventList | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.get<EventList>('/events').then(setData).catch((e) => setError(errorMessage(e)));
  }, [user]);

  // Seconde section : uniquement mes événements non publics (privés, en attente, etc.).
  const myNonPublicEvents = (data?.my_events ?? []).filter(
    (event) => !(data?.public_events ?? []).some((publicEvent) => publicEvent.id === event.id)
  );

  return (
    <>
      <ErrorBox message={error} />
      <h2 className="ei-section-title">Événements publics</h2>
      {data && data.public_events.length === 0 && <p className="ei-muted">Aucun événement publié pour le moment.</p>}
      {data?.public_events.map((event) => (
        <EventCard key={event.id} event={event} />
      ))}
      {user && myNonPublicEvents.some((event) => event.visibility === 'private' && event.is_organized_by_me) && (
        <>
          <h2 className="ei-section-title">Mes événements privés</h2>
          {myNonPublicEvents.map((event) => (
            <EventCard key={event.id} event={event} />
          ))}
        </>
      )}
    </>
  );
}
