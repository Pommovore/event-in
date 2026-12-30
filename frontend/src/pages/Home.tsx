import { Link } from 'react-router-dom';
import { CalendarDays } from 'lucide-react';
import { api } from '../api/client';
import type { EventList, EventOut } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { useEffect, useState } from 'react';
import { dateTime, ErrorBox, EventStatusBadge, errorMessage } from '../ui';

function EventCard({ event, mine }: { event: EventOut; mine?: boolean }) {
  const tone = mine ? 'ei-card-mine' : 'ei-card-public';
  return (
    <div className={`ei-card ${tone}`} style={{ marginBottom: '0.9rem' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: '0.75rem', flexWrap: 'wrap' }}>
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
  );
}

export default function Home() {
  const { user } = useAuth();
  const [data, setData] = useState<EventList | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.get<EventList>('/events').then(setData).catch((e) => setError(errorMessage(e)));
  }, [user]);

  const myIds = new Set((data?.my_events ?? []).map((event) => event.id));
  // Seconde section : uniquement mes événements non publics (privés, en attente, etc.).
  const myNonPublicEvents = (data?.my_events ?? []).filter(
    (event) => !(data?.public_events ?? []).some((publicEvent) => publicEvent.id === event.id)
  );

  return (
    <>
      <ErrorBox message={error} />
      <h2 className="ei-section-title">Événements publics</h2>
      {user && (
        <p className="ei-muted" style={{ fontSize: '0.85rem', marginTop: '-0.4rem' }}>
          Bord rouge : mes événements · Bord bleu : autres événements publics
        </p>
      )}
      {data && data.public_events.length === 0 && <p className="ei-muted">Aucun événement publié pour le moment.</p>}
      {data?.public_events.map((event) => (
        <EventCard key={event.id} event={event} mine={myIds.has(event.id)} />
      ))}
      {user && (
        <>
          <h2 className="ei-section-title">Mes événements - privés</h2>
          {data && myNonPublicEvents.length === 0 && (
            <p className="ei-muted">Aucun événement privé ou en attente vous concernant.</p>
          )}
          {myNonPublicEvents.map((event) => (
            <EventCard key={event.id} event={event} mine />
          ))}
        </>
      )}
    </>
  );
}
