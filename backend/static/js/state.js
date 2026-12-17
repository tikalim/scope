// État partagé de la page : compte connecté et référentiels (types de champs, modes de tarification, mesures…).
import { ApiError } from './api.js';
import { toast } from './dom.js';

export const state = { me: null, meta: null, urgent: 0 };
export const can = (perm) => Boolean(state.me && state.me.perms.includes(perm));

export function showError(e) {
  if (e instanceof ApiError && e.status === 401) return;
  toast(e && e.message ? e.message : 'Erreur', 'bad');
}
