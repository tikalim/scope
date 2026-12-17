// Coque de l'application : authentification (mot de passe, MFA, changement du mot de passe temporaire), navigation par
// ancre (#/…), barre latérale, thème clair ou sombre, recherche globale (Ctrl K) et chargement des vues.
import { api, setCsrf } from './api.js';
import { $, clear, field, h, icon, toast } from './dom.js';
import { viewAccueil } from './accueil.js';
import { viewAdmin } from './admin.js';
import { viewCatalogue, viewOffre } from './catalogue.js';
import { viewClient, viewClients } from './clients.js';
import { viewContrat, viewContrats } from './contrats.js';
import { viewOnboarding } from './onboarding.js';
import { can, showError, state } from './state.js';

const main = $('#main');

const ROUTES = [
  [/^#\/$/, () => viewAccueil(main)],
  [/^#\/clients$/, () => viewClients(main)],
  [/^#\/clients\/(\d+)$/, (m) => viewClient(main, Number(m[1]))],
  [/^#\/catalogue$/, () => viewCatalogue(main)],
  [/^#\/catalogue\/(\d+)$/, (m) => viewOffre(main, Number(m[1]))],
  [/^#\/contrats$/, () => viewContrats(main)],
  [/^#\/contrats\/(\d+)$/, (m) => viewContrat(main, Number(m[1]))],
  [/^#\/onboarding$/, () => viewOnboarding(main)],
  [/^#\/admin$/, () => viewAdmin(main)],
];
const PAGES = [['#/', 'Portefeuille', 'contrats.read', 'accueil'], ['#/contrats', 'Contrats', 'contrats.read', 'contrats'],
  ['#/clients', 'Clients', 'clients.read', 'clients'], ['#/onboarding', 'Intégrer un client', 'contrats.write', 'plus'], ['#/catalogue', 'Catalogue', 'catalogue.read', 'catalogue'],
  ['#/admin', 'Administration', null, 'admin']];
const pages = () => PAGES.filter(([, , p]) => (p ? can(p) : can('users.admin') || can('audit.read')));

function nav() {
  const cur = location.hash || '#/';
  clear($('#nav'), pages().map(([href, label, , ico]) => {
    const active = href === '#/' ? cur === '#/' : cur.startsWith(href);
    return h('a', { href, class: active ? 'active' : '', 'aria-current': active ? 'page' : null }, icon(ico), h('span', { class: 'lbl', text: label }),
      href === '#/' && state.urgent ? h('span', { class: 'count', title: 'Points urgents à surveiller', text: String(state.urgent) }) : null);
  }));
}
window.addEventListener('nav-refresh', nav);

let seq = 0;
async function route() {
  if (!state.me) return;
  nav();
  const hash = location.hash || '#/';
  const mine = ++seq;
  for (const [rx, fn] of ROUTES) {
    const m = rx.exec(hash);
    if (m) {
      clear(main, h('div', { class: 'skeleton', 'aria-hidden': 'true' }), h('div', { class: 'skeleton', 'aria-hidden': 'true' }));
      try { await fn(m); } catch (e) { if (mine === seq) { clear(main, h('p', { class: 'empty', text: 'Cette page n\u2019a pas pu être chargée.' })); showError(e); } }
      main.focus({ preventScroll: true });
      window.scrollTo(0, 0);
      return;
    }
  }
  location.hash = '#/';
}

// ---------------------------------------------------------------- thème (préférence gardée dans ce navigateur)
function theme() { return document.documentElement.dataset.theme || 'light'; }
function setTheme(t, keep) {
  document.documentElement.dataset.theme = t;
  clear($('#btn-theme'), icon(t === 'dark' ? 'soleil' : 'lune'));
  if (keep) { try { localStorage.setItem('scope.theme', t); } catch { /* stockage indisponible */ } }
}
{
  let t = null;
  try { t = localStorage.getItem('scope.theme'); } catch { /* stockage indisponible */ }
  setTheme(t === 'dark' || t === 'light' ? t : (window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'), false);
}
$('#btn-theme').addEventListener('click', () => { setTheme(theme() === 'dark' ? 'light' : 'dark', true); window.dispatchEvent(new CustomEvent('theme-change')); });
clear($('#btn-logout'), icon('sortie'));
$('#btn-search').prepend(icon('recherche'));

// ---------------------------------------------------------------- recherche globale
function palette() {
  if (!state.me || document.querySelector('dialog.palette')) return;
  const input = h('input', { type: 'search', placeholder: 'Client, contrat, offre, page…', 'aria-label': 'Recherche', maxlength: 80, autocomplete: 'off' });
  const list = h('ul', { role: 'listbox' });
  const hint = h('p', { class: 'small hintline', text: '↑ ↓ pour choisir, Entrée pour ouvrir, Échap pour fermer' });
  const dlg = h('dialog', { class: 'palette' }, input, list, hint);
  let items = [], sel = 0, timer = null, n = 0;
  const LABEL = { client: 'Client', contrat: 'Contrat', offre: 'Offre', page: 'Page' };
  const draw = () => clear(list, items.length ? items.map((it, i) => h('li', { role: 'option', 'aria-selected': i === sel ? 'true' : 'false',
    onclick: () => go(i), onpointermove: () => { if (sel !== i) { sel = i; draw(); } } },
  h('span', { class: 'badge', text: LABEL[it.type] }), h('span', { text: it.titre }), it.detail ? h('span', { class: 'd', text: it.detail }) : null))
    : h('li', {}, h('span', { class: 'small', text: input.value.trim().length < 2 ? 'Tapez au moins deux caractères.' : 'Aucun résultat.' })));
  const go = (i) => { const it = items[i]; if (!it) return; dlg.close(); location.hash = it.lien; };
  const pageItems = (q) => pages().filter(([, label]) => label.toLowerCase().includes(q.toLowerCase())).map(([lien, titre]) => ({ type: 'page', titre, lien }));
  const search = async () => {
    const q = input.value.trim();
    const mine = ++n;
    let res = [];
    if (q.length >= 2) { try { res = (await api(`/api/recherche?q=${encodeURIComponent(q)}`)).resultats; } catch (e) { showError(e); } }
    if (mine !== n) return;
    items = [...res, ...pageItems(q)];
    sel = 0;
    draw();
  };
  input.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(search, 160); });
  input.addEventListener('keydown', (ev) => {
    if (ev.key === 'ArrowDown') { sel = Math.min(items.length - 1, sel + 1); draw(); ev.preventDefault(); }
    else if (ev.key === 'ArrowUp') { sel = Math.max(0, sel - 1); draw(); ev.preventDefault(); }
    else if (ev.key === 'Enter') { go(sel); ev.preventDefault(); }
    else if (ev.key === 'Escape') { dlg.close(); ev.preventDefault(); }
  });
  dlg.addEventListener('click', (ev) => { if (ev.target === dlg) dlg.close(); });
  dlg.addEventListener('close', () => dlg.remove());
  document.body.append(dlg);
  items = pageItems('');
  draw();
  dlg.showModal();
  input.focus();
}
$('#btn-search').addEventListener('click', palette);
window.addEventListener('keydown', (ev) => { if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'k') { ev.preventDefault(); palette(); } });

// ---------------------------------------------------------------- authentification
function authCard(...children) {
  $('#side').hidden = true;
  $('#shell').classList.add('anon');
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
  $('#side').hidden = false;
  $('#shell').classList.remove('anon');
  $('#who').textContent = me.username;
  $('#who-role').textContent = me.role_libelle;
  await route();
}

$('#btn-logout').addEventListener('click', async () => {
  try { await api('/api/auth/logout', { method: 'POST' }); } catch { /* session déjà fermée */ }
  state.me = null;
  state.urgent = 0;
  setCsrf(null);
  loginView();
});
window.addEventListener('hashchange', route);
window.addEventListener('auth-required', () => { state.me = null; toast('Session expirée : reconnectez-vous', 'bad'); loginView(); });

start();
