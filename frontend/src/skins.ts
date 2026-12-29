// Système de skins : un fichier CSS par skin dans public/skins/, chargé dynamiquement.

export interface SkinOption {
  id: string;
  label: string;
}

export const SKINS: SkinOption[] = [
  { id: 'modern', label: 'Moderne' },
  { id: 'classic', label: 'Classique' },
];

const STORAGE_KEY = 'event-...in';
const DEFAULT_SKIN = import.meta.env.VITE_DEFAULT_SKIN || 'modern';

export function currentSkin(): string {
  const stored = localStorage.getItem(STORAGE_KEY);
  if (stored && SKINS.some((s) => s.id === stored)) return stored;
  return SKINS.some((s) => s.id === DEFAULT_SKIN) ? DEFAULT_SKIN : 'modern';
}

export function applySkin(id: string): void {
  localStorage.setItem(STORAGE_KEY, id);
  const base = import.meta.env.BASE_URL.replace(/\/$/, '');
  const href = `${base}/skins/${id}.css`;
  let link = document.getElementById('ei-skin') as HTMLLinkElement | null;
  if (!link) {
    link = document.createElement('link');
    link.id = 'ei-skin';
    link.rel = 'stylesheet';
    document.head.appendChild(link);
  }
  link.href = href;
}
