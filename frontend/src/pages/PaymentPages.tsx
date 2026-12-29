import { useEffect, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { api } from '../api/client';
import type { PaymentStatus } from '../api/types';
import { ErrorBox, price, RegistrationBadge, errorMessage } from '../ui';

export function PaymentReturnPage() {
  const { slug } = useParams<{ slug: string }>();
  const [params] = useSearchParams();
  const [status, setStatus] = useState<PaymentStatus | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!slug) return;
    const checkout = params.get('checkoutIntentId') ?? params.get('checkout_intent_id');
    const query = checkout ? `?checkout_intent_id=${encodeURIComponent(checkout)}` : '';
    api
      .get<PaymentStatus>(`/events/${slug}/payment/status${query}`)
      .then(setStatus)
      .catch((e) => setError(errorMessage(e)));
  }, [slug, params]);

  return (
    <div className="ei-card" style={{ maxWidth: 560, margin: '2rem auto' }}>
      <h2 style={{ marginTop: 0 }}>Retour de paiement</h2>
      <ErrorBox message={error} />
      {status && (
        <>
          <p>
            Statut de votre inscription : <RegistrationBadge status={status.registration_status} />
          </p>
          <p className="ei-muted">
            Due : {price(status.amount_due_cents)} · Payé : {price(status.amount_paid_cents)}
          </p>
          <p>{status.message}</p>
        </>
      )}
      <Link to={`/events/${slug}`}>← Retour à l'événement</Link>
    </div>
  );
}

export function PaymentBackPage() {
  const { slug } = useParams<{ slug: string }>();
  return (
    <div className="ei-card" style={{ maxWidth: 560, margin: '2rem auto' }}>
      <h2 style={{ marginTop: 0 }}>Retour intermédiaire</h2>
      <p className="ei-muted">Vous pouvez fermer cette fenêtre ou revenir à l'événement.</p>
      <Link to={`/events/${slug}`}>← Retour à l'événement</Link>
    </div>
  );
}

export function PaymentErrorPage() {
  const { slug } = useParams<{ slug: string }>();
  return (
    <div className="ei-card" style={{ maxWidth: 560, margin: '2rem auto' }}>
      <h2 style={{ marginTop: 0 }}>Paiement non abouti</h2>
      <p className="ei-muted">Le paiement a été annulé ou a échoué. Aucun montant n'a été débité.</p>
      <Link to={`/events/${slug}`}>← Réessayer depuis l'événement</Link>
    </div>
  );
}
