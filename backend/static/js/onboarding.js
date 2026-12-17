// Assistant d'intégration d'un client : fiche, services et options, conditions, récapitulatif chiffré, puis création du
// client et du contrat en une seule opération (POST /api/onboarding). Chaque « Suivant » fait valider l'étape par le
// serveur (aperçu sans écriture) ; la saisie reste en mémoire tant que la page n'est pas rechargée.
import { api, download } from './api.js';
import { button, clear, dateFr, eur, field, h, select, toast, today } from './dom.js';
import { linesTable, paramInput, totauxView } from './contrats.js';
import { can, showError } from './state.js';

const ETAPES = [['client', 'Client'], ['services', 'Services'], ['conditions', 'Conditions'], ['recap', 'Récapitulatif']];
const DUREES = [['12', '12 mois'], ['24', '24 mois'], ['36', '36 mois'], ['', 'Sans date de fin'], ['libre', 'Autre date de fin']];
const neuf = () => ({ etape: 0, mode: 'nouveau', client_id: '', namespace: '', raison_sociale: '', reference: '', refProposee: false,
  choix: {}, date_debut: today(), duree: '36', date_fin: '', reconduction: true, preavis: '3', note: '', apercu: null });
let st = neuf();

/** Date ISO + n mois − 1 jour (un contrat de 12 mois au 1er mars finit le dernier jour de février). */
function finApres(debut, mois) {
  const d = new Date(`${debut}T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return '';
  const day = d.getUTCDate();
  d.setUTCDate(1);
  d.setUTCMonth(d.getUTCMonth() + mois);
  const last = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 0)).getUTCDate();
  d.setUTCDate(Math.min(day, last));
  d.setUTCDate(d.getUTCDate() - 1);
  return d.toISOString().slice(0, 10);
}
const dateFin = () => (st.duree === 'libre' ? (st.date_fin || null) : (st.duree ? finApres(st.date_debut, Number(st.duree)) || null : null));

export async function viewOnboarding(main) {
  if (!can('contrats.write')) { clear(main, h('p', { class: 'empty', text: 'Votre rôle ne permet pas de saisir un contrat.' })); return; }
  const [{ versions }, clientsResp] = await Promise.all([api('/api/catalogue/vente'), can('clients.read') ? api('/api/clients') : { clients: [] }]);
  if (!st.refProposee) {
    try { st.reference = (await api('/api/onboarding/reference')).reference; } catch { /* la référence se saisit à la main */ }
    st.refProposee = true;
  }
  if (!can('clients.write')) st.mode = 'existant';
  // Dernière version en vente de chaque offre
  const offres = new Map();
  for (const v of versions) if (v.etat === 'publiee' && (!offres.has(v.offre_id) || offres.get(v.offre_id).numero < v.numero)) offres.set(v.offre_id, v);
  const services = [...offres.values()].filter((o) => o.kind === 'service');
  const optionsDe = (s) => [...offres.values()].filter((o) => o.kind === 'option' && o.service_id === s.offre_id);
  const choisi = (o) => st.choix[o.id] || null;
  const lignes = () => services.flatMap((s) => (choisi(s) ? [s, ...optionsDe(s).filter(choisi)] : []))
    .map((o) => ({ offre_version_id: o.id, params: choisi(o).params, remise_pct: choisi(o).remise.trim() === '' ? null : choisi(o).remise.trim().replace(',', '.') }));
  const corps = () => ({ ...(st.mode === 'existant' ? { client_id: Number(st.client_id) || null } : { namespace: st.namespace.trim(), raison_sociale: st.raison_sociale }),
    reference: st.reference.trim(), date_debut: st.date_debut || null, date_fin: dateFin(), reconduction: st.reconduction,
    preavis_mois: Number.parseInt(st.preavis || '0', 10), note: st.note, lignes: lignes() });

  const body = h('section', { class: 'card stack' });
  const side = h('aside', { class: 'card wizard-side' });
  const steps = h('ol', { class: 'steps' });
  const valider = async (jusqua) => { st.apercu = await api(`/api/onboarding/apercu?jusqua=${jusqua}`, { method: 'POST', body: corps() }); return st.apercu; };
  const aller = async (i) => {
    try {
      if (i > st.etape) await valider(ETAPES[Math.min(i, 3) - 1][0]);
      st.etape = i;
      draw();
      main.focus({ preventScroll: true });
    } catch (e) { showError(e); }
  };
  const navBar = (suivant = 'Continuer') => h('div', { class: 'wizard-nav' },
    st.etape ? button('Retour', () => aller(st.etape - 1), 'ghost') : h('span'),
    st.etape < 3 ? button(suivant, () => aller(st.etape + 1), 'primary') : null);

  // -------- étape 1 : client
  function stepClient() {
    const ns = h('input', { value: st.namespace, maxlength: 100, autocomplete: 'off', placeholder: 'exemple_client', oninput: (e) => { st.namespace = e.target.value; drawSide(); } });
    const rs = h('input', { value: st.raison_sociale, maxlength: 200, oninput: (e) => { st.raison_sociale = e.target.value; drawSide(); } });
    const ref = h('input', { value: st.reference, maxlength: 50, autocomplete: 'off', class: 'w-wide', oninput: (e) => { st.reference = e.target.value; drawSide(); } });
    const sel = select([['', 'Choisir un client'], ...clientsResp.clients.map((c) => [String(c.id), `${c.raison_sociale} (${c.namespace})`])], st.client_id);
    sel.addEventListener('change', () => { st.client_id = sel.value; drawSide(); });
    const mode = (id, label) => h('button', { type: 'button', 'aria-pressed': st.mode === id ? 'true' : 'false', onclick: () => { st.mode = id; draw(); } }, label);
    return [h('h2', { text: 'Qui est le client ?' }),
      can('clients.write') && clientsResp.clients.length ? h('div', { class: 'seg', role: 'group', 'aria-label': 'Client nouveau ou existant' }, mode('nouveau', 'Nouveau client'), mode('existant', 'Client existant')) : null,
      st.mode === 'nouveau' ? [
        field('Raison sociale', rs),
        field('Identifiant Bleuet', ns, 'Le data_stream.namespace du client dans Bleuet : minuscules, chiffres, _ et point. Il relie le contrat aux mesures et ne pourra plus changer.')]
        : field('Client', sel, clientsResp.clients.length ? null : 'Aucun client enregistré.'),
      field('Référence du contrat', ref, 'Proposée automatiquement, modifiable. Elle doit être unique.'),
      navBar()];
  }

  // -------- étape 2 : services et options
  function offerCard(o, opts = []) {
    const c = choisi(o);
    const box = h('input', { type: 'checkbox', checked: Boolean(c), onchange: () => {
      if (box.checked) st.choix[o.id] = { params: {}, remise: '' }; else { delete st.choix[o.id]; for (const x of opts) delete st.choix[x.id]; }
      draw();
    } });
    const remise = c ? h('input', { value: c.remise, class: 'w-xs', inputmode: 'decimal', placeholder: '0', 'aria-label': `Remise sur ${o.libelle} en pourcentage`,
      oninput: (e) => { c.remise = e.target.value; rafraichir(); } }) : null;
    const params = c && o.champs.length ? h('div', { class: 'params', oninput: rafraichir, onchange: rafraichir }, o.champs.map((f) => paramInput(f, c, true))) : null;
    return h('div', { class: `offer ${c ? 'on' : ''} ${o.kind === 'option' ? 'opt' : ''}` },
      h('label', {}, box, h('span', {}, h('span', { class: 'strong', text: o.libelle }), o.description ? [h('br'), h('span', { class: 'small', text: o.description })] : null)),
      c ? h('div', { class: 'sub' }, params, h('label', { class: 'inline small' }, 'Remise ', remise, ' %'),
        opts.length ? [h('h3', { text: 'Options' }), opts.map((x) => offerCard(x))] : null) : null);
  }
  let timer = null;
  function rafraichir() {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      if (!lignes().length) { st.apercu = null; drawSide(); return; }
      try { await valider('services'); } catch { st.apercu = null; }
      drawSide();
    }, 350);
  }
  function stepServices() {
    return [h('h2', { text: 'Quels services souscrit-il ?' }),
      services.length ? services.map((s) => offerCard(s, optionsDe(s)))
        : h('p', { class: 'empty' }, 'Aucun service publié au catalogue. ', can('catalogue.read') ? h('a', { href: '#/catalogue', text: 'Ouvrir le catalogue' }) : null),
      navBar()];
  }

  // -------- étape 3 : conditions
  function stepConditions() {
    const debut = h('input', { type: 'date', value: st.date_debut, required: true, onchange: (e) => { st.date_debut = e.target.value; draw(); } });
    const duree = select(DUREES, st.duree);
    duree.addEventListener('change', () => { st.duree = duree.value; if (st.duree === 'libre' && !st.date_fin) st.date_fin = finApres(st.date_debut, 36); draw(); });
    const fin = h('input', { type: 'date', value: dateFin() || '', disabled: st.duree !== 'libre', onchange: (e) => { st.date_fin = e.target.value; drawSide(); } });
    const recon = h('input', { type: 'checkbox', checked: st.reconduction, onchange: (e) => { st.reconduction = e.target.checked; drawSide(); } });
    const preavis = h('input', { type: 'number', min: 0, max: 24, value: st.preavis, class: 'w-xs', oninput: (e) => { st.preavis = e.target.value; } });
    const note = h('textarea', { rows: 3, maxlength: 2000, value: st.note, oninput: (e) => { st.note = e.target.value; } });
    return [h('h2', { text: 'À quelles conditions ?' }),
      h('div', { class: 'row' }, field('Date d’effet', debut), field('Durée', duree), st.duree ? field('Date de fin', fin) : null),
      h('div', { class: 'row' }, h('label', { class: 'check' }, recon, 'Reconduction tacite'), field('Préavis (mois)', preavis)),
      field('Observations', note, 'Facultatif. Reprises dans le PDF du contrat.'),
      navBar('Voir le récapitulatif')];
  }

  // -------- étape 4 : récapitulatif et création
  function stepRecap() {
    const a = st.apercu;
    const creer = async (vigueur) => {
      if (vigueur && !window.confirm(`Créer le contrat ${a.reference} et le mettre en vigueur au ${dateFr(a.conditions.date_debut)} ?`)) return;
      try {
        const r = await api(`/api/onboarding?vigueur=${vigueur ? 'true' : 'false'}`, { method: 'POST', body: corps() });
        st = neuf();
        fini(main, r, vigueur);
      } catch (e) { showError(e); }
    };
    return [h('h2', { text: 'Tout est-il correct ?' }),
      h('p', {}, h('span', { class: 'strong', text: a.client.raison_sociale }), ' ', h('code', { text: a.client.namespace }),
        a.client.nouveau ? ' — nouveau client, la fiche sera créée' : ' — client existant'),
      h('p', { class: 'small', text: `Contrat ${a.reference}, effet le ${dateFr(a.conditions.date_debut)}, ${a.conditions.date_fin ? `fin le ${dateFr(a.conditions.date_fin)}` : 'sans date de fin'}, `
        + `${a.conditions.reconduction ? 'reconduction tacite' : 'sans reconduction'}, préavis de ${a.conditions.preavis_mois} mois.` }),
      linesTable(a.lignes), totauxView(a.totaux),
      a.problemes.length ? h('div', { class: 'warnbox' }, h('strong', { text: 'À corriger avant une mise en vigueur' }), h('ul', {}, a.problemes.map((p) => h('li', { text: p })))) : null,
      h('div', { class: 'wizard-nav' }, button('Retour', () => aller(2), 'ghost'),
        h('div', { class: 'actions' },
          button('Créer en préparation', () => creer(false), can('contrats.vigueur') && !a.problemes.length ? '' : 'primary'),
          can('contrats.vigueur') && !a.problemes.length ? button('Créer et mettre en vigueur', () => creer(true), 'primary') : null))];
  }

  function drawSide() {
    const a = st.apercu;
    const cl = st.mode === 'existant' ? clientsResp.clients.find((c) => String(c.id) === st.client_id) : null;
    const nom = cl ? cl.raison_sociale : st.raison_sociale;
    const n = lignes().length;
    clear(side, h('h2', { text: 'En cours' }), h('dl', {},
      h('div', {}, h('dt', { text: 'Client' }), h('dd', { text: nom || '—' })),
      h('div', {}, h('dt', { text: 'Contrat' }), h('dd', { text: st.reference || '—' })),
      h('div', {}, h('dt', { text: 'Services et options' }), h('dd', { text: n ? `${n} ligne${n > 1 ? 's' : ''}` : '—' })),
      h('div', {}, h('dt', { text: 'Récurrent mensuel' }), h('dd', { class: 'big', text: a && a.totaux && n ? eur(a.totaux.mensuel_cents) : '—' })),
      a && a.totaux && n && a.totaux.ponctuel_cents ? h('div', {}, h('dt', { text: 'Montants uniques' }), h('dd', { text: eur(a.totaux.ponctuel_cents) })) : null,
      st.etape >= 2 ? h('div', {}, h('dt', { text: 'Période' }), h('dd', { text: `${dateFr(st.date_debut)} → ${dateFin() ? dateFr(dateFin()) : 'sans fin'}` })) : null),
    st.etape === 1 && n && !(a && a.totaux) ? h('p', { class: 'small', text: 'Le prix s’affiche dès que les paramètres obligatoires sont remplis.' }) : null,
    h('p', {}, button('Tout effacer', () => { if (window.confirm('Effacer la saisie de l’assistant ?')) { st = neuf(); viewOnboarding(main); } }, 'ghost small')));
  }

  function draw() {
    clear(steps, ETAPES.map(([, label], i) => h('li', { class: i < st.etape ? 'done' : '', 'aria-current': i === st.etape ? 'step' : null },
      h('span', { class: 'n', text: i < st.etape ? '✓' : String(i + 1) }),
      i < st.etape ? h('button', { type: 'button', onclick: () => aller(i) }, label) : label)));
    clear(body, [stepClient, stepServices, stepConditions, stepRecap][st.etape]());
    drawSide();
  }
  clear(main, h('div', { class: 'page-head' }, h('h1', { text: 'Intégrer un client' })),
    h('p', { class: 'lede', text: 'Quatre étapes pour créer la fiche du client et son contrat. Rien n’est enregistré avant la dernière.' }),
    steps, h('div', { class: 'wizard' }, body, side));
  draw();
}

function fini(main, r, vigueur) {
  const c = r.contrat;
  const v = c.en_vigueur || c.brouillon;
  toast(vigueur ? 'Contrat créé et mis en vigueur' : 'Contrat créé en préparation');
  clear(main, h('div', { class: 'page-head' }, h('h1', { text: `${c.raison_sociale} est intégré` })),
    h('section', { class: 'card stack' },
      h('p', {}, r.client_cree ? 'La fiche du client est créée. ' : '', `Le contrat ${c.reference} est ${vigueur ? `en vigueur au ${dateFr(v.date_debut)}` : 'en préparation'}, pour `,
        h('strong', { text: `${eur(v.totaux.mensuel_cents)} par mois` }), '.'),
      h('div', { class: 'actions' },
        button('Ouvrir le contrat', () => { location.hash = `#/contrats/${c.id}`; }, 'primary'),
        button(vigueur ? 'Télécharger le PDF du contrat' : 'Télécharger le PDF du projet', () => download(`/api/contrats/versions/${r.version_id}/pdf`, `${c.reference}.pdf`).catch(showError)),
        button('Ouvrir la fiche du client', () => { location.hash = `#/clients/${r.client_id}`; }),
        button('Intégrer un autre client', () => viewOnboarding(main), 'ghost')),
      h('h2', { text: 'Et ensuite' }),
      h('ol', { class: 'done-list' },
        vigueur ? null : h('li', { text: 'Faire relire le projet, puis mettre le contrat en vigueur depuis sa fiche.' }),
        h('li', { text: 'Faire signer le PDF et déposer l’exemplaire signé sur la version du contrat.' }),
        h('li', {}, 'Vérifier dans Bleuet que le client existe avec l’identifiant ', h('code', { text: c.namespace }), ' et qu’il est couvert par la clé de SCOPE : les mesures arrivent à la relève suivante.'),
        h('li', { text: 'Le raccordement technique (sources, intégrations) se fait dans Bleuet, pas ici.' }))));
}
