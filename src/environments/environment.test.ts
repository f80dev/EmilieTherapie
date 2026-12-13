/**
 * Configuration de l'environnement de TEST (test.emiliepommier.fr).
 *
 * ⚠️ Cet environnement est destiné aux recette / tests : il ne doit jamais
 *    être indexé par les moteurs de recherche (voir `src/index.test.html`).
 *
 * Pour une isolation complète des données, il faut un **projet Firebase
 * distinct** (`emilietherapie-test`) et une **instance Cloud Run distincte**
 * (`emilieproxy-test`) : voir DEPLOY_TEST.md.
 *
 * Si vous préférez réutiliser l'API de production (tests d'interface only),
 * remplacez `apiBaseUrl` par `https://api.emiliepommier.fr` — en sachant
 * que les données de test iront alors dans la base de production.
 */
export const environment = {
  production: false,
  /** Affiche le bandeau « environnement de test » sur le site. */
  isTestEnvironment: true,
  /** URL du proxy FastAPI de test. */
  apiBaseUrl: 'https://api-test.emiliepommier.fr',
  /** URL publique du site de test (utilisée par le SEO et les emails). */
  siteUrl: 'https://test.emiliepommier.fr',
  firebase: {
    apiKey: 'VOTRE_API_KEY_TEST',
    authDomain: 'emilietherapie-test.firebaseapp.com',
    projectId: 'emilietherapie-test',
    storageBucket: 'emilietherapie-test.firebasestorage.app',
    messagingSenderId: '000000000000',
    appId: '1:000000000000:web:VOTRE_APP_ID_TEST',
  },
};
