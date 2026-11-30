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
