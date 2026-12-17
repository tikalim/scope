// Clients : liste, création, fiche (raison sociale, statut, notes) et contrats du client.
import { api } from './api.js';
import { lineChart } from './charts.js';
import { badge, button, clear, dataTable, dateFr, eur, eur0, field, h, modal, num, select, table, toast } from './dom.js';
import { can, showError, state } from './state.js';

const ECHEANCE = { preavis: 'Préavis avant le', fin: 'Fin le', reconduction: 'Reconduction le' };

export async function viewClients(main) {
  const [{ clients }, pf] = await Promise.all([api('/api/clients'), can('contrats.read') ? api('/api/portefeuille') : { clients: [] }]);
  const sante = new Map(pf.clients.map((c) => [c.client_id, c]));
  const of = (c) => sante.get(c.id) || {};
  clear(main, h('div', { class: 'page-head' }, h('h1', { text: 'Clients' }),
    h('div', { class: 'actions' }, can('clients.write') ? button('Fiche seule', () => createClient(), 'ghost') : null,
      can('contrats.write') ? button('Intégrer un client', () => { location.hash = '#/onboarding'; }, 'primary') : null)),
  h('section', { class: 'card' }, dataTable([
    { titre: 'Client', cell: (c) => h('span', {}, h('span', { class: 'strong', text: c.raison_sociale }), h('br'), h('code', { text: c.namespace })),
      sort: (c) => c.raison_sociale, text: (c) => `${c.raison_sociale} ${c.namespace}` },
    { titre: 'Statut', cell: (c) => badge(c.statut === 'actif' ? 'Actif' : 'Inactif', c.statut === 'actif' ? 'ok' : 'muted'), sort: (c) => c.statut },
    { titre: 'Contrats en vigueur', cell: (c) => `${c.nb_en_vigueur} sur ${c.nb_contrats}`, sort: (c) => c.nb_en_vigueur, right: true },
    { titre: 'Récurrent mensuel', cell: (c) => (of(c).rrm_cents ? eur(of(c).rrm_cents) : '—'), sort: (c) => of(c).rrm_cents || 0, right: true },
    { titre: 'Prochaine échéance', cell: (c) => { const e = of(c).prochaine_echeance; return e ? `${ECHEANCE[e.type]} ${dateFr(e.date)}` : '—'; },
      sort: (c) => (of(c).prochaine_echeance ? of(c).prochaine_echeance.date : null) },
    { titre: 'À surveiller', cell: (c) => { const x = of(c); return [x.depassements ? badge(`${x.depassements} dépassement${x.depassements > 1 ? 's' : ''}`, 'bad') : null,
      x.signes_manquants ? badge('Signé manquant', 'warn') : null]; }, sort: (c) => (of(c).depassements || 0) * 10 + (of(c).signes_manquants || 0) },
  ], clients, { empty: 'Aucun client pour l\u2019instant. Lancez « Intégrer un client » pour créer la fiche et son contrat.', search: 'Filtrer par nom ou identifiant',
    sortBy: 3, desc: true, onrow: (c) => { location.hash = `#/clients/${c.id}`; } })));
}

function createClient() {
  const ns = h('input', { required: true, maxlength: 100, pattern: '[a-z0-9][a-z0-9_.]*', autocomplete: 'off' });
  const rs = h('input', { required: true, maxlength: 200 });
  const dlg = modal('Nouveau client', h('div', { class: 'stack' },
    field('Identifiant', ns, 'Le data_stream.namespace du client dans Bleuet. Il ne pourra plus changer.'), field('Raison sociale', rs)), [
    button('Annuler', () => dlg.close(), 'ghost'),
    button('Créer', async () => {
      try {
        const { client } = await api('/api/clients', { method: 'POST', body: { namespace: ns.value.trim(), raison_sociale: rs.value } });
        dlg.close();
        location.hash = `#/clients/${client.id}`;
      } catch (e) { showError(e); }
    }, 'primary')]);
}

export async function viewClient(main, id) {
  const [{ client, contrats }, pf] = await Promise.all([api(`/api/clients/${id}`), can('contrats.read') ? api('/api/portefeuille') : { clients: [] }]);
  const editable = can('clients.write');
  const x = pf.clients.find((c) => c.client_id === id) || {};
  const rs = h('input', { value: client.raison_sociale, maxlength: 200, disabled: !editable });
  const st = select([['actif', 'Actif'], ['inactif', 'Inactif']], client.statut, { disabled: !editable });
  const notes = h('textarea', { rows: 4, maxlength: 4000, disabled: !editable, value: client.notes });
  const tile = (label, value, note) => h('div', { class: 'tile' }, h('span', { class: 'label', text: label }), h('span', { class: 'value', text: value }),
    h('span', { class: 'note', text: note || '' }));
  const e = x.prochaine_echeance;
  clear(main,
    h('p', { class: 'crumbs' }, h('a', { href: '#/clients', text: 'Clients' }), ' › ', client.raison_sociale),
    h('div', { class: 'page-head' }, h('h1', { text: client.raison_sociale }), h('code', { text: client.namespace }),
      badge(client.statut === 'actif' ? 'Actif' : 'Inactif', client.statut === 'actif' ? 'ok' : 'muted'),
      can('contrats.write') ? h('div', { class: 'actions' }, button('Nouveau contrat', () => newContract(client), 'primary')) : null),
    h('div', { class: 'tiles' },
      tile('Récurrent mensuel', x.rrm_cents ? eur0(x.rrm_cents) : '—', x.rrm_cents ? `${eur0(x.rrm_cents * 12)} sur un an` : 'Aucun contrat en vigueur'),
      tile('Contrats en vigueur', String(x.contrats_en_vigueur ?? 0), `${contrats.length} contrat${contrats.length > 1 ? 's' : ''} au total`),
      tile('Prochaine échéance', e ? dateFr(e.date) : '—', e ? `${ECHEANCE[e.type].replace(/ (le|avant le)$/, '')}, dans ${e.jours} jours` : 'Aucune d\u2019ici 6 mois'),
      tile('Dépassements', String(x.depassements ?? 0), x.signes_manquants ? 'Exemplaire signé manquant' : 'Souscrit et mesuré, 30 jours')),
    await mesuresSection(id),
    h('section', { class: 'card' }, h('h2', { text: 'Contrats' }),
      table([
        ['Référence', (c) => c.reference],
        ['Statut', (c) => badge(state.meta.statuts_contrat[c.statut_affiche] || c.statut_affiche, c.statut_affiche)],
        ['Effet', (c) => dateFr(c.date_debut)],
        ['Fin', (c) => dateFr(c.date_resiliation || c.date_fin)],
        ['Récurrent mensuel', (c) => (c.totaux ? eur(c.totaux.mensuel_cents) : '—')],
      ], contrats, { empty: 'Aucun contrat pour ce client.', onrow: (c) => { location.hash = `#/contrats/${c.id}`; } })),
    h('section', { class: 'card stack' }, h('h2', { text: 'Fiche' }), field('Raison sociale', rs), field('Statut', st), field('Notes', notes),
      editable ? h('div', { class: 'actions' }, button('Enregistrer', async () => {
        try {
          await api(`/api/clients/${id}`, { method: 'PUT', body: { raison_sociale: rs.value, statut: st.value, notes: notes.value } });
          toast('Client enregistré');
          await viewClient(main, id);
        } catch (err) { showError(err); }
      }, 'primary')) : null));
}

const ETAT_ECART = { depassement: ['Dépassement', 'bad'], conforme: ['Conforme', 'ok'], non_mesure: ['Non mesuré', 'muted'] };
// Mesure du catalogue → série par jour reçue de Bleuet (pour la ligne « souscrit » des courbes)
const SERIE_DE = { volume_go_jour: 'volume_go_jour', evenements: 'evenements', actifs_hotes: 'postes_vus' };
const SERIES = [['volume_go_jour', 'Volumétrie estimée', ' Go/j'], ['evenements', 'Événements collectés', ''], ['postes_vus', 'Postes vus', ''],
  ['alertes_recues', 'Alertes Elastic', ''], ['alertes_editeurs', 'Alertes des éditeurs', ''], ['cas_ouverts', 'Cas ouverts', '']];
const JOUR = new Intl.DateTimeFormat('fr-FR', { day: '2-digit', month: '2-digit' });

function gauge(e) {
  const sous = Number(e.souscrit), mes = e.mesure_valeur == null ? null : Number(e.mesure_valeur);
  const top = Math.max(sous * 1.25, mes || 0, 1);
  const fill = h('div', { class: 'fill' });
  fill.style.width = `${mes == null ? 0 : (mes / top) * 100}%`;
  const mark = h('div', { class: 'mark', title: `Souscrit : ${num(e.souscrit)}` });
  mark.style.left = `${(sous / top) * 100}%`;
  const unit = e.unite ? ` ${e.unite}` : '';
  return h('div', { class: `gauge ${e.etat}`, title: e.base || '' },
    h('div', { class: 'head' }, h('span', {}, h('span', { class: 'strong', text: e.parametre }), h('br'), h('span', { class: 'small', text: `${e.contrat}, ${e.offre}` })),
      badge(...ETAT_ECART[e.etat])),
    h('div', { class: 'track' }, fill, mark),
    h('div', { class: 'vals' }, h('span', {}, 'Mesuré ', h('b', { text: mes == null ? '—' : num(e.mesure_valeur, unit) })),
      h('span', {}, 'Souscrit ', h('b', { text: num(e.souscrit, unit) }))),
    h('span', { class: 'small', text: mes == null ? (e.base || '') : [e.ecart_pct == null ? null : `Écart ${Number(e.ecart_pct) > 0 ? '+' : ''}${num(e.ecart_pct)} %`,
      e.tolerance_pct == null ? null : `tolérance ${e.tolerance_pct} %`, e.base].filter(Boolean).join(', ') }));
}

function mini(code, label, unit, jours, ecartsList) {
  const pts = jours.map((j) => ({ label: JOUR.format(new Date(`${j.jour}T00:00:00`)), value: j[code] && j[code].valeur != null ? Number(j[code].valeur) : null }));
  const known = pts.filter((p) => p.value != null);
  if (!known.length) return null;
  const lie = ecartsList.find((e) => SERIE_DE[e.mesure] === code);
  const fmt = (v) => num(Math.round(v * 100) / 100, unit);
  return h('div', { class: 'mini' },
    h('div', { class: 'head' }, h('span', { text: label }), h('b', { text: fmt(known.at(-1).value) })),
    lineChart(pts, { format: fmt, width: 340, height: 130, ticks: 3, ref: lie ? { value: Number(lie.souscrit), label: `souscrit ${num(lie.souscrit)}` } : null,
      describe: `${label} par jour sur 30 jours, dernière valeur ${fmt(known.at(-1).value)}` }),
    h('span', { class: 'small', text: `${known.length} jour${known.length > 1 ? 's' : ''} mesuré${known.length > 1 ? 's' : ''} sur ${pts.length}` }));
}

// Mesures de Bleuet : écarts entre souscrit et mesuré (jauges), courbes par jour, valeurs à l'instant, détail en tableau
async function mesuresSection(id) {
  let r;
  try { r = await api(`/api/clients/${id}/mesures?jours=30`); } catch (e) { return h('section', { class: 'card' }, h('h2', { text: 'Mesures de Bleuet' }), h('p', { class: 'warn', text: e.message })); }
  const m = r.mesures;
  const inst = m.instantane;
  const jours = m.jours.slice().reverse();
  const minis = SERIES.map(([code, label, unit]) => mini(code, label, unit, jours, r.ecarts)).filter(Boolean);
  return [
    h('section', { class: 'card stack' }, h('h2', { text: 'Souscrit et mesuré' }),
      r.ecarts.length ? h('div', { class: 'gauges' }, r.ecarts.map(gauge))
        : h('p', { class: 'empty', text: 'Aucun paramètre des contrats en vigueur n\u2019est lié à une mesure de Bleuet. Le lien se règle dans le catalogue, sur chaque champ.' })),
    h('section', { class: 'card stack' }, h('h2', { text: 'Mesures de Bleuet, 30 derniers jours' }),
      instantView(inst),
      minis.length ? h('div', { class: 'minis' }, minis) : h('p', { class: 'empty', text: 'Aucune mesure par jour reçue de Bleuet pour ce client.' }),
      m.jours.length ? h('details', {}, h('summary', { text: 'Détail par jour' }),
        table([
          ['Jour', (j) => dateFr(j.jour)],
          ['Go/jour (estimé)', (j) => cellM(j.volume_go_jour)], ['Événements', (j) => cellM(j.evenements)],
          ['Intégrations', (j) => cellM(j.integrations_actives)], ['Postes vus', (j) => cellM(j.postes_vus)],
          ['Alertes Elastic', (j) => cellM(j.alertes_recues)], ['Alertes éditeurs', (j) => cellM(j.alertes_editeurs, parPlateforme)],
          ['Cas ouverts', (j) => cellM(j.cas_ouverts)],
        ], m.jours)) : null)];
}

const ETAT_INST = { non_attribuable: 'non attribuable', absent: 'non relevé', manquant: 'non disponible', partiel: 'partiel' };

function instantView(inst) {
  const v = (c, unit = '') => {
    if (!c) return 'non relevé';
    if (c.valeur == null) return ETAT_INST[c.etat] || 'non relevé';
    return `${num(c.valeur, unit)}${c.etat === 'partiel' ? ' (partiel)' : ''}`;
  };
  const p = inst.postes_couverts;
  const solutions = p && p.detail && p.detail.par_solution ? Object.entries(p.detail.par_solution).map(([k, n]) => `${k} : ${num(n)}`).join(' · ') : '';
  const cpt = inst.comptes_actifs;
  const d = cpt && cpt.detail ? cpt.detail : {};
  const integ = inst.integrations;
  const noms = integ && integ.detail && Array.isArray(integ.detail.noms) ? integ.detail.noms : [];
  const titre = (c) => (c && c.raison ? c.raison : '');
  return h('div', { class: 'stack' },
    h('div', { class: 'totaux' },
      h('div', { title: titre(inst.stockage_go) }, h('span', { text: 'Stockage' }), h('strong', { text: v(inst.stockage_go, ' Go') })),
      h('div', { title: solutions }, h('span', { text: 'Postes couverts (EDR)' }), h('strong', { text: v(p) })),
      h('div', { title: titre(cpt) }, h('span', { text: 'Comptes actifs (30 j)' }), h('strong', { text: v(cpt) })),
      h('div', { title: titre(integ) }, h('span', { text: 'Intégrations (7 j)' }), h('strong', { text: v(integ) }))),
    h('p', { class: 'small', text: [solutions ? `EDR : ${solutions}` : null,
      cpt && cpt.valeur != null ? `Comptes : ${num(d.active_directory)} Active Directory, ${num(d.entra_id)} Entra ID` : null,
      p && p.releve_le ? `inventaire EDR relevé le ${dateFr(p.releve_le.slice(0, 10))}` : null].filter(Boolean).join(' · ') || '' }),
    noms.length ? h('details', {}, h('summary', { text: `Intégrations raccordées (${noms.length})` }),
      h('p', { class: 'small', text: noms.join(', ') })) : null);
}

const parPlateforme = (c) => (c.detail && c.detail.par_plateforme ? Object.entries(c.detail.par_plateforme).map(([k, n]) => `${k} : ${n}`).join(' · ') : '');

function cellM(c, detail) {
  if (!c) return '—';
  if (c.valeur == null) {
    return h('span', { class: 'small', title: c.raison || '', text: { absent: 'non calculé', non_attribuable: 'non attribuable' }[c.etat] || c.etat });
  }
  const t = [c.raison, detail ? detail(c) : null].filter(Boolean).join(' — ');
  return h('span', { title: t }, num(c.valeur), c.etat === 'partiel' ? ' (partiel)' : '');
}

export function newContract(client) {
  const ref = h('input', { required: true, maxlength: 50, autocomplete: 'off' });
  const dlg = modal(`Nouveau contrat — ${client.raison_sociale}`, h('div', { class: 'stack' },
    field('Référence', ref, 'Lettres, chiffres, . _ / - ; unique.')), [
    button('Annuler', () => dlg.close(), 'ghost'),
    button('Créer', async () => {
      try {
        const { contrat } = await api('/api/contrats', { method: 'POST', body: { client_id: client.id, reference: ref.value.trim() } });
        dlg.close();
        location.hash = `#/contrats/${contrat.id}`;
      } catch (e) { showError(e); }
    }, 'primary')]);
}
