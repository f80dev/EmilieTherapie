# Espace patient — Firebase (Authentication + Firestore)

L'espace patient permet à chaque patient de retrouver **l'historique de ses
rendez-vous** sur `https://emiliepommier.fr/espace-patient`.

- Les **patients** et leurs **rendez-vous** sont stockés dans **Firestore**.
- L'**authentification** est assurée par **Firebase Authentication**
  (email + mot de passe).
- Les identifiants du patient sont **créés par le serveur et envoyés par
  email** à l'occasion du premier rendez-vous (aucune inscription en ligne).

---

## 1. Comment fonctionne l'accès d'un patient

| Étape | Qui | Ce qui se passe |
|---|---|---|
| 1. Demande de RDV | Patient | Une demande est envoyée depuis le site (Google Calendar + Firestore). |
| 2. Confirmation | Emilie | Le rendez-vous passe en `confirmed`. |
| 3. Premier rendez-vous | Serveur | Un compte Firebase est créé avec un mot de passe généré, et un email « Votre accès à l'espace patient » est envoyé au patient (une seule fois). |
| 4. Connexion | Patient | Le patient se connecte avec l'email + le mot de passe reçus par email. |
| 5. Historique | Patient | Il voit ses rendez-vous à venir et passés. |

Les demandes d'annulation sont transmises à Emilie (statut
`cancel_requested`) : elles n'effacent jamais le rendez-vous sans validation
humaine.

> Pour un patient ayant déjà pris rendez-vous avant la mise en place de
> l'espace patient, l'email d'accès est envoyé depuis l'espace admin
> (`/admin` → onglet **Patients** → *Envoyer les accès*).

---

## 1 ter. Le chat IA de l'espace patient (DeepSeek)

Dans l'espace patient, une section **« Parler avec l'assistant »** permet au
patient d'échanger avec une IA (DeepSeek).

- Le **prompt de la thérapeute** attaché au patient (onglet *Prompts* de la
  fiche admin) est **injecté au début de la conversation** (message système) :
  il oriente l'IA (ton, relances, consignes particulières).
- **Chaque message est enregistré dans Firestore** (`patients/{id}/chat/`).
- L'IA est **strictement orientative** : aucun diagnostic, invitation à
  consulter, et **message d'urgence immédiat** (3114 / 15 / 114) si la
  personne exprime une détresse — ce message est renvoyé même si la
  conversation est fermée.
- La **durée** et la **quantité** d'échange sont mesurées et visibles dans
  l'espace admin (onglet *Chat IA* de la fiche patient) : nombre d'échanges,
  nombre de messages, durée active, durée totale, délai moyen de réponse.
- La thérapeute peut **fixer une durée maximale de conversation** (en jours,
  à compter du premier échange) : au-delà, le chat se ferme et invite le
  patient à prendre rendez-vous **en présentiel**. Elle peut aussi fermer ou
  rouvrir la conversation à la main, et effacer l'historique.

Activation : définir `DEEPSEEK_API_KEY` sur le serveur (le navigateur ne
contacte jamais DeepSeek directement).

La partie *Patients* de l'espace admin permet de suivre chaque patient :

| Fonctionnalité | Détail |
|---|---|
| **Liste des patients** | Nom, email, téléphone, nombre de rendez-vous, notes, recommandations, prompts, dernier rendez-vous, date d'envoi des accès. |
| **Fiche du patient** | Onglet *Rendez-vous* (à venir / passés / annulés), *Notes*, *Recommandations*, *Prompts*. |
| **Annuler un rendez-vous** | Supprime l'évènement Google Calendar, passe le rendez-vous en `cancelled` et envoie un email d'annulation au patient (motif facultatif). |
| **Envoyer un message** | Email au patient (sujet + corps), signature « Bien à vous, Emilie Pommier » ajoutée automatiquement. |
| **Recommandations de lecture** | Lien + titre + commentaire : **visibles dans l'espace du patient**. |
| **Notes** | Notes personnelles : **jamais visibles** du patient. |
| **Prompts** | Consignes de travail attachées au patient ; injectées dans le chat IA en début de conversation et utilisables comme trame de message (sélecteur dans le composeur). |
| **Chat IA** | Onglet de suivi de la conversation IA : métriques (échanges, messages, durée active / totale, délai moyen de réponse), transcript complet, durée maximale de conversation, fermeture / réouverture, effacement. |

Les requêtes de l'espace admin sont authentifiées par l'en-tête
`X-Admin-Password` (mot de passe saisi à la connexion admin).

---

## 2. Mise en place du projet Firebase

1. Créez un projet sur <https://console.firebase.google.com> (région
   **europe-west1** recommandée pour des données de santé).
2. **Authentication** → Sign-in method → activez **Email/Mot de passe**.
3. **Firestore Database** → créez la base (mode production).
   - Si vous la créez dans une localisation régionale (recommandé :
     `europe-west1` pour des données de santé), elle **n'est pas** la base
     `(default)` : indiquez alors sur le serveur
     `FIREBASE_DATABASE_ID="projects/VOTRE-PROJET/databases/europe-west1"`.
   - Si vous la créez en localisation par défaut, cette variable est inutile.
4. **Paramètres du projet** → **Vos applications** → *Web* (`</>`) →
   enregistrez une application et copiez le bloc `firebaseConfig`.
5. Renseignez ces valeurs dans **`src/environments/environment.prod.ts`**
   (et dans `src/environments/environment.ts` pour le développement) :

   ```ts
   export const environment = {
     production: true,
     apiBaseUrl: 'https://api.emiliepommier.fr',
     firebase: {
       apiKey: 'AIza...',
       authDomain: 'emilie-therapie.firebaseapp.com',
       projectId: 'emilie-therapie',
       storageBucket: 'emilie-therapie.appspot.com',
       messagingSenderId: '000000000000',
       appId: '1:000000000000:web:xxxxxxxxxxxx',
     },
   };
   ```

6. Déployez les règles Firestore (elles interdisent tout accès client) :

   ```bash
   npm install -g firebase-tools
   firebase login
   firebase use <votre-projet>
   firebase deploy --only firestore:rules
   ```

---

## 3. Configuration du serveur

Le proxy (`server/unified_proxy.py`) accède à Firestore et à Firebase Auth
avec le **SDK Admin** : il lui faut un **compte de service**.

1. Console Firebase → **Paramètres du projet** → **Comptes de service** →
   *Générer une nouvelle clé JSON*.
2. Dans Cloud Run, déclarez le secret :

   ```bash
   gcloud run deploy emilieproxy \
     --image gcr.io/PROJET/emilieproxy \
     --region europe-west1 \
     --set-env-vars "GOOGLE_ACCOUNT=$(cat google_account.json)" \
     --set-env-vars "SITE_URL=https://emiliepommier.fr" \
     --set-env-vars "ADMIN_PASSWORD=<mot-de-passe-admin-fort>" \
     --set-secrets "FIREBASE_SERVICE_ACCOUNT=projects/PROJET/secrets/firebase-service-account:latest" \
     --allow-unauthenticated
   ```

   | Variable | Rôle |
   |---|---|
   | `FIREBASE_SERVICE_ACCOUNT` | JSON du compte de service (secret). **Requis.** |
   | `FIREBASE_DATABASE_ID` | Si la base Firestore est régionale : `projects/PROJET/databases/europe-west1`. |
   | `GOOGLE_APPLICATION_CREDENTIALS` | Alternative : chemin du fichier JSON (ADC). |
   | `SITE_URL` | URL publique du site, utilisée dans les liens des emails. |
   | `ADMIN_PASSWORD` | Mot de passe de l'API d'administration (`/api/admin/*`). |
   | `SMTP_USER` / `SMTP_PASSWORD` | Envoi des emails d'accès et d'annulation (déjà configurés). |
   | `DEEPSEEK_API_KEY` | Clé API DeepSeek pour le chat IA de l'espace patient. |

   Le compte de service doit avoir le rôle **Firebase Authentication Admin**
   et **Cloud Datastore User** (ou **Firebase Admin**).

---

## 4. Importer les rendez-vous déjà pris

Les rendez-vous antérieurs à la mise en place de l'espace patient
n'existent pas dans Firestore. Le script d'import les récupère depuis Google
Calendar :

```bash
cd server
export FIREBASE_SERVICE_ACCOUNT="$(cat firebase-service-account.json)"
export google_account="$(cat google_account.json)"   # identifiants Calendar
python3 backfill_firestore.py --months 36 --dry-run  # prévisualisation
python3 backfill_firestore.py --months 36            # import réel
```

Options : `--months N` (profondeur d'historique), `--dry-run`,
`--include-future`.

Après l'import, les patients apparaissent dans l'espace admin : il ne reste
qu'à cliquer sur **Envoyer les accès** pour leur communiquer leur email et
leur mot de passe.

---

## 5. Sécurité & confidentialité

- **Aucun accès direct à Firestore depuis le navigateur** : les règles
  `firestore.rules` interdisent tout accès client (`allow read, write: if
  false;`). Tout passe par le proxy, qui vérifie le jeton Firebase ID.
- **Cloisonnement** : `/api/patient/me` ne renvoie que les données du patient
  authentifié ; l'email de la demande de rendez-vous sert de clé de
  rattachement.
- **Mots de passe** : gérés par Firebase Authentication (hash, jamais stocké
  en clair). Le serveur ne les conserve pas : ils sont envoyés une seule fois
  par email, et peuvent être réinitialisés depuis l'espace admin.
- **Jetons** : le client utilise `Authorization: Bearer <idToken>`.
- **API admin** : protégée par l'en-tête `X-Admin-Password`. ⚠️ Cette
  authentification est celle historique du site (mot de passe en clair côté
  client) : c'est un point faible connu, à remplacer par une vraie
  authentification (Firebase Auth + custom claim `admin`, ou MCP token).
- **RGPD / données de santé** : ces données sont des données sensibles.
  Points à traiter :
  - hébergement dans l'UE (`europe-west1`) ;
  - politique de conservation à définir (purge des patients inactifs) ;
  - information des patients dans la politique de confidentialité ;
  - ne jamais activer la journalisation des corps de requêtes patient.

---

## 6. Points d'API

### Patient (jeton Firebase ID requis)

| Méthode | Route | Description |
|---|---|---|
| GET | `/api/patient/health` | État de la configuration Firebase |
| POST | `/api/patient/claim` | Rattache la fiche patient au compte connecté |
| GET | `/api/patient/me` | Profil + rendez-vous + recommandations |
| POST | `/api/patient/appointments/{id}/cancel` | Demande d'annulation |
| GET | `/api/patient/chat/history` | Historique de la conversation IA + état |
| POST | `/api/patient/chat` | Message à l'assistant (DeepSeek) |

### Admin (en-tête `X-Admin-Password` requis)

| Méthode | Route | Description |
|---|---|---|
| POST | `/api/patient/access` | Envoie/réinitialise les identifiants |
| GET | `/api/admin/patients` | Liste des patients |
| GET | `/api/admin/patients/{id}` | Fiche complète (RDV, notes, recommandations, prompts) |
| POST | `/api/admin/patients/{id}/notes` | Créer une note |
| DELETE | `/api/admin/patients/{id}/notes/{note_id}` | Supprimer une note |
| POST | `/api/admin/patients/{id}/recommendations` | Ajouter une recommandation de lecture |
| DELETE | `/api/admin/patients/{id}/recommendations/{id}` | Supprimer une recommandation |
| POST | `/api/admin/patients/{id}/prompts` | Ajouter un prompt |
| DELETE | `/api/admin/patients/{id}/prompts/{id}` | Supprimer un prompt |
| POST | `/api/admin/patients/{id}/message` | Envoyer un email au patient |
| POST | `/api/admin/patients/{id}/appointments/{id}/cancel` | Annuler un rendez-vous |
| GET | `/api/admin/patients/{id}/chat` | Conversation IA + métriques |
| POST | `/api/admin/patients/{id}/chat/settings` | Durée max de conversation / fermeture |
| DELETE | `/api/admin/patients/{id}/chat` | Effacer la conversation IA |

Les endpoints `/api/patient/*` (hors `access`) exigent l'en-tête
`Authorization: Bearer <idToken>`.

---

## 7. Environnement de test

Une instance de recette est prévue sur `test.emiliepommier.fr` : build
dédié (`npm run build:test`), projet Cloudflare Pages `emilietherapie-test`,
API `emilieproxy-test`, et — recommandé — un projet Firebase et un agenda
Google séparés pour ne pas polluer les données de production.

Voir **[DEPLOY_TEST.md](DEPLOY_TEST.md)**.

## 8. Diagnostic et déploiement

### Diagnostic

```bash
cd server
export FIREBASE_SERVICE_ACCOUNT="$(cat ~/firebase-service-account.json)"
python3 firebase_doctor.py
```

Le script vérifie en un coup d'œil : variables d'environnement (compte de
service, clé DeepSeek, SMTP, mot de passe admin), initialisation du SDK
Admin, **écriture/lecture Firestore**, **gestion des comptes Firebase Auth**,
localisation de la base, configuration côté client (`apiKey` / `appId`
renseignés ?) et présence des règles Firestore.

> État vérifié du projet `emilietherapie-46a79` (13/12/2025) : base Firestore
> `(default)` en localisation **eur3** (Belgique, UE) — il n'est donc pas
> nécessaire de définir `FIREBASE_DATABASE_ID` — et méthode de connexion
> **Email/Mot de passe active**.

### Déploiement du proxy

```bash
cd server
./deploy.sh <gcp-project-id> [region]     # défaut : europe-west1
```

Le script lance le diagnostic, construit l'image et déploie sur Cloud Run avec
les secrets (`FIREBASE_SERVICE_ACCOUNT`, `DEEPSEEK_API_KEY`) et les variables
(`GOOGLE_ACCOUNT`, `SITE_URL`, `ADMIN_PASSWORD`).

Point de santé après déploiement :

```bash
curl https://api.emiliepommier.fr/api/patient/health
# {"status":"ok","firebase":true,"ai":true,"aiModel":"deepseek-chat",...}
```

## 9. Tests

```bash
cd server
python3 test_firebase_store.py   # logique de stockage (Firestore simulé)
python3 test_patient_api.py      # contrat HTTP de l'API patient
```

Les deux scripts sont autonomes (aucun projet Firebase requis) et suivent la
convention `test_*.py` déjà utilisée par le dépôt.
