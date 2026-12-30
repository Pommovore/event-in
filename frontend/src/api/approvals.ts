// Décisions d'approbation d'événement côté administrateur (avec commentaire optionnel).

import { api } from './client';
import type { EventOut } from './types';

export type ApprovalAction = 'approve' | 'reject';

// Approuve ou refuse un événement proposé ; le commentaire/motif optionnel
// est envoyé dans le corps JSON (`comment`) et tracé dans la réponse.
export function decideEvent(
  eventId: string,
  action: ApprovalAction,
  comment?: string,
): Promise<EventOut> {
  const trimmed = comment?.trim();
  return api.post<EventOut>(`/admin/events/${eventId}/${action}`, trimmed ? { comment: trimmed } : {});
}
