// Coque de l'application : authentification (mot de passe, MFA, changement du mot de passe temporaire), navigation par
// ancre (#/…) et chargement des vues.
import { api, setCsrf } from './api.js';
import { $, clear, field, h, toast } from './dom.js';
import { viewAdmin } from './admin.js';
import { viewCatalogue, viewOffre } from './catalogue.js';
import { viewClient, viewClients } from './clients.js';
import { viewContrat, viewContrats } from './contrats.js';
import { can, showError, state } from './state.js';

const main = $('#main');

const ROUTES = [
  [/^#\/clients$/, () => viewClients(main)],
  [/^#\/clients\/(\d+)$/, (m) => viewClient(main, Number(m[1]))],
  [/^#\/catalogue$/, () => viewCatalogue(main)],
  [/^#\/catalogue\/(\d+)$/, (m) => viewOffre(main, Number(m[1]))],
  [/^#\/contrats$/, () => viewContrats(main)],
  [/^#\/contrats\/(\d+)$/, (m) => viewContrat(main, Number(m[1]))],
  [/^#\/admin$/, () => viewAdmin(main)],
];

function nav() {
  const items = [['#/contrats', 'Contrats', 'contrats.read'], ['#/clients', 'Clients', 'clients.read'],
    ['#/catalogue', 'Catalogue', 'catalogue.read'], ['#/admin', 'Administration', null]];
  const adminVisible = can('users.admin') || can('audit.read');
  clear($('#nav'), items.filter(([, , p]) => (p ? can(p) : adminVisible)).map(([href, label]) =>
    h('a', { href, text: label, class: location.hash.startsWith(href) ? 'active' : '' })));
}

async function route() {
  if (!state.me) return;
  nav();
  const hash = location.hash || '#/contrats';
  for (const [rx, fn] of ROUTES) {
    const m = rx.exec(hash);
    if (m) {
      try { await fn(m); } catch (e) { showError(e); }
      main.focus();
      return;
    }
  }
  location.hash = '#/contrats';
}

// ---------------------------------------------------------------- authentification
function authCard(...children) {
  $('#topbar').hidden = true;
  clear(main, h('div', { class: 'auth' }, h('div', { class: 'auth-card' },
    h('div', { class: 'brand brand-lg' }, h('span', { class: 'brand-mark', text: 'S' }), 'SCOPE'),
    h('p', { class: 'tagline', text: 'Contrats, offres et rentabilité des services managés' }), ...children)));
}

function loginView() {
  const user = h('input', { name: 'username', autocomplete: 'username', required: true, maxlength: 64 });
  const pw = h('input', { name: 'password', type: 'password', autocomplete: 'current-password', required: true, maxlength: 256 });
  const form = h('form', { class: 'stack', onsubmit: async (ev) => {
    ev.preventDefault();
    try {
      const r = await api('/api/auth/login', { method: 'POST', body: { username: user.value, password: pw.value } });
      setCsrf(r.csrf);
      mfaView(r.enrol);
    } catch (e) { toast(e.message, 'bad'); }
  } }, h('h1', { text: 'Connexion' }), field('Identifiant', user), field('Mot de passe', pw),
  h('button', { type: 'submit', class: 'primary', text: 'Se connecter' }));
  authCard(form);
  user.focus();
}

async function mfaView(enrol) {
  const code = h('input', { name: 'code', inputmode: 'numeric', pattern: '\\d{6}', maxlength: 6, required: true, autocomplete: 'one-time-code' });
  const enrolBox = h('div', { class: 'stack' });
  if (enrol) {
    try {
      const r = await api('/api/auth/mfa/enrol');
      enrolBox.append(h('p', { text: 'Première connexion : scannez ce code avec votre application d’authentification.' }),
        h('img', { src: r.qr, alt: 'QR code d’enrôlement', width: 200, height: 200, class: 'qr' }),
        h('p', { class: 'small' }, 'Saisie manuelle : ', h('code', { text: r.secret })));
    } catch (e) { toast(e.message, 'bad'); }
  }
  const form = h('form', { class: 'stack', autocomplete: 'off', onsubmit: async (ev) => {
    ev.preventDefault();
    try {
      const r = await api('/api/auth/mfa', { method: 'POST', body: { code: code.value } });
      setCsrf(r.csrf);
      await start();
    } catch (e) { toast(e.message, 'bad'); code.value = ''; }
  } }, h('h1', { text: 'Vérification en deux étapes' }), enrolBox, field('Code à 6 chiffres', code),
  h('button', { type: 'submit', class: 'primary', text: 'Valider le code' }));
  authCard(form);
  code.focus();
}

function passwordView() {
  const cur = h('input', { type: 'password', autocomplete: 'current-password', required: true, maxlength: 256 });
  const n1 = h('input', { type: 'password', autocomplete: 'new-password', required: true, maxlength: 256, minlength: 14 });
  const n2 = h('input', { type: 'password', autocomplete: 'new-password', required: true, maxlength: 256, minlength: 14 });
  const form = h('form', { class: 'stack', onsubmit: async (ev) => {
    ev.preventDefault();
    if (n1.value !== n2.value) { toast('Les deux saisies diffèrent', 'bad'); return; }
    try {
      await api('/api/auth/password', { method: 'POST', body: { current: cur.value, new: n1.value } });
      toast('Mot de passe changé');
      await start();
    } catch (e) { toast(e.message, 'bad'); }
  } }, h('h1', { text: 'Nouveau mot de passe' }),
  h('p', { class: 'small', text: '14 caractères au moins, trois types parmi minuscules, majuscules, chiffres et symboles.' }),
  field('Mot de passe actuel (temporaire)', cur), field('Nouveau mot de passe', n1), field('Confirmation', n2),
  h('button', { type: 'submit', class: 'primary', text: 'Changer le mot de passe' }));
  authCard(form);
}

async function start() {
  let me;
  try { me = await api('/api/auth/me'); } catch { state.me = null; loginView(); return; }
  setCsrf(me.csrf);
  if (!me.mfa_ok) { mfaView(!me.mfa_enabled); return; }
  if (me.must_change_pw) { passwordView(); return; }
  state.me = me;
  state.meta = await api('/api/meta');
  $('#topbar').hidden = false;
  $('#who').textContent = `${me.username} · ${me.role_libelle}`;
  await route();
}

$('#btn-logout').addEventListener('click', async () => {
  try { await api('/api/auth/logout', { method: 'POST' }); } catch { /* session déjà fermée */ }
  state.me = null;
  setCsrf(null);
  loginView();
});
window.addEventListener('hashchange', route);
window.addEventListener('auth-required', () => { state.me = null; toast('Session expirée : reconnectez-vous', 'bad'); loginView(); });

start();
