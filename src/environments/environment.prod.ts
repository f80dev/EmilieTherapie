/**
 * Configuration de production.
 *
 * ⚠️ Il ne reste qu'à coller la configuration de l'app Web Firebase.
 *
 * Console Firebase → Paramètres du projet → Vos applications → Web (`</>`)
 * → « Configuration SDK et interface de ligne de commande » → copier le bloc
 * `firebaseConfig` ci-dessous.
 *
 * (Le projet `emilietherapie-46a79` est déjà configuré côté serveur :
 *  base Firestore `(default)` en eur3, Email/Mot de passe activé.)
 */
export const environment = {
  production: true,
  /** Affiche le bandeau « environnement de test » sur le site. */
  isTestEnvironment: false,
  /** URL du proxy FastAPI déployé sur Cloud Run */
  apiBaseUrl: 'https://api.emiliepommier.fr',
  /** URL publique du site (SEO, emails) */
  siteUrl: 'https://emiliepommier.fr',
  firebase: {
    apiKey: 'VOTRE_API_KEY',
    authDomain: 'emilietherapie-46a79.firebaseapp.com',
    projectId: 'emilietherapie-46a79',
    storageBucket: 'emilietherapie-46a79.firebasestorage.app',
    messagingSenderId: '764328900395',
    appId: '1:764328900395:web:VOTRE_APP_ID',
  },
};
