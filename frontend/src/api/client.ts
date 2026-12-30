// Client API typé : sous-chemin géré par BASE_URL, cookies inclus, CSRF automatique.

const API_BASE = `${import.meta.env.BASE_URL}api/v1`.replace(/\/{2,}/g, '/');

export class ApiError extends Error {
  status: number;
  detail: string;
  constructor(status: number, detail: string) {
    super(detail);
    this.status = status;
    this.detail = detail;
  }
}

let csrfToken: string | null = null;

async function fetchRaw(path: string, init: RequestInit = {}): Promise<Response> {
  return fetch(`${API_BASE}${path}`, { credentials: 'include', ...init });
}

export async function refreshCsrf(): Promise<string> {
  const res = await fetchRaw('/auth/csrf');
  if (!res.ok) throw new ApiError(res.status, 'Impossible de récupérer le jeton CSRF.');
  const data = (await res.json()) as { csrf_token: string };
  csrfToken = data.csrf_token;
  return csrfToken;
}

interface RequestOptions {
  method?: 'GET' | 'POST' | 'PATCH' | 'PUT' | 'DELETE';
  json?: unknown;
  form?: FormData;
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = options.method ?? 'GET';
  const headers: Record<string, string> = {};
  if (method !== 'GET') {
    if (!csrfToken) await refreshCsrf();
    headers['X-CSRF-Token'] = csrfToken as string;
  }
  let body: BodyInit | undefined;
  if (options.json !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(options.json);
  } else if (options.form !== undefined) {
    body = options.form; // multipart : pas de Content-Type (boundary auto)
  }

  let res = await fetchRaw(path, { method, headers, body });
  // Jeton CSRF expiré (cookie 1 h) : on en rafraîchit un et on retente une fois.
  if (res.status === 403 && method !== 'GET') {
    await refreshCsrf();
    headers['X-CSRF-Token'] = csrfToken as string;
    res = await fetchRaw(path, { method, headers, body });
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = await res.json();
      if (typeof data.detail === 'string') detail = data.detail;
      else if (Array.isArray(data.detail)) {
        detail = (data.detail as { msg?: string }[]).map((d) => d.msg ?? 'Requête invalide.').join(' ; ');
      }
    } catch {
      /* réponse sans corps JSON */
    }
    throw new ApiError(res.status, detail);
  }
  if (res.status === 204) return null as T;
  return (await res.json()) as T;
}

export const api = {
  get: <T>(path: string) => request<T>(path),
  post: <T>(path: string, json?: unknown) => request<T>(path, { method: 'POST', json: json ?? {} }),
  patch: <T>(path: string, json: unknown) => request<T>(path, { method: 'PATCH', json }),
  put: <T>(path: string, json: unknown) => request<T>(path, { method: 'PUT', json }),
  delete: <T>(path: string) => request<T>(path, { method: 'DELETE' }),
  postForm: <T>(path: string, form: FormData) => request<T>(path, { method: 'POST', form }),
};

// URL absolue d'un chemin de l'API `/api/v1` (liens directs : export CSV, etc.).
export function apiUrl(path: string): string {
  return `${API_BASE}${path}`;
}

// URL média (icône/bannière) servie par le backend, hors /api/v1.
export function mediaUrl(eventId: string, filename: string): string {
  return `${import.meta.env.BASE_URL.replace(/\/$/, '')}/media/${eventId}/${filename}`;
}

// Téléchargement authentifé (cookie de session) via blob.
export async function downloadCsv(path: string, filename: string): Promise<void> {
  const res = await fetchRaw(path);
  if (!res.ok) throw new ApiError(res.status, 'Export impossible.');
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}
