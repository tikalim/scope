// Contrats : liste, fiche (versions, lignes, prix, différences), brouillon (contrat initial ou avenant) avec formulaire
// des paramètres construit depuis le schéma de chaque offre, mise en vigueur, résiliation.
import { api, download, upload } from './api.js';
import { badge, button, clear, dataTable, dateFr, eur, field, fmtDate, h, modal, select, table, toast, today } from './dom.js';
import { newContract } from './clients.js';
import { can, showError, state } from './state.js';

const STATUT_KIND = { brouillon: 'warn', en_vigueur: 'ok', resilie: 'muted', echu: 'muted' };

export async function viewContrats(main) {
  const [{ contrats }, clientsResp] = await Promise.all([api('/api/contrats'), can('clients.read') ? api('/api/clients') : { clients: [] }]);
  const total = contrats.filter((c) => c.statut_affiche === 'en_vigueur' && c.date_debut && c.date_debut <= today()).reduce((n, c) => n + (c.totaux ? c.totaux.mensuel_cents : 0), 0);
  const clientSel = select(clientsResp.clients.map((c) => [String(c.id), `${c.raison_sociale} (${c.namespace})`]), null, { 'aria-label': 'Client du nouveau contrat' });
  const box = h('div', {});
  let statut = null;
  const chips = h('div', { class: 'chips', role: 'group', 'aria-label': 'Filtrer par statut' });
  const draw = () => {
    const n = (s) => contrats.filter((c) => c.statut_affiche === s).length;
    clear(chips, [[null, 'Tous', contrats.length], ...Object.entries(state.meta.statuts_contrat).map(([k, l]) => [k, l, n(k)])].map(([k, label, count]) =>
      h('button', { type: 'button', class: 'chip', 'aria-pressed': statut === k ? 'true' : 'false', onclick: () => { statut = k; draw(); } },
        label, h('span', { class: 'n', text: String(count) }))));
    clear(box, dataTable([
      { titre: 'Référence', cell: (c) => h('span', { class: 'strong', text: c.reference }), sort: (c) => c.reference },
      { titre: 'Client', cell: (c) => c.raison_sociale, sort: (c) => c.raison_sociale, text: (c) => `${c.raison_sociale} ${c.namespace}` },
      { titre: 'Statut', cell: (c) => badge(state.meta.statuts_contrat[c.statut_affiche], STATUT_KIND[c.statut_affiche]), sort: (c) => c.statut_affiche },
      { titre: 'Version', cell: (c) => (c.version_numero ? `v${c.version_numero}` : '—') },
      { titre: 'Effet', cell: (c) => dateFr(c.date_debut), sort: (c) => c.date_debut },
      { titre: 'Fin', cell: (c) => dateFr(c.date_resiliation || c.date_fin), sort: (c) => c.date_resiliation || c.date_fin },
      { titre: 'Mensuel', cell: (c) => (c.totaux ? eur(c.totaux.mensuel_cents) : '—'), sort: (c) => (c.totaux ? c.totaux.mensuel_cents : 0), right: true },
      { titre: 'Annuel', cell: (c) => (c.totaux ? eur(c.totaux.annuel_cents) : '—'), sort: (c) => (c.totaux ? c.totaux.annuel_cents : 0), right: true },
    ], statut ? contrats.filter((c) => c.statut_affiche === statut) : contrats,
    { empty: statut ? 'Aucun contrat dans ce statut.' : 'Aucun contrat pour l\u2019instant. Choisissez un client puis « Nouveau contrat ».',
      search: 'Filtrer par référence ou client', onrow: (c) => { location.hash = `#/contrats/${c.id}`; } }));
  };
  draw();
  clear(main,
    h('div', { class: 'page-head' }, h('h1', { text: 'Contrats' }),
      can('contrats.write') && clientsResp.clients.length ? h('div', { class: 'actions' }, clientSel,
        button('Nouveau contrat', () => newContract(clientsResp.clients.find((c) => String(c.id) === clientSel.value)), 'primary')) : null),
    h('p', { class: 'lede' }, 'Récurrent mensuel des contrats en vigueur à ce jour : ', h('strong', { class: 'num', text: eur(total) })),
    h('section', { class: 'card stack' }, chips, box));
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
      c.date_resiliation ? ` · résilié au ${dateFr(c.date_resiliation)} (${c.motif_resiliation})` : ''),
    c.brouillon ? h('section', { class: 'card' }, await draftEditor(main, c, c.brouillon), documentsBlock(main, c, c.brouillon)) : null,
    versions.map((v) => h('section', { class: `card ${v.etat === 'remplacee' ? 'muted-card' : ''}` }, versionView(v), documentsBlock(main, c, v))));
}

export function totauxView(t) {
  return h('div', { class: 'totaux' }, h('div', {}, h('span', { text: 'Mensuel' }), h('strong', { text: eur(t.mensuel_cents || 0) })),
    h('div', {}, h('span', { text: 'Annuel' }), h('strong', { text: eur(t.annuel_cents || 0) })),
    h('div', {}, h('span', { text: 'Montants uniques' }), h('strong', { text: eur(t.ponctuel_cents || 0) })));
}

function paramsText(params) {
  return Object.entries(params).map(([k, v]) => `${k} : ${typeof v === 'boolean' ? (v ? 'oui' : 'non') : v}`).join(' · ');
}

export function linesTable(lignes) {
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
    h('p', { class: 'small' }, `Effet le ${dateFr(v.date_debut)}`, v.date_fin ? ` · fin le ${dateFr(v.date_fin)}` : ' · sans date de fin',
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

export function paramInput(f, ln, editable) {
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

// ---------------------------------------------------------------- documents (PDF généré, exemplaires signés, annexes)
const taille = (n) => (n >= 1048576 ? `${(n / 1048576).toLocaleString('fr-FR', { maximumFractionDigits: 1 })} Mo`
  : `${Math.max(1, Math.round(n / 1024))} ko`);

function documentsBlock(main, c, v) {
  const docs = (c.documents || []).filter((d) => d.version_id === v.id);
  const signe = docs.some((d) => !d.ecarte && (d.nature === 'contrat_signe' || d.nature === 'avenant_signe'));
  const natures = state.meta.natures_document;
  const rows = table([
    ['Nature', (d) => [natures[d.nature] || d.nature, d.ecarte ? ' ' : null, d.ecarte ? badge('Écarté', 'muted') : null]],
    ['Fichier', (d) => h('span', { title: `SHA-256 ${d.sha256}` }, d.nom, ' ', h('span', { class: 'small', text: `(${taille(d.taille)})` }))],
    ['Signé le', (d) => d.date_signature || '—'],
    ['Déposé', (d) => h('span', { class: 'small', text: `${d.depose_par}, ${fmtDate(d.depose_le)}` })],
    ['', (d) => h('div', { class: 'actions' },
      button('Télécharger', () => download(`/api/contrats/documents/${d.id}/fichier`, d.nom).catch(showError), 'ghost small'),
      can('contrats.write') && v.etat === 'brouillon' ? button('Supprimer', async () => {
        if (!window.confirm(`Supprimer « ${d.nom} » ?`)) return;
        try { await api(`/api/contrats/documents/${d.id}`, { method: 'DELETE' }); await viewContrat(main, c.id); } catch (e) { showError(e); }
      }, 'ghost small danger') : null,
      can('contrats.write') && v.etat !== 'brouillon' && !d.ecarte ? button('Écarter', () => discard(main, c, d), 'ghost small') : null)],
  ], docs, { empty: 'Aucun document déposé' });
  const ecartes = docs.filter((d) => d.ecarte);
  return h('div', { class: 'stack docs' },
    h('div', { class: 'page-head' }, h('h3', { text: 'Documents' }),
      v.etat === 'en_vigueur' ? badge(signe ? 'Exemplaire signé déposé' : 'Exemplaire signé manquant', signe ? 'ok' : 'warn') : null,
      h('div', { class: 'actions' },
        button(v.etat === 'brouillon' ? 'PDF du projet' : 'PDF de la version', () => download(`/api/contrats/versions/${v.id}/pdf`, `${c.reference}.pdf`).catch(showError), 'ghost small'),
        can('contrats.write') && !(c.statut === 'resilie' && v.etat !== 'en_vigueur') ? button('Déposer un PDF', () => deposit(main, c, v), 'small') : null)),
    rows,
    ecartes.length ? h('ul', { class: 'small' }, ecartes.map((d) => h('li', { text: `« ${d.nom} » écarté par ${d.ecarte_par} le ${fmtDate(d.ecarte_le)} : ${d.motif_ecart}` }))) : null);
}

function deposit(main, c, v) {
  const avenant = v.origine === 'avenant';
  const natures = Object.entries(state.meta.natures_document).filter(([k]) => k !== (avenant ? 'contrat_signe' : 'avenant_signe'));
  const nature = select(natures, avenant ? 'avenant_signe' : 'contrat_signe');
  const file = h('input', { type: 'file', accept: 'application/pdf,.pdf', required: true });
  const date = h('input', { type: 'date', max: today() });
  const note = h('input', { maxlength: 500 });
  const max = state.meta.document_max_mo;
  const dlg = modal(`Déposer un PDF — ${c.reference}, version ${v.numero}`, h('div', { class: 'stack' },
    field('Nature', nature), field('Fichier PDF', file, `${max} Mo au plus ; chiffré au dépôt, empreinte SHA-256 conservée.`),
    field('Date de signature', date, 'Pour un exemplaire signé.'), field('Note', note)), [
    button('Annuler', () => dlg.close(), 'ghost'),
    button('Déposer', async () => {
      const f = file.files[0];
      if (!f) { toast('Choisissez un fichier PDF', 'bad'); return; }
      if (f.size > max * 1048576) { toast(`Fichier trop volumineux (${max} Mo au plus)`, 'bad'); return; }
      const q = new URLSearchParams({ nature: nature.value, nom: f.name, note: note.value });
      if (date.value) q.set('date_signature', date.value);
      try {
        await upload(`/api/contrats/versions/${v.id}/documents?${q}`, f, 'application/pdf');
        dlg.close();
        toast('Document déposé');
        await viewContrat(main, c.id);
      } catch (e) { showError(e); }
    }, 'primary')]);
}

function discard(main, c, d) {
  const motif = h('input', { maxlength: 500, required: true });
  const dlg = modal(`Écarter « ${d.nom} »`, h('div', { class: 'stack' },
    h('p', { class: 'small', text: 'Le document reste conservé et téléchargeable ; il est marqué comme écarté (dépôt par erreur, mauvaise version…).' }),
    field('Motif', motif)), [
    button('Annuler', () => dlg.close(), 'ghost'),
    button('Écarter', async () => {
      try { await api(`/api/contrats/documents/${d.id}/ecarter`, { method: 'POST', body: { motif: motif.value } }); dlg.close(); await viewContrat(main, c.id); } catch (e) { showError(e); }
    }, 'danger')]);
}
