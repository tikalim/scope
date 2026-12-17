// Portefeuille : vue d'ensemble pour la direction (revenu récurrent, évolution, poids des clients et des services), le
// commerce (préavis, fins de contrat, dépassements) et le pilotage du service (souscrit / mesuré, mesures absentes).
import { api } from './api.js';
import { barList, lineChart } from './charts.js';
import { button, clear, dateFr, eur, eur0, fmtDate, h } from './dom.js';
import { can, state } from './state.js';

const MOIS = new Intl.DateTimeFormat('fr-FR', { month: 'short', year: '2-digit' });
const MOIS_LONG = new Intl.DateTimeFormat('fr-FR', { month: 'long', year: 'numeric' });
const moisDe = (ym) => new Date(Number(ym.slice(0, 4)), Number(ym.slice(5, 7)) - 1, 1);
const signe = (c) => `${c > 0 ? '+' : (c < 0 ? '−' : '')}${eur0(Math.abs(c))}`;

const FILTRES = [
  ['tout', 'Tout', null],
  ['commerce', 'Commerce', ['preavis', 'fin', 'depassement', 'sous_utilisation', 'client_sans_contrat']],
  ['pilotage', 'Pilotage du service', ['depassement', 'sous_utilisation', 'sans_mesure']],
  ['contrats', 'Suivi des contrats', ['signe_manquant', 'brouillon_ancien', 'preavis', 'fin']],
];
const GRAVITE = { haute: 'Urgent', moyenne: 'À traiter', info: 'À savoir' };

export async function viewAccueil(main) {
  const p = await api('/api/portefeuille');
  state.urgent = p.a_surveiller.filter((x) => x.gravite === 'haute').length;
  window.dispatchEvent(new CustomEvent('nav-refresh'));
  const k = p.indicateurs;
  const head = h('div', { class: 'page-head' }, h('h1', { text: 'Portefeuille' }),
    h('div', { class: 'actions' }, button('Imprimer', () => window.print(), 'ghost')));
  const lede = h('p', { class: 'lede', text: `Contrats de services managés au ${dateFr(p.au)}. Montants hors taxes.` });
  if (!k.contrats.en_vigueur && !k.contrats.brouillon && !k.contrats.resilie && !k.contrats.echu) {
    clear(main, head, lede, demarrage());
    return;
  }
  clear(main, head, lede, hero(p), tiles(p),
    h('div', { class: 'split section-gap' },
      surveiller(p),
      h('div', { class: 'split-col' }, echeances(p), statuts(k))),
    h('div', { class: 'split section-gap' },
      h('section', { class: 'card' }, h('h2', { text: 'Revenu récurrent par client' }),
        barList(p.par_client.slice(0, 10).map((c) => ({ name: c.client, value: c.rrm_cents, href: can('clients.read') ? `#/clients/${c.client_id}` : null,
          note: k.rrm_cents ? `${Math.round((c.rrm_cents * 100) / k.rrm_cents)} %` : '' })), { format: eur0, empty: 'Aucun contrat en vigueur.' }),
        p.par_client.length > 10 ? h('p', { class: 'small', text: `Les 10 premiers sur ${p.par_client.length} clients sous contrat.` }) : null),
      h('section', { class: 'card' }, h('h2', { text: 'Revenu récurrent par service' }),
        barList(p.par_service.slice(0, 10).map((g) => ({ name: g.kind === 'option' ? `${g.libelle} (option)` : g.libelle, value: g.rrm_cents,
          note: `${g.clients} client${g.clients > 1 ? 's' : ''}` })), { format: eur0, empty: 'Aucune ligne de contrat en vigueur.' }))),
    mouvements(p));
}

function demarrage() {
  const etape = (n, titre, texte, href, perm) => h('li', {}, h('strong', { text: titre }), ' — ', texte, ' ',
    can(perm) ? h('a', { href, text: 'Ouvrir' }) : null);
  return h('section', { class: 'card stack' }, h('h2', { text: 'Le portefeuille est vide' }),
    h('p', { text: 'La vue d’ensemble se remplit dès le premier contrat. Une fois le catalogue publié, l’assistant « Intégrer un client » enchaîne la fiche et le contrat.' }),
    can('contrats.write') ? h('div', { class: 'actions' }, button('Intégrer un client', () => { location.hash = '#/onboarding'; }, 'primary')) : null,
    h('ol', {},
      etape(1, 'Catalogue', 'décrire un service socle, ses paramètres et son tarif, puis le publier.', '#/catalogue', 'catalogue.read'),
      etape(2, 'Client', 'créer la fiche avec son identifiant Bleuet (data_stream.namespace).', '#/clients', 'clients.read'),
      etape(3, 'Contrat', 'saisir les lignes, vérifier le prix calculé et mettre en vigueur.', '#/contrats', 'contrats.read')));
}

function hero(p) {
  const k = p.indicateurs;
  const d12 = k.rrm_cents - k.rrm_il_y_a_12_mois_cents;
  const d6 = k.rrm_dans_6_mois_cents - k.rrm_cents;
  const points = p.evolution.map((e) => ({ label: MOIS.format(moisDe(e.mois)), title: MOIS_LONG.format(moisDe(e.mois)), value: e.rrm_cents, proj: e.projection }));
  return h('section', { class: 'card hero' },
    h('div', { class: 'hero-figure' },
      h('span', { class: 'label', text: 'Revenu récurrent mensuel' }),
      h('span', { class: 'value', text: eur0(k.rrm_cents) }),
      h('span', { class: `delta ${d12 > 0 ? 'up' : (d12 < 0 ? 'down' : '')}`, text: d12 === 0 ? 'Stable sur 12 mois' : `${signe(d12)} en 12 mois` }),
      h('dl', { class: 'hero-facts' },
        h('div', {}, h('dt', { text: 'Sur un an' }), h('dd', { text: eur0(k.annuel_cents) })),
        h('div', { title: 'D’après ce qui est signé : avenants à effet futur, résiliations datées, fins sans reconduction' },
          h('dt', { text: 'Dans 6 mois, déjà signé' }), h('dd', {}, eur0(k.rrm_dans_6_mois_cents), d6 ? h('span', { class: d6 > 0 ? 'up' : 'down', text: ` (${signe(d6)})` }) : null)),
        h('div', {}, h('dt', { text: 'Clients sous contrat' }), h('dd', { text: `${k.clients_sous_contrat} sur ${k.clients_actifs} actifs` })))),
    h('div', {},
      lineChart(points, { format: eur0, width: window.innerWidth < 700 ? 420 : 720, height: 230, ticks: window.innerWidth < 700 ? 5 : 9,
        describe: `Revenu récurrent mensuel sur 12 mois puis projection sur 6 mois : ${eur0(k.rrm_il_y_a_12_mois_cents)} il y a 12 mois, ${eur0(k.rrm_cents)} aujourd’hui, ${eur0(k.rrm_dans_6_mois_cents)} dans 6 mois.` }),
      h('div', { class: 'chart-legend' }, h('span', {}, h('i'), 'Réel, en fin de mois'), h('span', {}, h('i', { class: 'proj' }), 'Projection d’après les contrats signés'))));
}

function tiles(p) {
  const k = p.indicateurs;
  const urgent = p.a_surveiller.filter((x) => x.gravite === 'haute').length;
  const aRenouveler = p.echeances.filter((e) => e.type !== 'reconduction').length;
  const tile = (label, value, note) => h('div', { class: 'tile' }, h('span', { class: 'label', text: label }), h('span', { class: 'value', text: value }),
    h('span', { class: 'note', text: note }));
  return h('div', { class: 'tiles' },
    tile('Revenu à sécuriser sous 6 mois', eur0(k.rrm_a_echeance_cents),
      aRenouveler ? `par mois, sur ${aRenouveler} contrat${aRenouveler > 1 ? 's' : ''} en préavis ou à renouveler` : 'Aucune fin ni préavis d’ici 6 mois'),
    tile('Poids du premier client', k.premier_client_part_pct == null ? '—' : `${k.premier_client_part_pct} %`,
      p.par_client.length ? `${p.par_client[0].client}, part du revenu récurrent` : 'Aucun contrat en vigueur'),
    tile('Contrats en vigueur', String(k.contrats.en_vigueur), k.contrats.brouillon ? `${k.contrats.brouillon} en préparation` : 'Aucun en préparation'),
    tile('Points à surveiller', String(p.a_surveiller_total), urgent ? `dont ${urgent} urgent${urgent > 1 ? 's' : ''}` : 'Aucun urgent'));
}

function surveiller(p) {
  const list = h('ul', { class: 'watch' });
  const chips = h('div', { class: 'chips', role: 'group', 'aria-label': 'Filtrer les points à surveiller' });
  const more = h('div', {});
  let cur = 'tout', all = false;
  const of = (types) => (types ? p.a_surveiller.filter((x) => types.includes(x.type)) : p.a_surveiller);
  const draw = () => {
    clear(chips, FILTRES.map(([id, label, types]) => h('button', { type: 'button', class: 'chip', 'aria-pressed': id === cur ? 'true' : 'false',
      onclick: () => { cur = id; all = false; draw(); } }, label, h('span', { class: 'n', text: String(of(types).length) }))));
    const items = of(FILTRES.find(([id]) => id === cur)[2]);
    const shown = all ? items : items.slice(0, 8);
    clear(list, shown.length ? shown.map((x) => h('li', {}, h('a', { href: x.lien },
      h('span', { class: `dot ${x.gravite}`, title: GRAVITE[x.gravite], role: 'img', 'aria-label': GRAVITE[x.gravite] }),
      h('span', {}, h('span', { class: 't', text: x.titre }), h('br'), h('span', { class: 'd', text: x.detail })),
      h('span', { class: 'c', text: x.client || '' }))))
      : h('li', {}, h('span'), h('span', { class: 'd', text: 'Rien à signaler ici.' })));
    clear(more, items.length > 8 && !all ? button(`Afficher les ${items.length} points`, () => { all = true; draw(); }, 'ghost small') : null);
  };
  draw();
  return h('section', { class: 'card stack' }, h('h2', { text: 'À surveiller' }), chips, list, more,
    p.a_surveiller_total > p.a_surveiller.length ? h('p', { class: 'small', text: `${p.a_surveiller.length} premiers points sur ${p.a_surveiller_total}.` }) : null);
}

const TYPE_ECHEANCE = { preavis: 'Limite de préavis', fin: 'Fin sans reconduction', reconduction: 'Reconduction tacite' };

function echeances(p) {
  const today = new Date(`${p.au}T00:00:00`);
  const span = 183;
  const tl = h('div', { class: 'timeline' }, h('div', { class: 'axis-line' }));
  for (let m = 0; m <= 6; m += 1) {
    const d = new Date(today.getFullYear(), today.getMonth() + m, m === 0 ? today.getDate() : 1);
    const pos = ((d - today) / 86400000 / span) * 100;
    if (pos > 100) break;
    if (m > 0 && pos < 12) continue;
    const tick = h('span', { class: `tick ${m === 0 ? 'first' : ''}`, text: m === 0 ? 'Aujourd’hui' : new Intl.DateTimeFormat('fr-FR', { month: 'short' }).format(d) });
    tick.style.left = `${pos}%`;
    tl.append(tick);
  }
  for (const e of p.echeances) {
    const mark = h('a', { class: `mark ${e.type}`, href: `#/contrats/${e.contrat_id}`,
      title: `${TYPE_ECHEANCE[e.type]} le ${dateFr(e.date)} — ${e.reference}, ${e.client} (${eur0(e.rrm_cents)} par mois)`,
      'aria-label': `${TYPE_ECHEANCE[e.type]} le ${dateFr(e.date)}, ${e.reference}` });
    mark.style.left = `${Math.max(0, Math.min(100, (e.jours / span) * 100))}%`;
    tl.append(mark);
  }
  return h('section', { class: 'card' }, h('h2', { text: 'Échéances des 6 prochains mois' }),
    p.echeances.length ? [tl,
      h('ul', { class: 'moves' }, p.echeances.slice(0, 6).map((e) => h('li', {},
        h('span', { class: 'num', text: dateFr(e.date) }), h('span', {}, h('a', { href: `#/contrats/${e.contrat_id}`, text: e.reference }), ` · ${e.client}`, h('br'),
          h('span', { class: 'small', text: TYPE_ECHEANCE[e.type] })), h('span', { class: 'amt', text: `${eur0(e.rrm_cents)} / mois` })))),
      p.echeances.length > 6 ? h('p', { class: 'small', text: `${p.echeances.length - 6} autres échéances sur la frise.` }) : null]
      : h('p', { class: 'empty', text: 'Aucune fin de contrat ni limite de préavis d’ici 6 mois.' }));
}

function statuts(k) {
  const order = [['en_vigueur', 'En vigueur'], ['brouillon', 'En préparation'], ['echu', 'Échus'], ['resilie', 'Résiliés']];
  const bar = h('div', { class: 'statusbar', role: 'img', 'aria-label': order.map(([id, l]) => `${l} : ${k.contrats[id]}`).join(', ') });
  for (const [id] of order) {
    if (!k.contrats[id]) continue;
    const seg = h('span', { class: `seg-${id}` });
    seg.style.flex = String(k.contrats[id]);
    bar.append(seg);
  }
  return h('section', { class: 'card' }, h('h2', { text: 'Contrats par statut' }), bar,
    h('div', { class: 'legend' }, order.map(([id, l]) => h('span', {}, h('i', { class: `seg-${id}` }), `${l} `, h('b', { text: String(k.contrats[id]) })))));
}

const TYPE_MOUVEMENT = { contrat: 'Nouveau contrat', avenant: 'Avenant', resiliation: 'Résiliation' };

function mouvements(p) {
  return h('section', { class: 'card' }, h('h2', { text: 'Derniers mouvements' }),
    p.mouvements.length ? h('ul', { class: 'moves' }, p.mouvements.map((m) => h('li', {},
      h('span', { class: 'small num', text: fmtDate(m.quand).slice(0, 10) }),
      h('span', {}, `${TYPE_MOUVEMENT[m.type]} `, h('a', { href: `#/contrats/${m.contrat_id}`, text: m.reference }), ` · ${m.client}`,
        h('span', { class: 'small', text: ` · effet le ${dateFr(m.date_effet)}` })),
      h('span', { class: `amt ${m.variation_cents > 0 ? 'up' : (m.variation_cents < 0 ? 'down' : '')}`, title: eur(m.variation_cents),
        text: m.variation_cents ? `${signe(m.variation_cents)} / mois` : 'sans effet sur le récurrent' }))))
      : h('p', { class: 'empty', text: 'Aucune mise en vigueur ni résiliation pour l’instant.' }));
}
