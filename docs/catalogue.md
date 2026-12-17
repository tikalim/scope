# Catalogue et contrats

## Offres et versions

- Un **service socle** se souscrit seul ; une **option** se rattache à un service et n'est valable qu'avec lui.
- Chaque offre a des **versions** : brouillon (modifiable, un seul à la fois), publiée (figée, avec une date d'effet,
  souscriptible), retirée de la vente (plus souscriptible, mais gardée par les contrats qui l'ont).
- Changer un prix ou un paramètre, c'est publier une nouvelle version. Les contrats signés gardent la leur ; un avenant
  les fait passer à la nouvelle. « Contrats concernés » liste les contrats à faire évoluer.

## Constructeur de champs

| Propriété | Règle |
|---|---|
| Code | minuscules, chiffres et `_`, 40 caractères, unique dans l'offre |
| Type | entier, décimal, liste de choix, oui / non, durée en mois |
| Bornes | nombres seulement, positives, minimum ≤ maximum |
| Défaut | validé comme une saisie |
| Quantité tarifée | un seul champ numérique par offre ; c'est la quantité que multiplient les modes unitaire, paliers et tranches |
| Mesure de Bleuet | champ numérique seulement ; écart toléré (10 % par défaut) avant alerte de dépassement (lot 3) |

Le serveur construit le validateur de chaque ligne de contrat à partir de ce schéma : rien n'est accepté hors bornes,
hors liste ou d'un type inattendu.

## Tarification

Montants en centimes HT, quantités décimales exactes, arrondi au centime (moitié vers le haut) une fois par ligne.

| Mode | Calcul | Exemple (quantité 35) |
|---|---|---|
| Forfait | montant fixe par mois ou par an | 2 500 € / mois |
| Unitaire | prix × quantité | 35 × 3 € = 105 € |
| Paliers | prix du palier atteint × toute la quantité | 0–500 à 4 €, puis 3,20 € : 35 × 4 € |
| Tranches | chaque tranche à son prix | 10 × 300 € + 25 × 200 € = 8 000 € |
| Ponctuel | montant unique | mise en service 4 500 € |

Un tarif annuel est ramené au mois en divisant par 12 (1 000 € par an = 83,33 € par mois). La remise s'exprime en
pourcentage (deux décimales) sur la ligne.

## Coûts prévisionnels

Chaque version porte des hypothèses de coût (heures d'analyste N1 à N3, astreinte, Go ingérés ou stockés, licences,
montant fixe), par mois ou par unité de quantité tarifée et par mois. Elles sont valorisées en euros par le référentiel
de coûts (lot 4) et comparées au coût mesuré. Visibles seulement avec le droit `couts.read`.

## Contrats

1. Créer le contrat (référence unique) : une version 1 en brouillon.
2. Saisir les lignes : chaque ligne souscrit une version publiée et remplit ses paramètres ; SCOPE calcule les prix.
3. Mettre en vigueur : refusé tant qu'il reste une incohérence (pas de service socle, option sans son service,
   dépendance absente, incompatibilité, offre en double, date d'effet manquante).
4. Avenant : brouillon copié de la version en vigueur ; à sa mise en vigueur, la précédente devient « remplacée » et
   les différences sont enregistrées.
5. Résiliation : date et motif ; plus d'avenant ensuite. Un contrat sans reconduction tacite dont la date de fin est
   passée s'affiche « échu ».

### Intégrer un client (assistant)

« Intégrer un client » enchaîne en quatre étapes ce qui se faisait en trois écrans : la fiche du client (ou un client
existant), les services et options avec leurs paramètres, les conditions, puis un récapitulatif chiffré. Rien n'est
enregistré avant la dernière étape ; la création écrit tout d'un coup (client, contrat, première version) et peut mettre
le contrat en vigueur si le rôle le permet. L'assistant ne couvre que le contrat : le raccordement technique se fait
dans Bleuet. Un avenant se prépare toujours depuis la fiche du contrat.

### Documents

Chaque version (contrat initial, avenant) a son bloc **Documents** :

- **PDF de la version** (ou **PDF du projet** pour un brouillon, avec le filigrane « PROJET ») : parties, durée et
  conditions, services souscrits avec paramètres, remises et prix, totaux, modifications de l'avenant, observations,
  blocs de signature. L'émetteur (raison sociale, adresse, mentions de pied de page) se règle dans Administration.
- **Déposer un PDF** : contrat signé, avenant signé, annexe ou autre pièce, avec la date de signature. Une version en
  vigueur sans exemplaire signé est signalée « Exemplaire signé manquant ».
- **Écarter** un document déposé par erreur (il reste conservé) ; **Supprimer** seulement sur un brouillon.

Droits : `contrats.read` pour générer et télécharger, `contrats.write` pour déposer, écarter et supprimer.

## Mesures de Bleuet et écarts

Une fois la liaison réglée (Administration › Liaison avec Bleuet : adresse, clé d'API de Bleuet portant le droit
« Mesures pour SCOPE », AC privée), SCOPE lit chaque jour les 7 derniers jours clos de ses clients. La fiche d'un client
montre les mesures par jour et, pour chaque paramètre de contrat lié à une mesure, l'écart entre souscrit et mesuré :

| Mesure du catalogue | Mesure lue chez Bleuet (format 2, Bleuet 3.3.1) | Valeur comparée |
|---|---|---|
| Volumétrie ingérée | Go/jour **estimés** (taille des types de message collectés) | moyenne des jours mesurés sur 30 jours |
| Événements collectés | événements du jour, tous périmètres Elastic | moyenne des jours mesurés |
| Intégrations actives | intégrations actives sur les 7 derniers jours | valeur à l'instant |
| Hôtes surveillés (postes vus) | postes ayant envoyé un événement dans la journée | maximum des jours mesurés |
| Comptes surveillés | comptes AD et Entra ID vus sur 30 jours (Entités) | valeur à l'instant |
| Stockage occupé | Go stockés (dernier relevé de la Collecte) | valeur à l'instant |
| Postes couverts | agents EDR vus récemment (section Plateformes) | valeur à l'instant |
| Alertes reçues (Elastic) | alertes Elastic du jour | total ramené à 30 jours |
| Alertes des plateformes d'éditeurs | alertes CrowdStrike, Vision One… du jour (90 jours gardés par Bleuet) | total ramené à 30 jours |
| Incidents traités | cas DFIR-IRIS ouverts | total ramené à 30 jours |

Au-delà de la tolérance du paramètre, l'écart est un **dépassement**. Agents de collecte, temps de traitement et
astreinte ne sont pas encore fournis par Bleuet : « non mesuré ». Une valeur inconnue n'est jamais remplacée par 0. Un
client cloisonné par `organization.id` seul sur une infrastructure mutualisée n'a ni Go/jour ni stockage : « non
attribuable ». La fiche client montre aussi la liste des intégrations raccordées (noms seulement).

SCOPE accepte les deux formats de Bleuet : le format 1 (branche `scope-mesures` d'origine) et le format 2 (branche
`scope-mesures-3`, Bleuet 3.3.1), qui ne lit que ce que Bleuet relève déjà pour ses propres modules (aucune requête de
plus vers Elasticsearch).

## Sorties

- Grille tarifaire interne (CSV) : dernière version publiée de chaque offre à une date.
- Export JSON du catalogue complet ; import avec aperçu. Une version publiée ou retirée déjà présente doit être
  identique, sinon l'import entier est refusé (jamais d'écrasement).
- PDF du contrat ou de l'avenant (voir « Documents »).
- Fiche d'offre PDF : lot 5 ; propositions commerciales : à venir, sur la même trame PDF.
