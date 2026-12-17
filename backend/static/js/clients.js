// Clients : liste, création, fiche (raison sociale, statut, notes) et contrats du client.
import { api } from './api.js';
import { badge, button, clear, eur, field, h, modal, select, table, toast } from './dom.js';
import { can, showError, state } from './state.js';

export async function viewClients(main) {
  const { clients } = await api('/api/clients');
  clear(main, h('div', { class: 'page-head' }, h('h1', { text: 'Clients' }),
    can('clients.write') ? button('Nouveau client', () => createClient(), 'primary') : null),
  table([
    ['Raison sociale', (c) => c.raison_sociale],
    ['Identifiant (namespace)', (c) => h('code', { text: c.namespace })],
    ['Statut', (c) => badge(c.statut === 'actif' ? 'Actif' : 'Inactif', c.statut === 'actif' ? 'ok' : 'muted')],
    ['Contrats', (c) => `${c.nb_en_vigueur} en vigueur / ${c.nb_contrats}`],
  ], clients, { empty: 'Aucun client', onrow: (c) => { location.hash = `#/clients/${c.id}`; } }));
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
  const { client, contrats } = await api(`/api/clients/${id}`);
  const editable = can('clients.write');
  const rs = h('input', { value: client.raison_sociale, maxlength: 200, disabled: !editable });
  const st = select([['actif', 'Actif'], ['inactif', 'Inactif']], client.statut, { disabled: !editable });
  const notes = h('textarea', { rows: 4, maxlength: 4000, disabled: !editable, value: client.notes });
  clear(main,
    h('p', { class: 'crumbs' }, h('a', { href: '#/clients', text: 'Clients' }), ' › ', client.raison_sociale),
    h('div', { class: 'page-head' }, h('h1', { text: client.raison_sociale }), h('code', { text: client.namespace })),
    h('section', { class: 'card stack' }, h('h2', { text: 'Fiche' }), field('Raison sociale', rs), field('Statut', st), field('Notes', notes),
      editable ? h('div', { class: 'actions' }, button('Enregistrer', async () => {
        try {
          await api(`/api/clients/${id}`, { method: 'PUT', body: { raison_sociale: rs.value, statut: st.value, notes: notes.value } });
          toast('Client enregistré');
        } catch (e) { showError(e); }
      }, 'primary')) : null),
    h('section', { class: 'card' }, h('div', { class: 'page-head' }, h('h2', { text: 'Contrats' }),
      can('contrats.write') ? button('Nouveau contrat', () => newContract(client), 'primary') : null),
    table([
      ['Référence', (c) => c.reference],
      ['Statut', (c) => badge(state.meta.statuts_contrat[c.statut_affiche] || c.statut_affiche, c.statut_affiche)],
      ['Effet', (c) => c.date_debut || '—'],
      ['Fin', (c) => c.date_resiliation || c.date_fin || '—'],
      ['Récurrent mensuel', (c) => (c.totaux ? eur(c.totaux.mensuel_cents) : '—')],
    ], contrats, { empty: 'Aucun contrat', onrow: (c) => { location.hash = `#/contrats/${c.id}`; } })),
    await mesuresSection(id));
}

const ETAT_ECART = { depassement: ['Dépassement', 'warn'], conforme: ['Conforme', 'ok'], non_mesure: ['Non mesuré', 'muted'] };
const num = (v, unit = '') => (v == null ? '—' : `${Number(v).toLocaleString('fr-FR', { maximumFractionDigits: 2 })}${unit}`);

// Mesures de Bleuet (lot 3) : écarts entre souscrit et mesuré, puis mesures par jour
async function mesuresSection(id) {
  let r;
  try { r = await api(`/api/clients/${id}/mesures?jours=30`); } catch (e) { return h('section', { class: 'card' }, h('h2', { text: 'Mesures de Bleuet' }), h('p', { class: 'warn', text: e.message })); }
  const m = r.mesures;
  const inst = m.instantane;
  return h('section', { class: 'card stack' }, h('h2', { text: 'Mesures de Bleuet (30 derniers jours)' }),
    h('h3', { text: 'Souscrit et mesuré' }),
    table([
      ['Contrat', (e) => e.contrat], ['Paramètre', (e) => `${e.parametre} (${e.offre})`],
      ['Souscrit', (e) => num(e.souscrit, e.unite ? ` ${e.unite}` : '')], ['Mesuré', (e) => num(e.mesure_valeur, e.unite ? ` ${e.unite}` : '')],
      ['Écart', (e) => (e.ecart_pct == null ? '—' : `${Number(e.ecart_pct) > 0 ? '+' : ''}${num(e.ecart_pct)} %`)],
      ['Tolérance', (e) => (e.tolerance_pct == null ? '' : `${e.tolerance_pct} %`)],
      ['État', (e) => badge(...ETAT_ECART[e.etat])], ['Base', (e) => h('span', { class: 'small', text: e.base || '' })],
    ], r.ecarts, { empty: 'Aucun paramètre lié à une mesure de Bleuet dans les contrats en vigueur.' }),
    h('h3', { text: 'À l\u2019instant' }),
    instantView(inst),
    h('h3', { text: 'Par jour' }),
    table([
      ['Jour', (j) => j.jour],
      ['Go/jour (estimé)', (j) => cellM(j.volume_go_jour)], ['Événements', (j) => cellM(j.evenements)],
      ['Intégrations', (j) => cellM(j.integrations_actives)], ['Postes vus', (j) => cellM(j.postes_vus)],
      ['Alertes Elastic', (j) => cellM(j.alertes_recues)], ['Alertes éditeurs', (j) => cellM(j.alertes_editeurs, parPlateforme)],
      ['Cas ouverts', (j) => cellM(j.cas_ouverts)],
    ], m.jours, { empty: 'Aucune mesure reçue de Bleuet pour ce client.' }));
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
      p && p.releve_le ? `inventaire EDR relevé le ${p.releve_le.slice(0, 10)}` : null].filter(Boolean).join(' · ') || '' }),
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
