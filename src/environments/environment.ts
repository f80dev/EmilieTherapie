/**
 * Configuration de développement.
 *
 * Même configuration Firebase que la production (projet
 * `emilietherapie-46a79`) : voir FIREBASE_SETUP.md.
 */
export const environment = {
  production: false,
  /** URL du proxy FastAPI (server/unified_proxy.py) en local */
  apiBaseUrl: 'http://localhost:8080',
  firebase: {
    apiKey: 'VOTRE_API_KEY',
    authDomain: 'emilietherapie-46a79.firebaseapp.com',
    projectId: 'emilietherapie-46a79',
    storageBucket: 'emilietherapie-46a79.firebasestorage.app',
    messagingSenderId: '764328900395',
    appId: '1:764328900395:web:VOTRE_APP_ID',
  },
};
