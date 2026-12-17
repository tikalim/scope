// Administration : comptes locaux (création, rôle, désactivation, réinitialisation) et journal d'audit.
import { api } from './api.js';
import { badge, button, clear, field, fmtDate, h, modal, select, table, toast } from './dom.js';
import { can, showError, state } from './state.js';

export async function viewAdmin(main) {
  const parts = [h('h1', { text: 'Administration' })];
  if (can('users.admin')) parts.push(await usersSection(main), await emetteurSection(main), await bleuetSection(main));
  if (can('audit.read')) parts.push(await auditSection());
  clear(main, parts);
}

const roles = () => Object.entries(state.meta.roles).map(([k, r]) => [k, r.libelle]);

function showPassword(user, pw) {
  const dlg = modal(`Mot de passe temporaire de ${user}`, h('div', { class: 'stack' },
    h('p', { text: 'À transmettre par un canal sûr. Il ne sera plus affiché ; il devra être changé à la première connexion, avec l’enrôlement MFA.' }),
    h('code', { class: 'secret', text: pw })), [button('J’ai noté le mot de passe', () => dlg.close(), 'primary')]);
}

async function usersSection(main) {
  const { users } = await api('/api/admin/users');
  const user = h('input', { maxlength: 64, placeholder: 'identifiant', autocomplete: 'off' });
  const role = select(roles(), 'commerce');
  return h('section', { class: 'card stack' }, h('h2', { text: 'Comptes' }),
    h('div', { class: 'row' }, user, role, button('Créer le compte', async () => {
      try {
        const r = await api('/api/admin/users', { method: 'POST', body: { username: user.value, role: role.value } });
        showPassword(r.user.username, r.temp_password);
        await viewAdmin(main);
      } catch (e) { showError(e); }
    }, 'primary')),
    table([
      ['Compte', (u) => u.username],
      ['Rôle', (u) => state.meta.roles[u.role]?.libelle || u.role],
      ['État', (u) => [badge(u.active ? 'Actif' : 'Désactivé', u.active ? 'ok' : 'muted'), u.locked ? badge('Verrouillé', 'warn') : null,
        !u.mfa_enabled ? badge('MFA à enrôler', 'warn') : null]],
      ['Dernière connexion', (u) => fmtDate(u.last_login) || '—'],
      ['', (u) => (u.username === state.me.username ? '' : h('div', { class: 'actions' },
        button('Modifier', () => editUser(main, u), 'ghost small'),
        button('Réinitialiser', async () => {
          if (!window.confirm(`Réinitialiser le mot de passe et la MFA de ${u.username} ?`)) return;
          try { const r = await api(`/api/admin/users/${u.id}/reset`, { method: 'POST' }); showPassword(u.username, r.temp_password); await viewAdmin(main); } catch (e) { showError(e); }
        }, 'ghost small')))],
    ], users));
}

function editUser(main, u) {
  const role = select(roles(), u.role);
  const active = h('input', { type: 'checkbox', checked: u.active });
  const dlg = modal(`Compte ${u.username}`, h('div', { class: 'stack' }, field('Rôle', role), h('label', { class: 'check' }, active, 'Compte actif')), [
    button('Annuler', () => dlg.close(), 'ghost'),
    button('Enregistrer', async () => {
      try {
        await api(`/api/admin/users/${u.id}`, { method: 'PUT', body: { role: role.value, active: active.checked } });
        dlg.close();
        toast('Compte modifié');
        await viewAdmin(main);
      } catch (e) { showError(e); }
    }, 'primary')]);
}

async function auditSection() {
  const q = h('input', { maxlength: 100, placeholder: 'action ou compte' });
  const box = h('div');
  let items = [];
  const load = async (more = false) => {
    const before = more && items.length ? `&before=${items[items.length - 1].id}` : '';
    const r = await api(`/api/audit?limit=100&q=${encodeURIComponent(q.value)}${before}`);
    items = more ? items.concat(r.items) : r.items;
    clear(box, table([
      ['Date', (a) => fmtDate(a.ts)], ['Compte', (a) => a.username || ''], ['Action', (a) => h('code', { text: a.action })],
      ['Résultat', (a) => badge(a.outcome, a.outcome === 'ok' ? 'ok' : 'warn')], ['Adresse', (a) => a.ip || ''],
      ['Détail', (a) => h('span', { class: 'small', text: JSON.stringify(a.detail).slice(0, 200) })],
    ], items, { empty: 'Aucune ligne' }), r.items.length === 100 ? button('Plus ancien', () => load(true).catch(showError), 'ghost') : null);
  };
  await load();
  return h('section', { class: 'card stack' }, h('h2', { text: 'Journal d’audit' }),
    h('div', { class: 'row' }, q, button('Filtrer', () => load().catch(showError))), box);
}

// Liaison avec Bleuet (lot 3) : SCOPE lit les mesures de ses clients chez Bleuet ; la clé n'est jamais réaffichée.
async function bleuetSection(main) {
  const v = await api('/api/admin/bleuet');
  const url = h('input', { value: v.url || '', maxlength: 300, placeholder: 'https://bleuet.exemple:8443', class: 'w-wide' });
  const key = h('input', { type: 'password', maxlength: 80, autocomplete: 'off',
    placeholder: v.cle ? `clé enregistrée (${v.cle_prefixe}…) : laisser vide pour la garder` : 'bk_…' });
  const ca = h('textarea', { rows: 3, maxlength: 20000, placeholder: v.ca ? 'AC enregistrée : laisser vide pour la retirer' : 'AC privée (PEM), facultatif' });
  const actif = h('input', { type: 'checkbox', checked: v.actif });
  const e = v.etat || {};
  const etat = e.dernier_essai
    ? `Dernière relève : ${e.dernier_succes ? fmtDate(e.dernier_succes) : 'jamais réussie'}${e.erreur ? ` · erreur au dernier essai (${fmtDate(e.dernier_essai)}) : ${e.erreur}` : ` · ${e.clients ?? 0} client(s), ${e.inconnus ?? 0} inconnu(s) de SCOPE`}`
    : 'Aucune relève pour l\u2019instant.';
  return h('section', { class: 'card stack' }, h('h2', { text: 'Liaison avec Bleuet' }),
    h('p', { class: 'small', text: 'SCOPE lit une fois par jour les mesures de ses clients chez Bleuet (route /api/mesures/v1), avec une clé d\u2019API de Bleuet portant le droit « Mesures pour SCOPE ». Changer l\u2019adresse ou l\u2019AC impose de ressaisir la clé.' }),
    field('Adresse de Bleuet', url), field('Clé d\u2019API', key), field('AC privée', ca), h('label', { class: 'check' }, actif, 'Relève quotidienne active'),
    h('div', { class: 'actions' },
      button('Enregistrer', async () => {
        try { await api('/api/admin/bleuet', { method: 'PUT', body: { url: url.value, key: key.value, ca_pem: ca.value, actif: actif.checked } }); toast('Liaison enregistrée'); await viewAdmin(main); } catch (err) { showError(err); }
      }, 'primary'),
      button('Relever maintenant (7 jours)', async () => {
        try { const r = await api('/api/admin/bleuet/releve?jours=7', { method: 'POST' }); toast(r.etat.erreur ? r.etat.erreur : 'Mesures relevées', r.etat.erreur ? 'bad' : 'ok'); await viewAdmin(main); } catch (err) { showError(err); }
      })),
    h('p', { class: e.erreur ? 'warn' : 'small', text: etat }));
}

// Émetteur des PDF générés (contrats, puis propositions commerciales)
async function emetteurSection(main) {
  const { emetteur: e } = await api('/api/admin/documents');
  const rs = h('input', { value: e.raison_sociale, maxlength: 200, class: 'w-wide' });
  const adresse = h('textarea', { rows: 2, maxlength: 600, value: e.adresse });
  const mentions = h('input', { value: e.mentions, maxlength: 600, class: 'w-wide', placeholder: 'forme sociale, capital, RCS…' });
  return h('section', { class: 'card stack' }, h('h2', { text: 'Émetteur des documents PDF' }),
    h('p', { class: 'small', text: 'En-tête et pied de page des contrats et avenants générés par SCOPE.' }),
    field('Raison sociale', rs), field('Adresse', adresse), field('Mentions de pied de page', mentions),
    h('div', { class: 'actions' }, button('Enregistrer', async () => {
      try { await api('/api/admin/documents', { method: 'PUT', body: { raison_sociale: rs.value, adresse: adresse.value, mentions: mentions.value } }); toast('Émetteur enregistré'); await viewAdmin(main); } catch (err) { showError(err); }
    }, 'primary')));
}
