# Environnement de test — `test.emiliepommier.fr`

Ce document décrit la mise en place d'un **environnement de test** du site,
utilisable pour les recette avant mise en production.

```
PRODUCTION                          TEST
─────────────────────────────────    ─────────────────────────────────────────
site      emiliepommier.fr           site      test.emiliepommier.fr
API       api.emiliepommier.fr       API       api-test.emiliepommier.fr
Cloud Run emilieproxy                Cloud Run emilieproxy-test
Firebase emilietherapie-46a79        Firebase emilietherapie-test (recommandé)
Agenda   pommier.therapeute@…       Agenda   agenda de test (recommandé)
```

> **Pourquoi un environnement séparé ?** L'espace patient écrit dans Firestore
> et réserve dans l'agenda Google. Sans isolation, une.recette enverrait de
> faux patients et de faux rendez-vous **en production**.

---

## 1. Ce qui est déjà en place dans le dépôt

| Élément | Rôle |
|---|---|
| `src/environments/environment.test.ts` | Configuration Angular du test (API de test, Firebase de test, `isTestEnvironment: true`). |
| `src/test-env/index.html` | Page d'accueil du test : `noindex`, titre `[TEST]`, **Google Analytics désactivé**, canonical sur le domaine de test. |
| `src/test-env/robots.txt` | `Disallow: /` pour les robots. |
| `angular.json` → configuration `test` | Build dédié (`npm run build:test`). |
| `src/app/test-banner/test-banner.ts` | Bandeau orange « ENVIRONNEMENT DE TEST » affiché sur toutes les pages. |
| `server/deploy.sh … --test` | Déploiement de l'API de test (`emilieproxy-test`). |
| `public/_redirects` | Fallback SPA (`/* → /index.html`) pour Cloudflare Pages. |
| `.github/workflows/deploy-test.yml` | Déploiement automatique du site de test à chaque push sur la branche `test`. |

Le build de test se reconnaît à trois signes : le bandeau orange, le préfixe
`[TEST]` dans le titre, et l'absence de statistiques Google Analytics.

---

## 2. Créer l'application Web Firebase de test

1. Console Firebase → projet **`emilietherapie-test`** (à créer, cf. §4) →
   **Paramètres du projet → Vos applications → Web** → `emilietherapie-web-test`.
2. Copier le bloc `firebaseConfig` dans **`src/environments/environment.test.ts`**
   (`apiKey`, `authDomain`, `projectId`, `appId`).
3. Dans ce projet de test : **Authentication → Email/Mot de passe** (activer) et
   **Firestore Database** (créer la base, localisation `europe-west1`).

> Si la base Firestore de test est **régionale**, sur le serveur il faut
> `FIREBASE_DATABASE_ID="projects/emilietherapie-test/databases/europe-west1"`.

---

## 3. Déployer le site de test (Cloudflare Pages)

```bash
cd <dépôt>

# build de test (utilise src/environments/environment.test.ts)
npm run build:test

# déploiement sur le projet Cloudflare Pages dédié
npx wrangler pages deploy dist/emilietherapie/browser \
  --project-name=emilietherapie-test
```

Puis, dans le dashboard Cloudflare :

1. **Workers & Pages → `emilietherapie-test` → Custom domains → Add** :
   `test.emiliepommier.fr`.
2. Cloudflare crée automatiquement le DNS si le domaine est dans le même
   compte ; sinon, ajouter un **CNAME** `test` → `emilietherapie-test.pages.dev`.
3. Vérifier que le certificat TLS est actif (Cloudflare le gère
   automatiquement).

Variables d'environnement Cloudflare (à ne pas confondre avec celles
d'Angular) : `NODE_VERSION=22` si le build est fait par Cloudflare.

---

## 4. Isoler les données (recommandé)

### 4.1 Un projet Firebase de test

Créer un projet Firebase **`emilietherapie-test`** :

- Authentication → Email/Mot de passe (activer)
- Firestore Database → créer la base
- Comptes de service → générer une clé JSON → la stocker **hors dépôt** :

  ```bash
  cp firebase-service-account-test.json ~/config/
  chmod 600 ~/config/firebase-service-account-test.json
  ```

- Règles : déployer les mêmes règles que la production

  ```bash
  firebase use emilietherapie-test
  firebase deploy --only firestore:rules
  ```

### 4.2 Un agenda Google de test

Pour que les RDV de recette n'apparaissent pas dans l'agenda de production :

- créer un **second compte Google** (ou un second agenda) dédié au test ;
- générer une clé de compte de service pour l'API Calendar ;
- la déposer dans `server/google_account_test.json` (déjà ignoré par git).

`server/deploy.sh --test` utilise automatiquement `google_account_test.json`
s'il existe, sinon `google_account.json`.

---

## 5. Déployer l'API de test (Cloud Run)

```bash
cd server

# secrets
gcloud secrets create firebase-service-account-test \
  --data-file=~/config/firebase-service-account-test.json
gcloud secrets add-iam-policy-binding firebase-service-account-test \
  --member=serviceAccount:$(gcloud projects describe <gcp-project> --format='value(projectNumber)')@cloudbuild.gserviceaccount.com \
  --role=roles/secretmanager.secretAccessor

# déploiement
ADMIN_PASSWORD='<mot-de-passe-admin-test>' \
  ./deploy.sh <gcp-project> europe-west1 --test
```

Le service déployé est `emilieproxy-test` ; il faut ensuite lui associer le
domaine `api-test.emiliepommier.fr` :

```bash
gcloud run domains map api-test.emiliepommier.fr \
  --project=<gcp-project> --region=europe-west1 --service=emilieproxy-test
```

(le domaine `emiliepommier.fr` doit être hébergé sur Cloud Run / Cloud DNS
pour cette commande ; sinon, passer par un load balancer ou un CNAME vers
`*.run.app`.)

Vérification :

```bash
curl https://api-test.emiliepommier.fr/api/patient/health
# {"status":"ok","firebase":true,"ai":true,"aiModel":"deepseek-chat",...}
```

> ⚠️ L'origine `https://test.emiliepommier.fr` est déjà autorisée dans la
> configuration CORS du proxy (`server/unified_proxy.py`).

---

## 6. Déploiement automatique (optionnel)

`.github/workflows/deploy-test.yml` construit et déploie le site de test à
chaque push sur la branche `test` :

```bash
git checkout -b test
git push origin test
```

Secrets à créer dans le dépôt GitHub
(**Settings → Secrets and variables → Actions**) :

| Secret | Contenu |
|---|---|
| `CLOUDFLARE_API_TOKEN` | Token Cloudflare (Profil → API Tokens → Edit → Cloudflare Pages:Edit) |
| `CLOUDFLARE_ACCOUNT_ID` | ID du compte Cloudflare |

---

## 7. Checklist de recette

- [ ] `test.emiliepommier.fr` affiche le bandeau orange « ENVIRONNEMENT DE TEST »
- [ ] le titre du navigateur commence par `[TEST]`
- [ ] aucun trafic n'est envoyé à Google Analytics
- [ ] `robots.txt` répond `Disallow: /`
- [ ] la page `/espace-patient` fonctionne (login patient)
- [ ] l'espace admin est accessible et la liste des patients est vide au départ
- [ ] un rendez-vous de test apparaît **uniquement** dans l'agenda de test
- [ ] le chat IA répond (si `DEEPSEEK_API_KEY` est défini sur l'API de test)

---

## 8. Repartir en production

Rien n'est mélangé : la production utilise ses propres fichiers
(`environment.prod.ts`, `src/index.html`), son propre projet Cloudflare Pages
(`website`), sa propre API (`emilieproxy`) et son propre projet Firebase.

```bash
npm run build && npm run deploy    # production
npm run build:test && npm run deploy:test   # test
```
