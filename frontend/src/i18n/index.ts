import { ROLE_LABELS_FR, type RoleLabelKey, type RoleLabels } from './fr';

export { ROLE_LABELS_FR };
export type { RoleLabelKey, RoleLabels };

/** Locales disponibles pour les libellés de rôles. */
export const dictionaries: Record<string, RoleLabels> = {
  fr: ROLE_LABELS_FR,
};

export const defaultLocale = 'fr';

const INVITED_PATTERN = /^invited-(.+)$/;

/**
 * Retourne le libellé français d'un rôle (d'événement ou global).
 *
 * - `invited-<statut>` devient `Invité (<libellé du statut>)`,
 *   ex. `invited-attendee` -> `Invité (Participant)`.
 * - Un rôle inconnu est retourné tel quel (fallback).
 *
 * N'affecte que l'affichage : les identifiants anglais restent utilisés
 * dans les `value` de formulaires et les payloads JSON envoyés à l'API.
 */
export function formatRoleLabel(role: string, locale: string = defaultLocale): string {
  const labels = dictionaries[locale] ?? dictionaries[defaultLocale];
  const invited = INVITED_PATTERN.exec(role);
  if (invited) {
    return `Invité (${formatRoleLabel(invited[1], locale)})`;
  }
  return labels[role as RoleLabelKey] ?? role;
}
