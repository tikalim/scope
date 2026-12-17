// Appels à l'API : le jeton CSRF reste en mémoire (jamais en localStorage), la session est un cookie HttpOnly.
let csrf = null;
export const setCsrf = (t) => { csrf = t; };

export class ApiError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

export async function api(path, { method = 'GET', body } = {}) {
  const headers = { Accept: 'application/json' };
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  if (method !== 'GET' && csrf) headers['X-CSRF-Token'] = csrf;
  let r;
  try {
    r = await fetch(path, { method, headers, credentials: 'same-origin', cache: 'no-store',
      body: body !== undefined ? JSON.stringify(body) : undefined });
  } catch {
    throw new ApiError(0, 'Serveur injoignable');
  }
  let data = null;
  try { data = await r.json(); } catch { /* corps vide */ }
  if (!r.ok) {
    if (r.status === 401 && !path.startsWith('/api/auth/')) window.dispatchEvent(new CustomEvent('auth-required'));
    const msg = data && typeof data.detail === 'string' ? data.detail : `Erreur ${r.status}`;
    throw new ApiError(r.status, msg);
  }
  return data;
}

/** Dépôt d'un fichier en corps brut (POST, type MIME donné), métadonnées en paramètres d'adresse. */
export async function upload(path, file, type) {
  const headers = { Accept: 'application/json', 'Content-Type': type };
  if (csrf) headers['X-CSRF-Token'] = csrf;
  let r;
  try {
    r = await fetch(path, { method: 'POST', headers, credentials: 'same-origin', cache: 'no-store', body: file });
  } catch {
    throw new ApiError(0, 'Serveur injoignable');
  }
  let data = null;
  try { data = await r.json(); } catch { /* corps vide */ }
  if (!r.ok) {
    if (r.status === 401) window.dispatchEvent(new CustomEvent('auth-required'));
    throw new ApiError(r.status, data && typeof data.detail === 'string' ? data.detail : `Erreur ${r.status}`);
  }
  return data;
}

/** Téléchargement d'un fichier produit par l'API (GET, même origine). */
export async function download(path, fallbackName) {
  let r;
  try { r = await fetch(path, { credentials: 'same-origin', cache: 'no-store' }); } catch { throw new ApiError(0, 'Serveur injoignable'); }
  if (!r.ok) {
    let msg = `Erreur ${r.status}`;
    try { const d = await r.json(); if (typeof d.detail === 'string') msg = d.detail; } catch { /* corps non JSON */ }
    throw new ApiError(r.status, msg);
  }
  const blob = await r.blob();
  const m = /filename="([^"]+)"/.exec(r.headers.get('content-disposition') || '');
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = m ? m[1] : fallbackName;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 10000);
}
