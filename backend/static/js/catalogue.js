// Catalogue : services socles et options, versions (brouillon → publiée → retirée), constructeur de champs, tarif,
// coûts prévisionnels, dépendances ; grille tarifaire, export et import.
import { api, download } from './api.js';
import { badge, button, centsInput, clear, field, fmtDate, h, modal, select, table, toast, toCents, today, dateFr } from './dom.js';
import { can, showError, state } from './state.js';

const ETAT_KIND = { brouillon: 'warn', publiee: 'ok', retiree: 'muted' };

export async function viewCatalogue(main) {
  const { offres } = await api('/api/catalogue');
  const services = offres.filter((o) => o.kind === 'service');
  const rows = [];
  for (const s of services) {
    rows.push(s);
    for (const o of offres.filter((x) => x.service_id === s.id)) rows.push(o);
  }
  const versionTxt = (v) => (v ? `v${v.numero} depuis le ${dateFr(v.date_effet)}` : '—');
  const write = can('catalogue.write');
  clear(main,
    h('div', { class: 'page-head' }, h('h1', { text: 'Catalogue' }), h('div', { class: 'actions' },
      write ? button('Nouvelle offre', () => createOffre(services), 'primary') : null,
      button('Grille tarifaire', () => gridDialog()),
      write ? button('Exporter', () => download('/api/catalogue/export', 'catalogue.json').catch(showError)) : null,
      write ? button('Importer', () => importDialog()) : null)),
    h('p', { class: 'lede', text: 'Un service socle et ses options. Une version publiée est figée : changer un prix ou un paramètre, c’est publier une nouvelle version. Les contrats gardent la version qu’ils ont souscrite.' }),
    h('section', { class: 'card' }, table([
      ['Offre', (o) => h('span', { class: o.kind === 'option' ? 'indent' : 'strong' }, o.libelle)],
      ['Code', (o) => h('code', { text: o.code })],
      ['Type', (o) => state.meta.kinds[o.kind]],
      ['En vente', (o) => versionTxt(o.en_vente)],
      ['Brouillon', (o) => (o.brouillon ? badge(`v${o.brouillon.numero}`, 'warn') : '')],
      ['Contrats en vigueur', (o) => String(o.versions.reduce((n, v) => n + v.contrats, 0))],
    ], rows, { empty: 'Catalogue vide : créez un premier service socle.', onrow: (o) => { location.hash = `#/catalogue/${o.id}`; } })));
}

function createOffre(services) {
  const kind = select([['service', 'Service socle'], ['option', 'Option d’un service']], 'service');
  const svc = select(services.map((s) => [String(s.id), `${s.libelle} (${s.code})`]), null);
  const svcField = field('Service', svc);
  const code = h('input', { required: true, maxlength: 40, pattern: '[a-z][a-z0-9_-]+', autocomplete: 'off' });
  const lib = h('input', { required: true, maxlength: 120 });
  const desc = h('textarea', { rows: 3, maxlength: 4000 });
  const sync = () => { svcField.hidden = kind.value !== 'option'; };
  kind.addEventListener('change', sync);
  sync();
  const dlg = modal('Nouvelle offre', h('div', { class: 'stack' }, field('Type', kind), svcField,
    field('Code', code, 'Minuscules, chiffres, - et _. Définitif.'), field('Libellé', lib), field('Description', desc)), [
    button('Annuler', () => dlg.close(), 'ghost'),
    button('Créer', async () => {
      try {
        const body = { kind: kind.value, code: code.value.trim(), libelle: lib.value, description: desc.value,
          service_id: kind.value === 'option' ? Number(svc.value) : null };
        const { offre } = await api('/api/catalogue/offres', { method: 'POST', body });
        dlg.close();
        location.hash = `#/catalogue/${offre.id}`;
      } catch (e) { showError(e); }
    }, 'primary')]);
}

function gridDialog() {
  const d = h('input', { type: 'date', value: today(), required: true });
  const dlg = modal('Grille tarifaire', h('div', { class: 'stack' }, field('Prix en vigueur le', d),
    h('p', { class: 'small', text: 'Document interne : dernière version publiée de chaque offre à cette date (CSV).' })), [
    button('Fermer', () => dlg.close(), 'ghost'),
    button('Télécharger', () => download(`/api/catalogue/grille.csv?date=${encodeURIComponent(d.value)}`, 'grille.csv').catch(showError), 'primary')]);
}

function importDialog() {
  const file = h('input', { type: 'file', accept: '.json,application/json' });
  const out = h('div', { class: 'stack' });
  let data = null;
  const apply = button('Appliquer', async () => {
    try {
      const { plan } = await api('/api/catalogue/import/appliquer', { method: 'POST', body: data });
      dlg.close();
      toast(`Import appliqué : ${plan.offres_nouvelles.length} offre(s), ${plan.versions_nouvelles.length} version(s) ajoutée(s)`);
      location.hash = '#/catalogue';
      window.dispatchEvent(new HashChangeEvent('hashchange'));
    } catch (e) { showError(e); }
  }, 'primary');
  apply.disabled = true;
  file.addEventListener('change', async () => {
    apply.disabled = true;
    clear(out);
    const f = file.files[0];
    if (!f) return;
    if (f.size > 1_900_000) { toast('Fichier trop volumineux (2 Mo au plus)', 'bad'); return; }
    try { data = JSON.parse(await f.text()); } catch { toast('Fichier JSON illisible', 'bad'); return; }
    try {
      const { plan } = await api('/api/catalogue/import/apercu', { method: 'POST', body: data });
      const list = (title, items) => (items.length ? h('div', {}, h('strong', { text: `${title} (${items.length})` }),
        h('ul', {}, items.slice(0, 50).map((x) => h('li', { text: x })))) : null);
      clear(out, list('Offres nouvelles', plan.offres_nouvelles), list('Versions nouvelles', plan.versions_nouvelles),
        list('Brouillons remplacés', plan.brouillons_remplaces), list('Retraits de la vente', plan.retraits),
        h('p', { class: 'small', text: `${plan.identiques} version(s) identique(s) déjà présente(s).` }),
        list('Conflits (import refusé)', plan.conflits));
      apply.disabled = plan.conflits.length > 0;
    } catch (e) { showError(e); }
  });
  const dlg = modal('Importer un catalogue', h('div', { class: 'stack' },
    h('p', { class: 'small', text: 'Fichier exporté par SCOPE. Aperçu d’abord ; aucune version publiée n’est jamais écrasée.' }), file, out),
  [button('Fermer', () => dlg.close(), 'ghost'), apply]);
}

// ---------------------------------------------------------------- fiche d'une offre
export async function viewOffre(main, id, selectId = null) {
  const [{ offre }, { offres }] = await Promise.all([api(`/api/catalogue/offres/${id}`), api('/api/catalogue')]);
  const write = can('catalogue.write');
  const versions = [...offre.versions].sort((a, b) => b.numero - a.numero);
  let current = versions.find((v) => v.id === selectId) || versions.find((v) => v.etat === 'brouillon') || versions[0];
  const editor = h('div');
  const lib = h('input', { value: offre.libelle, maxlength: 120, disabled: !write });
  const desc = h('textarea', { rows: 3, maxlength: 4000, disabled: !write, value: offre.description });
  const vlist = h('div', { class: 'versions' });
  const renderList = () => clear(vlist, versions.map((v) => h('button', { type: 'button', class: `vchip ${v === current ? 'on' : ''}`,
    onclick: () => { current = v; renderList(); renderEditor(); } },
  `v${v.numero} `, badge(state.meta.etats_offre[v.etat], ETAT_KIND[v.etat]), v.date_effet ? ` ${v.date_effet}` : '')),
  write && !versions.some((v) => v.etat === 'brouillon') ? button('Nouvelle version', async () => {
    try {
      const { version } = await api(`/api/catalogue/offres/${id}/versions`, { method: 'POST' });
      await viewOffre(main, id, version.id);
    } catch (e) { showError(e); }
  }) : null);
  const renderEditor = () => clear(editor, versionView(main, offre, offres, current, write));
  clear(main,
    h('p', { class: 'crumbs' }, h('a', { href: '#/catalogue', text: 'Catalogue' }), ' › ', offre.libelle),
    h('div', { class: 'page-head' }, h('h1', { text: offre.libelle }), h('code', { text: offre.code }), badge(state.meta.kinds[offre.kind])),
    offre.service ? h('p', {}, 'Option du service ', h('a', { href: `#/catalogue/${offre.service.id}`, text: offre.service.libelle })) : null,
    offre.options && offre.options.length ? h('p', {}, 'Options : ', offre.options.map((o, i) => [i ? ', ' : '', h('a', { href: `#/catalogue/${o.id}`, text: o.libelle })])) : null,
    h('section', { class: 'card stack' }, h('h2', { text: 'Présentation' }), field('Libellé', lib), field('Description', desc),
      write ? h('div', { class: 'actions' }, button('Enregistrer', async () => {
        try { await api(`/api/catalogue/offres/${id}`, { method: 'PUT', body: { libelle: lib.value, description: desc.value } }); toast('Offre enregistrée'); } catch (e) { showError(e); }
      })) : null),
    h('section', { class: 'card' }, h('h2', { text: 'Versions' }), vlist, editor));
  renderList();
  renderEditor();
}

function versionView(main, offre, offres, v, write) {
  const editable = write && v.etat === 'brouillon';
  const champs = champsEditor(v.champs, editable);
  const tarif = tarifEditor(v.tarif, editable);
  const couts = v.cout_prevu === null ? null : coutsEditor(v.cout_prevu, editable);
  const others = offres.filter((o) => o.id !== offre.id);
  const liens = offre.kind === 'option' ? liensEditor(v, others, editable) : null;
  const note = h('textarea', { rows: 2, maxlength: 2000, disabled: !editable, value: v.note });
  const body = () => ({ champs: champs.get(), tarif: tarif.get(), cout_prevu: couts ? couts.get() : [],
    dependances: liens ? liens.get().dependances : [], incompatibilites: liens ? liens.get().incompatibilites : [], note: note.value });
  const save = async () => {
    const { version } = await api(`/api/catalogue/versions/${v.id}`, { method: 'PUT', body: body() });
    return version;
  };
  const meta = h('p', { class: 'small' }, `Créée par ${v.cree_par} le ${fmtDate(v.cree_le)}`,
    v.publie_par ? ` · publiée par ${v.publie_par} le ${fmtDate(v.publie_le)}` : '',
    v.retire_par ? ` · retirée par ${v.retire_par} le ${fmtDate(v.retire_le)}` : '');
  const actions = h('div', { class: 'actions' });
  if (editable) {
    const dateEffet = h('input', { type: 'date', value: today() });
    actions.append(
      button('Enregistrer le brouillon', async () => { try { await save(); toast('Brouillon enregistré'); } catch (e) { showError(e); } }, 'primary'),
      h('span', { class: 'sep' }), field('Date d’effet', dateEffet),
      button('Publier', async () => {
        try {
          await save();
          await api(`/api/catalogue/versions/${v.id}/publier`, { method: 'POST', body: { date_effet: dateEffet.value } });
          toast(`Version ${v.numero} publiée`);
          await viewOffre(main, offre.id, v.id);
        } catch (e) { showError(e); }
      }),
      button('Supprimer le brouillon', async () => {
        if (!window.confirm('Supprimer ce brouillon ?')) return;
        try {
          const r = await api(`/api/catalogue/versions/${v.id}`, { method: 'DELETE' });
          if (r.offre_supprimee) location.hash = '#/catalogue'; else await viewOffre(main, offre.id);
        } catch (e) { showError(e); }
      }, 'danger'));
  } else {
    if (write && v.etat === 'publiee') {
      actions.append(button('Retirer de la vente', async () => {
        if (!window.confirm('Retirer cette version de la vente ? Les contrats qui l’ont souscrite la gardent.')) return;
        try { await api(`/api/catalogue/versions/${v.id}/retirer`, { method: 'POST' }); await viewOffre(main, offre.id, v.id); } catch (e) { showError(e); }
      }, 'danger'));
    }
    if (can('contrats.read') && v.etat !== 'brouillon') {
      actions.append(button('Contrats concernés', async () => {
        try {
          const { contrats } = await api(`/api/catalogue/versions/${v.id}/contrats`);
          const dlg = modal(`Contrats utilisant ${offre.code} v${v.numero}`, table([
            ['Contrat', (c) => h('a', { href: `#/contrats/${c.id}`, text: c.reference, onclick: () => dlg.close() })],
            ['Client', (c) => c.raison_sociale], ['Version du contrat', (c) => `v${c.numero} (${state.meta.etats_contrat[c.etat]})`],
          ], contrats, { empty: 'Aucun contrat' }), [button('Fermer', () => dlg.close(), 'ghost')]);
        } catch (e) { showError(e); }
      }));
    }
  }
  return h('div', { class: 'stack' }, meta,
    !editable && v.etat === 'brouillon' ? h('p', { class: 'small', text: 'Brouillon en lecture seule (droit catalogue.write requis).' }) : null,
    h('h3', { text: 'Paramètres (constructeur de champs)' }), champs.el,
    h('h3', { text: 'Tarif' }), tarif.el,
    couts ? [h('h3', { text: 'Coût de revient prévisionnel' }), couts.el] : null,
    liens ? [h('h3', { text: 'Dépendances et incompatibilités' }), liens.el] : null,
    field('Note interne', note), actions);
}

// ---------------------------------------------------------------- constructeur de champs
function champsEditor(initial, editable) {
  const rows = [];
  const box = h('div', { class: 'stack' });
  const list = h('div', { class: 'stack' });
  const types = Object.entries(state.meta.types);
  const mesures = [['', '— aucune —'], ...Object.entries(state.meta.mesures).map(([k, m]) => [k, `${m.libelle} (${m.unite})`])];
  const render = () => clear(list, rows.length ? rows.map((r, i) => r.el(i)) : h('p', { class: 'empty', text: 'Aucun paramètre : l’offre se souscrit telle quelle.' }));
  function makeRow(c = {}) {
    const dis = !editable;
    const code = h('input', { value: c.code || '', maxlength: 40, disabled: dis, placeholder: 'code', class: 'w-code' });
    const libelle = h('input', { value: c.libelle || '', maxlength: 120, disabled: dis, placeholder: 'Libellé' });
    const type = select(types, c.type || 'entier', { disabled: dis });
    const unite = h('input', { value: c.unite || '', maxlength: 20, disabled: dis, placeholder: 'unité', class: 'w-s' });
    const min = h('input', { value: c.min ?? '', disabled: dis, placeholder: 'min', class: 'w-s', inputmode: 'decimal' });
    const max = h('input', { value: c.max ?? '', disabled: dis, placeholder: 'max', class: 'w-s', inputmode: 'decimal' });
    const choix = h('input', { value: (c.choix || []).join(' | '), disabled: dis, placeholder: 'choix séparés par |' });
    const defaut = h('input', { value: c.defaut == null ? '' : String(c.defaut), disabled: dis, placeholder: 'valeur par défaut' });
    const oblig = h('input', { type: 'checkbox', checked: c.obligatoire !== false, disabled: dis });
    const quant = h('input', { type: 'checkbox', checked: Boolean(c.quantite_tarifee), disabled: dis });
    const mesure = select(mesures, c.mesure || '', { disabled: dis });
    const ecart = h('input', { value: c.ecart_pct ?? '', disabled: dis, placeholder: '%', class: 'w-xs', inputmode: 'numeric' });
    const aide = h('input', { value: c.aide || '', maxlength: 300, disabled: dis, placeholder: 'aide affichée au contrat' });
    const sync = () => {
      const num = ['entier', 'decimal'].includes(type.value);
      for (const x of [min, max, quant, mesure]) x.disabled = dis || !num;
      ecart.disabled = dis || !num || !mesure.value;
      choix.disabled = dis || type.value !== 'liste';
    };
    type.addEventListener('change', sync);
    mesure.addEventListener('change', sync);
    sync();
    const row = {
      get() {
        const t = type.value;
        const num = ['entier', 'decimal'].includes(t);
        let def = defaut.value.trim();
        if (def === '') def = null;
        else if (t === 'booleen') def = ['oui', 'true', '1'].includes(def.toLowerCase());
        else if (t === 'duree_mois') def = Number.parseInt(def, 10);
        return { code: code.value.trim(), libelle: libelle.value.trim(), type: t, unite: unite.value.trim(), aide: aide.value.trim(),
          min: num && min.value.trim() ? min.value.trim() : null, max: num && max.value.trim() ? max.value.trim() : null,
          choix: t === 'liste' ? choix.value.split('|').map((x) => x.trim()).filter(Boolean) : [],
          defaut: def, obligatoire: oblig.checked, quantite_tarifee: num && quant.checked,
          mesure: num && mesure.value ? mesure.value : null, ecart_pct: num && mesure.value && ecart.value.trim() !== '' ? Number(ecart.value) : null };
      },
      el(i) {
        return h('div', { class: 'champ' },
          h('div', { class: 'row' }, code, libelle, type, unite),
          h('div', { class: 'row' }, min, max, choix, defaut),
          h('div', { class: 'row' }, h('label', { class: 'check' }, oblig, 'Obligatoire'), h('label', { class: 'check' }, quant, 'Quantité tarifée'),
            h('label', { class: 'inline' }, 'Lié à la mesure Bleuet ', mesure), h('label', { class: 'inline' }, 'écart toléré ', ecart, ' %')),
          h('div', { class: 'row' }, aide),
          editable ? h('div', { class: 'row end' },
            button('↑', () => { if (i > 0) { [rows[i - 1], rows[i]] = [rows[i], rows[i - 1]]; render(); } }, 'ghost small'),
            button('↓', () => { if (i < rows.length - 1) { [rows[i + 1], rows[i]] = [rows[i], rows[i + 1]]; render(); } }, 'ghost small'),
            button('Retirer', () => { rows.splice(i, 1); render(); }, 'ghost small danger')) : null);
      },
    };
    return row;
  }
  for (const c of initial || []) rows.push(makeRow(c));
  box.append(list);
  if (editable) box.append(h('div', {}, button('Ajouter un paramètre', () => { rows.push(makeRow()); render(); })));
  render();
  return { el: box, get: () => rows.map((r) => r.get()) };
}

// ---------------------------------------------------------------- tarif
function tarifEditor(initial, editable) {
  const t = initial && initial.mode ? initial : { mode: 'forfait', periodicite: 'mensuel', prix_cents: null, paliers: [] };
  const dis = !editable;
  const mode = select(Object.entries(state.meta.modes), t.mode, { disabled: dis });
  const per = select(Object.entries(state.meta.periodicites), t.periodicite || 'mensuel', { disabled: dis });
  const prix = h('input', { value: centsInput(t.prix_cents), disabled: dis, inputmode: 'decimal', class: 'w-m' });
  const paliers = (t.paliers && t.paliers.length ? t.paliers : [{ jusqua: '', prix_cents: null }, { jusqua: null, prix_cents: null }])
    .map((p) => ({ jusqua: h('input', { value: p.jusqua ?? '', disabled: dis, class: 'w-m', inputmode: 'decimal' }),
      prix: h('input', { value: centsInput(p.prix_cents), disabled: dis, class: 'w-m', inputmode: 'decimal' }) }));
  const tiersBox = h('div', { class: 'stack' });
  const prixField = field('Prix HT (€)', prix);
  const perField = field('Périodicité', per);
  const renderTiers = () => {
    clear(tiersBox, h('table', { class: 'grid compact' }, h('thead', {}, h('tr', {}, h('th', { text: 'Jusqu’à (quantité)' }), h('th', { text: 'Prix unitaire HT (€)' }), h('th'))),
      h('tbody', {}, paliers.map((p, i) => {
        const last = i === paliers.length - 1;
        p.jusqua.disabled = dis || last;
        if (last) p.jusqua.value = '';
        return h('tr', {}, h('td', {}, last ? 'au-delà' : p.jusqua), h('td', {}, p.prix),
          h('td', {}, editable && paliers.length > 2 ? button('Retirer', () => { paliers.splice(i, 1); renderTiers(); }, 'ghost small') : null));
      }))),
    editable ? h('div', {}, button('Ajouter un palier', () => {
      paliers.splice(paliers.length - 1, 0, { jusqua: h('input', { class: 'w-m', inputmode: 'decimal' }), prix: h('input', { class: 'w-m', inputmode: 'decimal' }) });
      renderTiers();
    }, 'ghost small')) : null);
  };
  const sync = () => {
    const m = mode.value;
    perField.hidden = m === 'ponctuel';
    prixField.hidden = !['forfait', 'unitaire', 'ponctuel'].includes(m);
    tiersBox.hidden = !['paliers', 'tranches'].includes(m);
  };
  mode.addEventListener('change', sync);
  renderTiers();
  sync();
  const el = h('div', { class: 'stack' }, h('div', { class: 'row' }, field('Mode', mode), perField, prixField), tiersBox,
    h('p', { class: 'small', text: 'Unitaire, paliers et tranches exigent un paramètre « quantité tarifée ». Prix en euros HT, deux décimales au plus.' }));
  const cents = (input, what) => {
    const c = toCents(input.value);
    if (c == null) throw new Error(`${what} : montant en euros attendu`);
    return c;
  };
  return {
    el,
    get() {
      const m = mode.value;
      if (!editable && !(initial && initial.mode)) return {};
      const out = { mode: m };
      if (m !== 'ponctuel') out.periodicite = per.value;
      if (['forfait', 'unitaire', 'ponctuel'].includes(m)) {
        if (prix.value.trim() === '') return {};       // tarif pas encore saisi : brouillon enregistrable sans tarif
        out.prix_cents = cents(prix, 'Prix');
      } else {
        out.paliers = paliers.map((p, i) => ({ jusqua: i === paliers.length - 1 ? null : p.jusqua.value.trim().replace(',', '.'),
          prix_cents: cents(p.prix, `Palier ${i + 1}`) }));
      }
      return out;
    },
  };
}

// ---------------------------------------------------------------- coûts prévisionnels
function coutsEditor(initial, editable) {
  const dis = !editable;
  const rows = [];
  const list = h('div', { class: 'stack' });
  const postes = Object.entries(state.meta.postes).map(([k, p]) => [k, `${p.libelle} (${p.unite})`]);
  const bases = Object.entries(state.meta.bases);
  const render = () => clear(list, rows.length ? rows.map((r, i) => h('div', { class: 'row' }, r.poste, r.quantite, r.base, r.montant, r.note,
    editable ? button('Retirer', () => { rows.splice(i, 1); render(); }, 'ghost small') : null))
    : h('p', { class: 'empty', text: 'Aucune hypothèse de coût.' }));
  const make = (c = {}) => {
    const r = { poste: select(postes, c.poste || 'heure_analyste_n1', { disabled: dis }),
      quantite: h('input', { value: c.quantite ?? '', disabled: dis, class: 'w-s', inputmode: 'decimal', placeholder: 'quantité' }),
      base: select(bases, c.base || 'mois', { disabled: dis }),
      montant: h('input', { value: centsInput(c.montant_cents), disabled: dis, class: 'w-m', inputmode: 'decimal', placeholder: 'montant €' }),
      note: h('input', { value: c.note || '', maxlength: 120, disabled: dis, placeholder: 'note' }) };
    const sync = () => { r.montant.hidden = r.poste.value !== 'autre'; };
    r.poste.addEventListener('change', sync);
    sync();
    return r;
  };
  for (const c of initial || []) rows.push(make(c));
  render();
  const el = h('div', { class: 'stack' }, h('p', { class: 'small', text: 'Hypothèses par mois, ou par unité de quantité tarifée et par mois. Valorisées en euros par le référentiel de coûts (lot 4), puis comparées au coût mesuré.' }),
    list, editable ? h('div', {}, button('Ajouter une hypothèse', () => { rows.push(make()); render(); })) : null);
  return {
    el,
    get: () => rows.map((r) => {
      const o = { poste: r.poste.value, quantite: r.quantite.value.trim().replace(',', '.'), base: r.base.value, note: r.note.value.trim() };
      if (r.poste.value === 'autre') {
        const c = toCents(r.montant.value);
        if (c == null) throw new Error('Coût « autre » : montant en euros attendu');
        o.montant_cents = c;
      }
      return o;
    }),
  };
}

function liensEditor(v, others, editable) {
  const dis = !editable;
  const mk = (selected) => others.map((o) => ({ code: o.code, box: h('input', { type: 'checkbox', checked: selected.includes(o.code), disabled: dis }), libelle: o.libelle }));
  const deps = mk(v.dependances);
  const incs = mk(v.incompatibilites);
  const col = (title, items) => h('div', { class: 'stack' }, h('strong', { text: title }),
    items.length ? items.map((x) => h('label', { class: 'check' }, x.box, `${x.libelle} `, h('code', { text: x.code }))) : h('p', { class: 'empty', text: 'Aucune autre offre' }));
  return {
    el: h('div', { class: 'cols' }, col('Exige', deps), col('Incompatible avec', incs)),
    get: () => ({ dependances: deps.filter((x) => x.box.checked).map((x) => x.code), incompatibilites: incs.filter((x) => x.box.checked).map((x) => x.code) }),
  };
}

