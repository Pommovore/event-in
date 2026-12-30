// Gestion des thèmes : un fichier CSS par thème dans public/skins/, chargé dynamiquement.
// Thèmes : `dark` (défaut, référence) et `light` (mêmes géométries, couleurs claires).

export interface SkinOption {
  id: string;
  label: string;
}

export const SKINS: SkinOption[] = [
  { id: 'dark', label: 'Sombre' },
  { id: 'light', label: 'Clair' },
];

const STORAGE_KEY = 'event-...in';
const DEFAULT_SKIN = import.meta.env.VITE_DEFAULT_SKIN || 'dark';

// Anciennes valeurs de skin toujours acceptées (localStorage, VITE_DEFAULT_SKIN…).
const LEGACY_ALIASES: Record<string, string> = {
  modern: 'dark',
  classic: 'light',
};

function normalizeTheme(id: string | null | undefined): string | null {
  if (!id) return null;
  const mapped = LEGACY_ALIASES[id] ?? id;
  return SKINS.some((s) => s.id === mapped) ? mapped : null;
}

export function currentSkin(): string {
  return normalizeTheme(localStorage.getItem(STORAGE_KEY)) ?? normalizeTheme(DEFAULT_SKIN) ?? 'dark';
}

export function applySkin(id: string): void {
  const theme = normalizeTheme(id) ?? 'dark';
  localStorage.setItem(STORAGE_KEY, theme);
  const base = import.meta.env.BASE_URL.replace(/\/$/, '');
  const href = `${base}/skins/${theme}.css`;
  let link = document.getElementById('ei-skin') as HTMLLinkElement | null;
  if (!link) {
    link = document.createElement('link');
    link.id = 'ei-skin';
    link.rel = 'stylesheet';
    document.head.appendChild(link);
  }
  link.href = href;
}
