// Construction DOM sans HTML (repris de Bleuet) : toute donnée est insérée en texte, jamais interprétée comme du HTML.
// La CSP impose Trusted Types sans politique : toute écriture HTML serait refusée par le navigateur.

export const URL_ATTRS = new Set(['href', 'src', 'action', 'formaction', 'xlink:href']);
/** Liens autorisés : chemins relatifs, ancres, http(s), blob: (téléchargements générés), images data: (QR code MFA). */
export function safeUrl(v) {
  const s = String(v).trim();
  return /^(https?:|blob:|#|\/(?![/\\])|data:image\/(png|svg\+xml);base64,)/i.test(s);
}

export function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'text') el.textContent = v;
    else if (k === 'dataset') Object.assign(el.dataset, v);
    else if (k === 'value') el.value = v;
    else if (k === 'checked') el.checked = Boolean(v);
    else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
    else if (URL_ATTRS.has(k) && !safeUrl(v)) continue;
    else el.setAttribute(k, v === true ? '' : String(v));
  }
  // Formulaire jamais soumis par le navigateur lui-même : à défaut, POST (aucune saisie dans l'adresse ni l'historique)
  if (tag === 'form' && !el.hasAttribute('method')) el.setAttribute('method', 'post');
  for (const c of children.flat(Infinity)) {
    if (c == null || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

export const $ = (sel, root = document) => root.querySelector(sel);

export function clear(el, ...nodes) {
  el.replaceChildren(...nodes.flat(Infinity).filter((n) => n != null && n !== false));
  return el;
}

export function toast(text, kind = 'ok') {
  let box = document.getElementById('toasts');
  if (!box) { box = h('div', { id: 'toasts', class: 'toasts', 'aria-live': 'polite' }); document.body.append(box); }
  const t = h('div', { class: `toast toast-${kind}`, role: kind === 'bad' ? 'alert' : 'status', text });
  box.append(t);
  setTimeout(() => t.remove(), kind === 'bad' ? 7000 : 3500);
}

const EUR = new Intl.NumberFormat('fr-FR', { style: 'currency', currency: 'EUR' });
/** Centimes entiers vers « 1 234,56 € ». */
export const eur = (cents) => (cents == null ? '—' : EUR.format(cents / 100));

/** Saisie en euros (« 1 234,56 ») vers centimes entiers, sans passer par un flottant ; null si illisible. */
export function toCents(text) {
  const s = String(text ?? '').replace(/[\s€]/g, '').replace(',', '.');
  const m = /^(\d{1,9})(?:\.(\d{1,2}))?$/.exec(s);
  if (!m) return null;
  return Number(m[1]) * 100 + Number((m[2] || '').padEnd(2, '0'));
}
/** Centimes vers saisie en euros (« 1234,56 »). */
export const centsInput = (c) => (c == null ? '' : `${Math.floor(c / 100)},${String(c % 100).padStart(2, '0')}`);

export const fmtDate = (ts) => (ts ? new Date(ts * 1000).toLocaleString('fr-FR') : '');
export const today = () => new Date().toISOString().slice(0, 10);

/** Champ libellé + contrôle. */
export const field = (label, control, hint) => h('label', { class: 'field' }, h('span', { class: 'field-label', text: label }), control,
  hint ? h('span', { class: 'hint', text: hint }) : null);

export function button(text, onclick, cls = '') {
  return h('button', { type: 'button', class: cls, onclick, text });
}

export function select(options, value, attrs = {}) {
  const el = h('select', attrs);
  for (const [v, label] of options) el.append(h('option', { value: v, text: label }));
  if (value != null) el.value = value;
  return el;
}

export function badge(text, kind = '') { return h('span', { class: `badge ${kind}`, text }); }

/** Tableau simple : colonnes [[titre, (ligne) => contenu]]. */
export function table(cols, rows, { empty = 'Aucun élément', onrow } = {}) {
  if (!rows.length) return h('p', { class: 'empty', text: empty });
  return h('table', { class: 'grid' },
    h('thead', {}, h('tr', {}, cols.map(([t]) => h('th', { text: t })))),
    h('tbody', {}, rows.map((r) => h('tr', { class: onrow ? 'clickable' : '', onclick: onrow ? () => onrow(r) : null },
      cols.map(([, f]) => { const v = f(r); return h('td', {}, v instanceof Node ? v : (v ?? '')); })))));
}

/** Boîte de dialogue modale native (<dialog>) ; renvoie une promesse résolue à la fermeture. */
export function modal(title, body, actions) {
  const dlg = h('dialog', { class: 'modal' }, h('h2', { text: title }), body, h('div', { class: 'actions' }, actions));
  document.body.append(dlg);
  dlg.addEventListener('close', () => dlg.remove());
  dlg.showModal();
  return dlg;
}

// ---------------------------------------------------------------- SVG, icônes, nombres, tableau triable
const SVG_NS = 'http://www.w3.org/2000/svg';
/** Élément SVG (même règle que h() : attributs et texte, jamais de HTML). */
export function s(tag, attrs = {}, ...children) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === 'text') el.textContent = v;
    else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
    else if (URL_ATTRS.has(k)) continue;
    else el.setAttribute(k, String(v));
  }
  for (const c of children.flat(Infinity)) if (c != null && c !== false) el.append(c);
  return el;
}

const ICONS = {
  accueil: 'M3 11.5 12 4l9 7.5M5.5 10v9.5h13V10M10 19.5v-5h4v5',
  contrats: 'M7 3.5h7l4 4v13H7zM14 3.5v4h4M9.5 12h6M9.5 15.5h6',
  clients: 'M4 20.5v-13l8-4 8 4v13M9 20.5v-5h6v5M9 9.5h.01M15 9.5h.01M9 12.5h.01M15 12.5h.01',
  catalogue: 'M4 6.5 12 3l8 3.5-8 3.5zM4 6.5v10.5l8 3.5 8-3.5V6.5M12 10v10.5',
  admin: 'M12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1M16.6 16.6l2.1 2.1M5.3 18.7l2.1-2.1M16.6 7.4l2.1-2.1',
  recherche: 'M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13M15.5 15.5 20 20',
  soleil: 'M12 7.5a4.5 4.5 0 1 0 0 9 4.5 4.5 0 0 0 0-9M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.5 5.5 7 7M17 17l1.5 1.5M5.5 18.5 7 17M17 7l1.5-1.5',
  lune: 'M19.5 14.5A8 8 0 0 1 9.5 4.5a8 8 0 1 0 10 10',
  sortie: 'M14 4.5h5v15h-5M10 8l-4 4 4 4M6 12h10',
  plus: 'M12 3.5a8.5 8.5 0 1 0 0 17 8.5 8.5 0 0 0 0-17M12 8v8M8 12h8',
};
export function icon(name) {
  return s('svg', { class: 'ico', viewBox: '0 0 24 24', 'aria-hidden': 'true' }, s('path', { d: ICONS[name] || '' }));
}

/** Nombre lisible (« 1 234,5 ») ; « — » si inconnu. */
export const num = (v, unit = '') => (v == null || v === '' ? '—' : `${Number(v).toLocaleString('fr-FR', { maximumFractionDigits: 2 })}${unit}`);
const EUR0 = new Intl.NumberFormat('fr-FR', { style: 'currency', currency: 'EUR', maximumFractionDigits: 0 });
/** Centimes vers euros sans décimales (« 12 340 € ») pour les vues d'ensemble. */
export const eur0 = (cents) => (cents == null ? '—' : EUR0.format(Math.round(cents / 100)));
/** Date ISO « 2026-03-01 » vers « 01/03/2026 ». */
export const dateFr = (iso) => (iso ? `${iso.slice(8, 10)}/${iso.slice(5, 7)}/${iso.slice(0, 4)}` : '—');

/** Tableau triable et filtrable. Colonnes : { titre, cell(ligne), sort?(ligne) → valeur de tri, text?(ligne) → texte cherché,
 *  right? }. Options : empty, onrow, search (texte d'aide du champ de recherche), tools (éléments à gauche), sortBy, desc. */
export function dataTable(cols, rows, { empty = 'Aucun élément', onrow, search, tools, sortBy = null, desc = false } = {}) {
  const st = { q: '', by: sortBy, desc };
  const wrap = h('div', { class: 'table-wrap' });
  const count = h('span', { class: 'small count' });
  const norm = (v) => String(v ?? '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
  const textOf = (r) => norm(cols.map((c) => (c.text ? c.text(r) : (c.sort ? c.sort(r) : ''))).join(' '));
  const render = () => {
    let list = st.q ? rows.filter((r) => textOf(r).includes(norm(st.q))) : rows.slice();
    if (st.by != null && cols[st.by].sort) {
      const f = cols[st.by].sort;
      list.sort((a, b) => {
        const x = f(a), y = f(b);
        if (x == null && y == null) return 0;
        if (x == null) return 1;
        if (y == null) return -1;
        const d = typeof x === 'number' && typeof y === 'number' ? x - y : String(x).localeCompare(String(y), 'fr', { numeric: true });
        return st.desc ? -d : d;
      });
    }
    count.textContent = st.q ? `${list.length} sur ${rows.length}` : `${rows.length}`;
    if (!list.length) { clear(wrap, h('p', { class: 'empty', text: rows.length ? 'Aucun résultat pour cette recherche.' : empty })); return; }
    clear(wrap, h('table', { class: 'grid' },
      h('thead', {}, h('tr', {}, cols.map((c, i) => h('th', { class: c.right ? 'r' : '', 'aria-sort': st.by === i ? (st.desc ? 'descending' : 'ascending') : null },
        c.sort ? h('button', { type: 'button', onclick: () => { st.desc = st.by === i ? !st.desc : Boolean(c.right); st.by = i; render(); } },
          c.titre, st.by === i ? (st.desc ? ' ↓' : ' ↑') : '') : c.titre)))),
      h('tbody', {}, list.map((r) => h('tr', { class: onrow ? 'clickable' : '', tabindex: onrow ? 0 : null,
        onclick: onrow ? () => onrow(r) : null, onkeydown: onrow ? (ev) => { if (ev.key === 'Enter') onrow(r); } : null },
      cols.map((c) => { const v = c.cell(r); return h('td', { class: c.right ? 'r' : '' }, v instanceof Node ? v : (v ?? '')); }))))));
  };
  const input = search ? h('input', { type: 'search', placeholder: search, 'aria-label': search, oninput: (ev) => { st.q = ev.target.value; render(); } }) : null;
  render();
  return h('div', {}, (input || tools) ? h('div', { class: 'table-tools' }, input, tools, count) : null, wrap);
}
