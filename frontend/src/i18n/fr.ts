/**
 * Dictionnaire français des libellés de rôles.
 *
 * Les clés sont les identifiants techniques (anglais) utilisés par l'API ;
 * les valeurs sont les libellés affichés à l'utilisateur.
 */
export const ROLE_LABELS_FR = {
  attendee: 'Participant',
  crew: 'Organisateur',
  volunteer: 'Bénévole',
  'event-admin': "Administrateur d'événement",
  user: 'Utilisateur',
  admin: 'Administrateur',
  'super-admin': 'Super-administrateur',
} as const;

/** Identifiants de rôles connus (clés du dictionnaire). */
export type RoleLabelKey = keyof typeof ROLE_LABELS_FR;

/** Forme attendue d'un dictionnaire de libellés de rôles pour une locale donnée. */
export type RoleLabels = Record<RoleLabelKey, string>;
