/**
 * Configuration de production.
 *
 * ⚠️ Remplacez les valeurs `firebase` par celles de votre projet Firebase
 *    (Console Firebase > Paramètres du projet > Vos applications > Web).
 *    Voir FIREBASE_SETUP.md à la racine du dépôt.
 */
export const environment = {
  production: true,
  /** URL du proxy FastAPI déployé sur Cloud Run */
  apiBaseUrl: 'https://api.emiliepommier.fr',
  firebase: {
    apiKey: 'VOTRE_API_KEY',
    authDomain: 'VOTRE-PROJET.firebaseapp.com',
    projectId: 'VOTRE-PROJET',
    storageBucket: 'VOTRE-PROJET.appspot.com',
    messagingSenderId: '000000000000',
    appId: '1:000000000000:web:0000000000000000',
  },
};
