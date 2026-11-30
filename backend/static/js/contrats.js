// Contrats : liste, fiche (versions, lignes, prix, différences), brouillon (contrat initial ou avenant) avec formulaire
// des paramètres construit depuis le schéma de chaque offre, mise en vigueur, résiliation.
import { api } from './api.js';
import { badge, button, clear, eur, field, fmtDate, h, modal, select, table, toast, today } from './dom.js';
import { newContract } from './clients.js';
import { can, showError, state } from './state.js';

const STATUT_KIND = { brouillon: 'warn', en_vigueur: 'ok', resilie: 'muted', echu: 'muted' };

export async function viewContrats(main) {
  const [{ contrats }, clientsResp] = await Promise.all([api('/api/contrats'), can('clients.read') ? api('/api/clients') : { clients: [] }]);
  const total = contrats.filter((c) => c.statut_affiche === 'en_vigueur').reduce((n, c) => n + (c.totaux ? c.totaux.mensuel_cents : 0), 0);
  const clientSel = select(clientsResp.clients.map((c) => [String(c.id), `${c.raison_sociale} (${c.namespace})`]), null);
  clear(main,
    h('div', { class: 'page-head' }, h('h1', { text: 'Contrats' }),
      can('contrats.write') && clientsResp.clients.length ? h('div', { class: 'actions' }, clientSel,
        button('Nouveau contrat', () => newContract(clientsResp.clients.find((c) => String(c.id) === clientSel.value)), 'primary')) : null),
    h('p', { class: 'kpi' }, 'Récurrent mensuel des contrats en vigueur : ', h('strong', { text: eur(total) })),
    table([
      ['Référence', (c) => c.reference],
      ['Client', (c) => c.raison_sociale],
      ['Statut', (c) => badge(state.meta.statuts_contrat[c.statut_affiche], STATUT_KIND[c.statut_affiche])],
      ['Version', (c) => (c.version_numero ? `v${c.version_numero}` : '—')],
      ['Effet', (c) => c.date_debut || '—'],
      ['Fin', (c) => c.date_resiliation || c.date_fin || '—'],
      ['Mensuel', (c) => (c.totaux ? eur(c.totaux.mensuel_cents) : '—')],
      ['Annuel', (c) => (c.totaux ? eur(c.totaux.annuel_cents) : '—')],
    ], contrats, { empty: 'Aucun contrat', onrow: (c) => { location.hash = `#/contrats/${c.id}`; } }));
}

export async function viewContrat(main, id) {
  const { contrat: c } = await api(`/api/contrats/${id}`);
  const actions = h('div', { class: 'actions' });
  if (can('contrats.write') && c.en_vigueur && !c.brouillon && c.statut !== 'resilie') {
    actions.append(button('Préparer un avenant', async () => {
      try { await api(`/api/contrats/${id}/avenants`, { method: 'POST' }); await viewContrat(main, id); } catch (e) { showError(e); }
    }, 'primary'));
  }
  if (can('contrats.vigueur') && c.statut === 'en_vigueur' && !c.brouillon) actions.append(button('Résilier', () => terminate(main, c), 'danger'));
  const versions = c.versions.filter((v) => v.etat !== 'brouillon');
  clear(main,
    h('p', { class: 'crumbs' }, h('a', { href: '#/contrats', text: 'Contrats' }), ' › ', c.reference),
    h('div', { class: 'page-head' }, h('h1', { text: c.reference }), badge(state.meta.statuts_contrat[c.statut_affiche], STATUT_KIND[c.statut_affiche]), actions),
    h('p', {}, 'Client : ', h('a', { href: `#/clients/${c.client_id}`, text: c.raison_sociale }), ' ', h('code', { text: c.namespace }),
      c.date_resiliation ? ` · résilié au ${c.date_resiliation} (${c.motif_resiliation})` : ''),
    c.brouillon ? h('section', { class: 'card' }, await draftEditor(main, c, c.brouillon)) : null,
    versions.map((v) => h('section', { class: `card ${v.etat === 'remplacee' ? 'muted-card' : ''}` }, versionView(v))));
}

function totauxView(t) {
  return h('div', { class: 'totaux' }, h('div', {}, h('span', { text: 'Mensuel' }), h('strong', { text: eur(t.mensuel_cents || 0) })),
    h('div', {}, h('span', { text: 'Annuel' }), h('strong', { text: eur(t.annuel_cents || 0) })),
    h('div', {}, h('span', { text: 'Montants uniques' }), h('strong', { text: eur(t.ponctuel_cents || 0) })));
}

function paramsText(params) {
  return Object.entries(params).map(([k, v]) => `${k} : ${typeof v === 'boolean' ? (v ? 'oui' : 'non') : v}`).join(' · ');
}

function linesTable(lignes) {
  return table([
    ['Offre', (l) => h('span', { class: l.kind === 'option' ? 'indent' : 'strong' }, `${l.libelle} `, h('code', { text: `${l.code} v${l.version}` }))],
    ['Paramètres', (l) => paramsText(l.params)],
    ['Brut', (l) => eur(l.prix.brut_cents)],
    ['Remise', (l) => (l.remise_bp ? `${(l.remise_bp / 100).toLocaleString('fr-FR')} %` : '')],
    ['Net', (l) => `${eur(l.prix.net_cents)}${l.prix.periodicite ? (l.prix.periodicite === 'mensuel' ? ' / mois' : ' / an') : ' (unique)'}`],
  ], lignes, { empty: 'Aucune ligne' });
}

function versionView(v) {
  return h('div', { class: 'stack' },
    h('div', { class: 'page-head' }, h('h2', { text: `Version ${v.numero}${v.origine === 'avenant' ? ' (avenant)' : ''}` }),
      badge(state.meta.etats_contrat[v.etat], v.etat === 'en_vigueur' ? 'ok' : 'muted')),
    h('p', { class: 'small' }, `Effet le ${v.date_debut || '—'}`, v.date_fin ? ` · fin le ${v.date_fin}` : ' · sans date de fin',
      ` · reconduction tacite : ${v.reconduction ? 'oui' : 'non'} · préavis ${v.preavis_mois} mois`,
      v.vigueur_par ? ` · mise en vigueur par ${v.vigueur_par} le ${fmtDate(v.vigueur_le)}` : ''),
    linesTable(v.lignes), totauxView(v.totaux),
    v.differences.length ? h('details', {}, h('summary', { text: 'Différences avec la version précédente' }),
      h('ul', {}, v.differences.map((d) => h('li', { text: d })))) : null,
    v.note ? h('p', { class: 'small', text: v.note }) : null);
}

// ---------------------------------------------------------------- brouillon
async function draftEditor(main, c, v) {
  const editable = can('contrats.write');
  const { versions: offres } = await api(`/api/catalogue/vente?contrat_id=${c.id}`);
  const byId = new Map(offres.map((o) => [o.id, o]));
  const debut = h('input', { type: 'date', value: v.date_debut || '', disabled: !editable });
  const fin = h('input', { type: 'date', value: v.date_fin || '', disabled: !editable });
  const recon = h('input', { type: 'checkbox', checked: v.reconduction, disabled: !editable });
  const preavis = h('input', { type: 'number', min: 0, max: 24, value: String(v.preavis_mois), disabled: !editable, class: 'w-xs' });
  const note = h('textarea', { rows: 2, maxlength: 2000, disabled: !editable, value: v.note });
  const lines = v.lignes.map((l) => ({ offre_version_id: l.offre_version_id, params: { ...l.params }, remise: l.remise_bp ? String(l.remise_bp / 100) : '' }));
  const linesBox = h('div', { class: 'stack' });
  const result = h('div', { class: 'stack' });
  const showResult = (ver) => clear(result, ver.lignes.length ? linesTable(ver.lignes) : null, totauxView(ver.totaux),
    ver.problemes && ver.problemes.length ? h('div', { class: 'warnbox' }, h('strong', { text: 'À corriger avant la mise en vigueur' }),
      h('ul', {}, ver.problemes.map((p) => h('li', { text: p })))) : null);
  const optLabel = (o) => `${o.kind === 'option' ? '↳ ' : ''}${o.libelle} — v${o.numero}${o.etat === 'retiree' ? ' (retirée, conservée)' : ''}`;
  const renderLines = () => clear(linesBox, lines.length ? lines.map((ln, i) => lineEditor(ln, i)) : h('p', { class: 'empty', text: 'Aucune ligne : ajoutez au moins un service socle.' }),
    editable ? h('div', {}, button('Ajouter une ligne', () => {
      if (!offres.length) { toast('Aucune offre publiée au catalogue', 'bad'); return; }
      lines.push({ offre_version_id: offres[0].id, params: {}, remise: '' });
      renderLines();
    })) : null);
  function lineEditor(ln, i) {
    const o = byId.get(ln.offre_version_id);
    const sel = select(offres.map((x) => [String(x.id), optLabel(x)]), String(ln.offre_version_id), { disabled: !editable });
    sel.addEventListener('change', () => { ln.offre_version_id = Number(sel.value); ln.params = {}; renderLines(); });
    const remise = h('input', { value: ln.remise, disabled: !editable, class: 'w-xs', inputmode: 'decimal', placeholder: '0' });
    remise.addEventListener('input', () => { ln.remise = remise.value; });
    const params = o ? o.champs.map((f) => paramInput(f, ln, editable)) : [h('p', { class: 'warn', text: 'Version d’offre plus souscriptible : choisissez-en une autre.' })];
    return h('div', { class: 'ligne' },
      h('div', { class: 'row' }, sel, h('label', { class: 'inline' }, 'Remise ', remise, ' %'),
        editable ? button('Retirer', () => { lines.splice(i, 1); renderLines(); }, 'ghost small danger') : null),
      o && o.champs.length ? h('div', { class: 'params' }, params) : null);
  }
  renderLines();
  const body = () => ({ date_debut: debut.value || null, date_fin: fin.value || null, reconduction: recon.checked,
    preavis_mois: Number.parseInt(preavis.value || '0', 10), note: note.value,
    lignes: lines.map((l) => ({ offre_version_id: l.offre_version_id, params: l.params, remise_pct: l.remise.trim() === '' ? null : l.remise.trim() })) });
  const save = async () => (await api(`/api/contrats/versions/${v.id}`, { method: 'PUT', body: body() })).version;
  showResult(v);
  const actions = editable ? h('div', { class: 'actions' },
    button('Enregistrer et calculer', async () => { try { showResult(await save()); toast('Brouillon enregistré'); } catch (e) { showError(e); } }, 'primary'),
    can('contrats.vigueur') ? button('Mettre en vigueur', async () => {
      try {
        const ver = await save();
        showResult(ver);
        if (ver.problemes.length) { toast('Brouillon incomplet : voir les points à corriger', 'bad'); return; }
        if (!window.confirm(`Mettre la version ${v.numero} en vigueur au ${ver.date_debut} ?`)) return;
        await api(`/api/contrats/versions/${v.id}/vigueur`, { method: 'POST' });
        toast(`Version ${v.numero} en vigueur`);
        await viewContrat(main, c.id);
      } catch (e) { showError(e); }
    }) : null,
    button('Supprimer le brouillon', async () => {
      if (!window.confirm('Supprimer ce brouillon ?')) return;
      try {
        const r = await api(`/api/contrats/versions/${v.id}`, { method: 'DELETE' });
        if (r.contrat_supprime) location.hash = '#/contrats'; else await viewContrat(main, c.id);
      } catch (e) { showError(e); }
    }, 'danger')) : null;
  return h('div', { class: 'stack' },
    h('div', { class: 'page-head' }, h('h2', { text: `Version ${v.numero} — ${v.origine === 'avenant' ? 'avenant' : 'contrat initial'} en préparation` }), badge('Brouillon', 'warn')),
    h('div', { class: 'row' }, field(v.origine === 'avenant' ? 'Date d’effet de l’avenant' : 'Date d’effet', debut), field('Date de fin', fin),
      h('label', { class: 'check' }, recon, 'Reconduction tacite'), field('Préavis (mois)', preavis)),
    h('h3', { text: 'Lignes' }), linesBox, field('Note', note), actions, h('h3', { text: 'Prix calculés (dernier enregistrement)' }), result);
}

function paramInput(f, ln, editable) {
  const cur = ln.params[f.code] ?? f.defaut;
  let input;
  if (f.type === 'liste') {
    input = select([['', '—'], ...f.choix.map((x) => [x, x])], cur ?? '', { disabled: !editable });
    input.addEventListener('change', () => { if (input.value) ln.params[f.code] = input.value; else delete ln.params[f.code]; });
  } else if (f.type === 'booleen') {
    input = h('input', { type: 'checkbox', checked: Boolean(cur), disabled: !editable });
    ln.params[f.code] = Boolean(cur);
    input.addEventListener('change', () => { ln.params[f.code] = input.checked; });
  } else {
    input = h('input', { value: cur ?? '', disabled: !editable, inputmode: f.type === 'decimal' ? 'decimal' : 'numeric', class: 'w-m',
      placeholder: [f.min != null ? `min ${f.min}` : '', f.max != null ? `max ${f.max}` : ''].filter(Boolean).join(', ') });
    input.addEventListener('input', () => {
      const s = input.value.trim().replace(',', '.');
      if (s === '') delete ln.params[f.code];
      else ln.params[f.code] = f.type === 'decimal' ? s : (/^\d+$/.test(s) ? Number(s) : s);
    });
  }
  if (cur != null && f.type !== 'booleen') ln.params[f.code] = cur;
  return field(`${f.libelle}${f.unite ? ` (${f.unite})` : ''}${f.obligatoire ? '' : ' — facultatif'}`, input,
    [f.aide, f.quantite_tarifee ? 'quantité tarifée' : '', f.mesure ? `comparée à la mesure Bleuet « ${state.meta.mesures[f.mesure].libelle} »` : ''].filter(Boolean).join(' · ') || null);
}

function terminate(main, c) {
  const d = h('input', { type: 'date', value: today(), required: true });
  const motif = h('input', { maxlength: 500, required: true });
  const dlg = modal(`Résilier ${c.reference}`, h('div', { class: 'stack' }, field('Date de résiliation', d), field('Motif', motif)), [
    button('Annuler', () => dlg.close(), 'ghost'),
    button('Résilier', async () => {
      try {
        await api(`/api/contrats/${c.id}/resilier`, { method: 'POST', body: { date: d.value, motif: motif.value } });
        dlg.close();
        await viewContrat(main, c.id);
      } catch (e) { showError(e); }
    }, 'danger')]);
}
