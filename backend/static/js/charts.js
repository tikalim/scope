// Graphiques SVG sans dépendance (CSP : aucun style en ligne ; couleurs portées par les classes de app.css).
// Chaque graphique a sa couche de survol (curseur + infobulle) ; le texte garde les encres de texte, jamais la couleur
// de la série.
import { h, s } from './dom.js';

function tipLayer(box) {
  const tip = h('div', { class: 'tip', hidden: true });
  box.append(tip);
  return {
    show(xPct, yPct, title, value) {
      tip.replaceChildren(h('span', { text: title }), h('b', { text: value }));
      tip.style.left = `${xPct}%`;
      tip.style.top = `${yPct}%`;
      tip.hidden = false;
    },
    hide() { tip.hidden = true; },
  };
}

function niceMax(v) {
  if (v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  for (const m of [1, 2, 2.5, 5, 10]) if (v <= m * p) return m * p;
  return 10 * p;
}

/**
 * Courbe d'une série dans le temps. points : [{ label, value (nombre ou null), proj? }] ; les points « proj » sont tracés
 * en pointillés à la suite du réel. Options : format(valeur), height, area, ref { value, label } (ligne de référence),
 * ticks (nombre d'étiquettes d'axe), describe (texte alternatif).
 */
export function lineChart(points, { format = String, width = 720, height = 220, area = true, ref = null, ticks = 6, describe = '' } = {}) {
  const W = width, H = height, L = 8, R = 8, T = 14, B = 24;
  const box = h('div', { class: 'chart' });
  const vals = points.map((p) => p.value).filter((v) => v != null);
  if (!vals.length) { box.append(h('p', { class: 'empty', text: 'Pas encore de valeur à tracer.' })); return box; }
  const max = niceMax(Math.max(...vals, ref ? ref.value : 0));
  const x = (i) => L + (points.length === 1 ? (W - L - R) / 2 : (i * (W - L - R)) / (points.length - 1));
  const y = (v) => T + (H - T - B) * (1 - v / max);
  const svg = s('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': describe });
  for (const g of [0, 0.5, 1]) {
    svg.append(s('line', { class: 'gridline', x1: L, x2: W - R, y1: y(max * g), y2: y(max * g) }));
    if (g === 1 || (g && H >= 180)) svg.append(s('text', { class: 'axis', x: L, y: y(max * g) - 4, text: format(max * g) }));
  }
  const path = (idx) => idx.map((i, k) => `${k ? 'L' : 'M'}${x(i).toFixed(1)} ${y(points[i].value).toFixed(1)}`).join(' ');
  const known = points.map((p, i) => (p.value != null ? i : -1)).filter((i) => i >= 0);
  const real = known.filter((i) => !points[i].proj);
  const proj = known.filter((i) => points[i].proj);
  if (real.length) {
    if (area && real.length > 1) {
      svg.append(s('path', { class: 'area', d: `${path(real)} L${x(real.at(-1)).toFixed(1)} ${y(0)} L${x(real[0]).toFixed(1)} ${y(0)} Z` }));
    }
    svg.append(s('path', { class: 'line', d: path(real) }));
  }
  if (proj.length) {
    const from = real.length ? [real.at(-1), ...proj] : proj;
    svg.append(s('path', { class: 'line proj', d: path(from) }));
    if (real.length) svg.append(s('line', { class: 'now', x1: x(real.at(-1)), x2: x(real.at(-1)), y1: T, y2: H - B }));
  }
  if (ref) {
    svg.append(s('line', { class: 'ref', x1: L, x2: W - R, y1: y(ref.value), y2: y(ref.value) }),
      s('text', { class: 'ref-label', x: W / 2, y: y(ref.value) - 5, 'text-anchor': 'middle', text: ref.label }));
  }
  const step = Math.max(1, Math.ceil(points.length / ticks));
  points.forEach((p, i) => {
    const last = points.length - 1;
    if ((i % step === 0 && last - i >= step * 0.6) || i === last) {
      svg.append(s('text', { class: 'axis', x: x(i), y: H - 6, 'text-anchor': i === 0 ? 'start' : (i === points.length - 1 ? 'end' : 'middle'), text: p.label }));
    }
  });
  if (real.length) svg.append(s('circle', { class: 'pt', cx: x(real.at(-1)), cy: y(points[real.at(-1)].value), r: 4 }));
  // Survol : curseur vertical sur le point le plus proche, infobulle au-dessus
  const cursor = s('line', { class: 'cursor', y1: T, y2: H - B, visibility: 'hidden' });
  const dot = s('circle', { class: 'pt', r: 4, visibility: 'hidden' });
  svg.append(cursor, dot);
  box.append(svg);
  const tip = tipLayer(box);
  const at = (clientX) => {
    const r = svg.getBoundingClientRect();
    const px = ((clientX - r.left) / r.width) * W;
    let best = known[0];
    for (const i of known) if (Math.abs(x(i) - px) < Math.abs(x(best) - px)) best = i;
    const p = points[best];
    cursor.setAttribute('x1', x(best)); cursor.setAttribute('x2', x(best)); cursor.setAttribute('visibility', 'visible');
    dot.setAttribute('cx', x(best)); dot.setAttribute('cy', y(p.value)); dot.setAttribute('visibility', 'visible');
    dot.setAttribute('class', p.proj ? 'pt proj' : 'pt');
    tip.show((x(best) / W) * 100, ((y(p.value) - 10) / H) * 100, p.proj ? `${p.title || p.label} (projection)` : (p.title || p.label), format(p.value));
  };
  const leave = () => { cursor.setAttribute('visibility', 'hidden'); dot.setAttribute('visibility', 'hidden'); tip.hide(); };
  svg.append(s('rect', { class: 'hit', x: 0, y: 0, width: W, height: H, onpointermove: (ev) => at(ev.clientX), onpointerleave: leave }));
  return box;
}

/** Barres horizontales triées (une seule teinte : la longueur porte la grandeur). items : [{ name, value, href?, note? }]. */
export function barList(items, { format = String, max = null, empty = 'Rien à afficher.' } = {}) {
  if (!items.length) return h('p', { class: 'empty', text: empty });
  const top = max ?? Math.max(...items.map((i) => i.value), 1);
  const box = h('div', { class: 'bars' });
  for (const it of items) {
    const fill = h('div', { class: 'fill' });
    fill.style.width = `${Math.max(0, Math.min(100, (it.value / top) * 100))}%`;
    box.append(h('div', { class: 'name', title: it.name }, it.href ? h('a', { href: it.href, text: it.name }) : it.name),
      h('div', { class: 'track' }, fill),
      h('div', { class: 'val' }, format(it.value), it.note ? h('small', { text: it.note }) : null));
  }
  return box;
}
