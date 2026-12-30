// Types miroir des schémas Pydantic de l'API `/api/v1` (contrat Lot 7).

export interface Identity {
  channel: string;
  identifier: string;
  verified_at: string | null;
}

export interface User {
  id: string;
  global_role: string;
  display_name: string | null;
  is_active: boolean;
  created_at: string;
  identities: Identity[];
}

export interface EventOut {
  id: string;
  slug: string;
  title: string;
  description: string | null;
  starts_at: string | null;
  ends_at: string | null;
  visibility: string;
  status: string;
  created_by: string;
  approved_by: string | null;
  manual_validation_only: boolean;
  created_at: string;
  updated_at: string;
  max_registrations: number | null;
  active_registrations_count: number;
  is_organized_by_me: boolean;
  my_roles: string[];
  my_registration_status: string | null;
  // Présent uniquement sur les réponses d'approbation/refus (`ApprovalDecisionOut`).
  decision_comment?: string | null;
}

export interface PricingTier {
  id: string;
  name: string;
  description: string | null;
  price_cents: number;
  is_active: boolean;
  sort_order: number;
}

// Palier tarifaire fourni à la création d'événement (prix en centimes).
export interface PricingTierInput {
  name: string;
  price_cents: number;
}

export interface FormField {
  key: string;
  label: string;
  type: 'text' | 'textarea' | 'number' | 'email' | 'select' | 'checkbox' | 'date';
  required: boolean;
  options: string[];
}

export interface Registration {
  id: string;
  event_id: string;
  user_id: string;
  pricing_tier_id: string | null;
  status: string;
  form_answers: Record<string, unknown>;
  amount_due_cents: number;
  amount_paid_cents: number;
  decided_by: string | null;
  created_at: string;
  updated_at: string;
}

export interface RegistrationAdmin extends Registration {
  email: string | null;
  display_name: string | null;
  roles: string[];
}

// Stats agrégées renvoyées avec la liste des participants (`RegistrationListOut.stats`).
export interface RegistrationStats {
  total_registrations: number;
  confirmed_count: number;
  total_paid_cents: number;
  average_paid_cents: number;
}

export interface RegistrationList {
  registrations: RegistrationAdmin[];
  stats: RegistrationStats;
}

export interface EventList {
  public_events: EventOut[];
  my_events: EventOut[];
}

export interface EventDetail {
  event: EventOut;
  pricing_tiers: PricingTier[];
  form_schema: FormField[];
  theme_config: Record<string, string>;
  roles: string[];
  registration: Registration | null;
  amount_locked: boolean;
}

export interface AdminUser extends User {
  email: string | null;
}

export interface AdminDashboard {
  events: EventOut[];
  is_super_admin: boolean;
  is_admin: boolean;
}

export interface Approval {
  event: EventOut;
  creator_email: string | null;
}

export interface AdminEventDetail {
  event: EventOut;
  pricing_tiers: PricingTier[];
  form_schema: Record<string, unknown>[];
  theme_config: Record<string, string>;
}

export interface PayResult {
  checkout_id: string;
  checkout_url: string;
  amount_cents: number;
}

export interface PaymentStatus {
  registration_status: string;
  amount_due_cents: number;
  amount_paid_cents: number;
  checkout_intent_id: string | null;
  payment_status: string | null;
  message: string;
}

export interface InviteResult {
  user_id: string;
  email: string;
  is_new_user: boolean;
  registration_status: string;
}

export interface ThemeConfig {
  primary_color?: string | null;
  bg_color?: string | null;
  text_color?: string | null;
  logo_filename?: string | null;
  banner_filename?: string | null;
}

// Acquittement de `DELETE /admin/events/{id}` : titre conservé pour l'écran de confirmation.
export interface EventDeleted {
  ok: boolean;
  deleted_event_id: string;
  title: string;
}
