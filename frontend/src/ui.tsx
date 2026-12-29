import type { ReactNode } from 'react';

export function price(cents: number): string {
  return `${(cents / 100).toFixed(2).replace('.', ',')} €`;
}

export function dateTime(iso: string | null): string {
  if (!iso) return '—';
  const date = new Date(iso);
  return date.toLocaleString('fr-FR', { dateStyle: 'medium', timeStyle: 'short' });
}

const REGISTRATION_LABELS: Record<string, { label: string; tone: string }> = {
  invited: { label: 'Invité', tone: 'ei-badge-muted' },
  pending_payment: { label: 'Paiement en attente', tone: 'ei-badge-warn' },
  pending_validation: { label: 'Validation en attente', tone: 'ei-badge-warn' },
  confirmed: { label: 'Confirmée', tone: 'ei-badge-ok' },
  rejected: { label: 'Refusée', tone: 'ei-badge-danger' },
  cancelled: { label: 'Annulée', tone: 'ei-badge-muted' },
};

const EVENT_STATUS_LABELS: Record<string, { label: string; tone: string }> = {
  pending_approval: { label: 'À approuver', tone: 'ei-badge-warn' },
  published: { label: 'Publié', tone: 'ei-badge-ok' },
  rejected: { label: 'Refusé', tone: 'ei-badge-danger' },
  archived: { label: 'Archivé', tone: 'ei-badge-muted' },
};

export function Badge({ tone, children }: { tone: string; children: ReactNode }) {
  return <span className={`ei-badge ${tone}`}>{children}</span>;
}

export function RegistrationBadge({ status }: { status: string }) {
  const info = REGISTRATION_LABELS[status] ?? { label: status, tone: 'ei-badge-muted' };
  return <Badge tone={info.tone}>{info.label}</Badge>;
}

export function EventStatusBadge({ status }: { status: string }) {
  const info = EVENT_STATUS_LABELS[status] ?? { label: status, tone: 'ei-badge-muted' };
  return <Badge tone={info.tone}>{info.label}</Badge>;
}

export function ErrorBox({ message }: { message: string | null }) {
  if (!message) return null;
  return <div className="ei-error">{message}</div>;
}

export function SuccessBox({ message }: { message: string | null }) {
  if (!message) return null;
  return <div className="ei-success">{message}</div>;
}

export function errorMessage(error: unknown): string {
  if (error instanceof Error && error.message) return error.message;
  return 'Une erreur est survenue.';
}
