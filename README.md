# PsySite

This project was generated using [Angular CLI](https://github.com/angular/angular-cli) version 21.2.10.

La consultation de l'agenda et les création de tache se fait par le projet 
à l'url : https://apitherapie.af10.fr"

## Espace patient (Firebase)

Le site dispose d'un **espace patient** (`/espace-patient`) où chaque patient
retrouve l'historique de ses rendez-vous.

- **Firebase Authentication** (email + mot de passe) : les identifiants du
  patient sont **générés par le serveur et envoyés par email** à l'occasion
  de son premier rendez-vous (pas d'inscription en ligne).
- **Firestore** : stockage des patients et de leurs rendez-vous. Le navigateur
  n'accède jamais directement à Firestore : tout passe par le proxy
  (`/api/patient/*`), qui vérifie le jeton Firebase du patient.
- Espace **admin** (`/admin` → onglet *Patients*) : liste des patients,
  fiche détaillée (rendez-vous, notes internes, recommandations de lecture,
  prompts, suivi du chat IA), annulation d'un rendez-vous, envoi de messages,
  envoi / réinitialisation des identifiants.

### Chat IA (DeepSeek)

Dans l'espace patient, une section **« Parler avec l'assistant »** permet
d'échanger avec une IA **DeepSeek** :

- le **prompt du thérapeute** attaché au patient est injecté au début de la
  conversation ;
- la conversation est **enregistrée dans Firestore** ;
- la durée et la quantité d'échange sont **suivies et visibles dans l'espace
  admin** ;
- la thérapeute peut **fixer une durée maximale de conversation** : au-delà,
  le patient est invité à prendre rendez-vous en présentiel.

Activation : `DEEPSEEK_API_KEY` côté serveur (voir `FIREBASE_SETUP.md`).

Installation et configuration : **[FIREBASE_SETUP.md](FIREBASE_SETUP.md)**.

### Environnement de test

Une instance de recette est prévue sur **test.emiliepommier.fr** (API
`api-test.emiliepommier.fr`), avec ses propres données (Firebase et agenda
Google), un bandeau « ENVIRONNEMENT DE TEST », aucune indexation et aucun
envoi de statistiques Google Analytics.

```bash
npm run build:test      # build de test
npm run deploy:test     # déploiement Cloudflare Pages (projet emilietherapie-test)
npm run serve:test      # aperçu local avec la configuration de test
```

Guide complet : **[DEPLOY_TEST.md](DEPLOY_TEST.md)**.

## Development server

### Prérequis

- **Node.js >= 20.19** (22 LTS recommandé) — requis par Angular 21 et Firebase 12
- npm 10+

### Installation

```bash
npm ci          # ou : npm install
```

> Si le build échoue avec `[ERROR] Could not resolve "firebase/app"` (ou un
> autre module), c'est que `node_modules` est absent ou obsolète :
> `rm -rf node_modules && npm ci`, ou `./clean-install.sh` qui purge aussi les
> caches Angular.
> Le script `scripts/check-deps.js` (lancé automatiquement avant chaque
> build/serve) vous le dira explicitement.

### Lancer le site

```bash
npm start          # ou : npx ng serve
```

Once the server is running, open your browser and navigate to `http://localhost:4200/`. The application will automatically reload whenever you modify any of the source files.

## Code scaffolding

Angular CLI includes powerful code scaffolding tools. To generate a new component, run:

```bash
ng generate component component-name
```

For a complete list of available schematics (such as `components`, `directives`, or `pipes`), run:

```bash
ng generate --help
```

## Building

To build the project run:

```bash
ng build
```

This will compile your project and store the build artifacts in the `dist/` directory. By default, the production build optimizes your application for performance and speed.

## Running unit tests

To execute unit tests with the [Vitest](https://vitest.dev/) test runner, use the following command:

```bash
ng test
```

## Running end-to-end tests

For end-to-end (e2e) testing, run:

```bash
ng e2e
```

Angular CLI does not come with an end-to-end testing framework by default. You can choose one that suits your needs.

## Additional Resources

For more information on using the Angular CLI, including detailed command references, visit the [Angular CLI Overview and Command Reference](https://angular.dev/tools/cli) page.
