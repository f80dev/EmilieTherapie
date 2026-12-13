import { Injectable, computed, signal } from '@angular/core';
import {
  Auth,
  User,
  getAuth,
  getIdToken,
  onAuthStateChanged,
  reload,
  sendPasswordResetEmail,
  signInWithEmailAndPassword,
  signOut,
} from 'firebase/auth';
import { FirebaseApp, getApp, getApps, initializeApp } from 'firebase/app';
import { environment } from '../../environments/environment';

/**
 * Service d'authentification Firebase (email / mot de passe) pour l'espace
 * patient.
 *
 * Firestore n'est **pas** accessible depuis le navigateur : toutes les
 * lectures/écritures passent par le proxy FastAPI (`/api/patient/*`), qui
 * vérifie le jeton renvoyé ici. Les règles Firestore livrées dans
 * `firestore.rules` interdisent d'ailleurs tout accès client.
 */
@Injectable({ providedIn: 'root' })
export class FirebaseService {
  private readonly auth: Auth | null = null;
  private readonly app: FirebaseApp | null = null;

  /** Utilisateur Firebase connecté (null si non connecté). */
  readonly user = signal<User | null>(null);
  /** L'authentification est-elle prête (état Firebase connu) ? */
  readonly ready = signal(false);
  /** Erreur d'initialisation Firebase (configuration absente, etc.). */
  readonly initError = signal<string | null>(null);

  /** Firebase est-il configuré (clé API renseignée) ? */
  readonly configured = computed(() => {
    const apiKey = environment.firebase?.apiKey ?? '';
    return apiKey.length > 0 && !apiKey.startsWith('VOTRE_');
  });

  readonly emailVerified = computed(() => this.user()?.emailVerified ?? false);

  constructor() {
    if (!this.configured()) {
      this.initError.set(
        "Firebase n'est pas configuré : renseignez vos clés dans src/environments/environment.prod.ts (voir FIREBASE_SETUP.md).",
      );
      this.ready.set(true);
      return;
    }

    try {
      this.app = getApps().length ? getApp() : initializeApp(environment.firebase);
      this.auth = getAuth(this.app);
      onAuthStateChanged(this.auth, (user) => {
        this.user.set(user);
        this.ready.set(true);
      });
    } catch (error) {
      console.error('Initialisation Firebase impossible', error);
      this.initError.set(
        "Firebase n'a pas pu être initialisé. Vérifiez la configuration dans src/environments/.",
      );
      this.ready.set(true);
    }
  }

  /**
   * Le patient ne crée pas son compte : ses identifiants (email + mot de
   * passe) lui sont envoyés par email à l'occasion de son premier
   * rendez-vous. Le compte est créé côté serveur (SDK Admin Firebase).
   */
  async signIn(email: string, password: string): Promise<User> {
    const auth = this.requireAuth();
    const credential = await signInWithEmailAndPassword(auth, email, password);
    return credential.user;
  }

  /** Déconnexion. */
  async signOut(): Promise<void> {
    const auth = this.requireAuth();
    await signOut(auth);
  }

  /** Envoi d'un email de réinitialisation de mot de passe. */
  async resetPassword(email: string): Promise<void> {
    const auth = this.requireAuth();
    await sendPasswordResetEmail(auth, email);
  }

  /** Jeton Firebase ID courant (à envoyer au proxy dans l'en-tête Bearer). */
  async getIdToken(forceRefresh = false): Promise<string> {
    const user = this.user();
    if (!user) {
      throw new Error('Utilisateur non connecté');
    }
    return getIdToken(user, forceRefresh);
  }

  /**
   * Recharge l'utilisateur (utile après avoir cliqué sur le lien de
   * réinitialisation de mot de passe) et rafraîchit le jeton.
   */
  async refreshUser(): Promise<User | null> {
    const user = this.user();
    if (!user) return null;
    await reload(user);
    this.user.set(user);
    await getIdToken(user, true);
    return user;
  }

  private requireAuth(): Auth {
    if (!this.auth) {
      throw new Error(this.initError() ?? "Firebase n'est pas disponible sur cette instance.");
    }
    return this.auth;
  }
}
