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
    ], contrats, { empty: 'Aucun contrat', onrow: (c) => { location.hash = `#/contrats/${c.id}`; } })));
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
