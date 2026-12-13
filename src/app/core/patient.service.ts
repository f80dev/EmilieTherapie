import { Injectable, inject } from '@angular/core';
import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { firstValueFrom } from 'rxjs';
import { FirebaseService } from './firebase.service';

/** Statuts possibles d'un rendez-vous (côté serveur). */
export type AppointmentStatus = 'pending' | 'confirmed' | 'cancelled' | 'cancel_requested';

/** Un rendez-vous tel que renvoyé par l'API patient. */
export interface Appointment {
  id: string;
  calendarEventId?: string | null;
  title: string;
  /** ISO 8601 */
  start: string;
  /** ISO 8601 */
  end: string;
  type: string;
  medium: string;
  lieu: string;
  duration: number | string;
  status: AppointmentStatus;
  createdAt?: string;
  updatedAt?: string;
}

/** Profil patient (jamais de données de tiers). */
export interface Patient {
  id: string;
  email: string;
  firstName: string;
  lastName: string;
  phone: string;
  createdAt?: string;
}

/** Recommandation de lecture envoyée par Emilie (visible par le patient). */
export interface Recommendation {
  id: string;
  title: string;
  url: string;
  description?: string;
  createdAt?: string;
}

/** Charge utile de l'espace patient. */
export interface PatientSpace {
  patient: Patient;
  appointments: Appointment[];
  recommendations: Recommendation[];
}

/** Message de la conversation IA. */
export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  createdAt: string;
  durationMs?: number;
}

/** Réglages de la conversation IA (durée max, fermeture). */
export interface ChatSettings {
  maxDurationDays?: number | null;
  deadlineAt?: string | null;
  closed: boolean;
  startedAt?: string | null;
  closedAt?: string | null;
}

/** Métriques de la conversation (durée + quantité d'échange). */
export interface ChatStats {
  messageCount: number;
  userMessageCount: number;
  assistantMessageCount: number;
  exchangeCount: number;
  firstMessageAt?: string | null;
  lastMessageAt?: string | null;
  spanMs: number;
  activeMs: number;
  averageResponseMs: number;
  settings: ChatSettings;
}

/** Réponse de l'API chat. */
export interface ChatResponse {
  reply: string;
  closed: boolean;
  model?: string;
  durationMs?: number;
  messages: ChatMessage[];
  stats: ChatStats;
}

/** Historique + état de la conversation. */
export interface ChatHistoryResponse {
  messages: ChatMessage[];
  open: boolean;
  reason?: string | null;
  settings: ChatSettings;
  stats: ChatStats;
  aiAvailable: boolean;
}

/**
 * Accès à l'espace patient (API `/api/patient/*`).
 *
 * Chaque appel est authentifié par le jeton Firebase ID de l'utilisateur
 * connecté ; le serveur ne renvoie que ses propres données.
 */
@Injectable({ providedIn: 'root' })
export class PatientService {
  private readonly http = inject(HttpClient);
  private readonly firebase = inject(FirebaseService);

  /** Récupère le profil et les rendez-vous du patient connecté. */
  async getMySpace(): Promise<PatientSpace> {
    const headers = await this.authHeaders();
    return firstValueFrom(this.http.get<PatientSpace>('/api/patient/me', { headers }));
  }

  /**
   * Rattache la fiche patient (repérée par l'email du compte) au compte
   * Firebase : les rendez-vous pris avant la création du compte deviennent
   * visibles.
   */
  async claimSpace(): Promise<PatientSpace> {
    const headers = await this.authHeaders();
    return firstValueFrom(this.http.post<PatientSpace>('/api/patient/claim', {}, { headers }));
  }

  /** Demande l'annulation d'un rendez-vous. */
  async requestCancel(appointmentId: string): Promise<void> {
    const headers = await this.authHeaders();
    await firstValueFrom(
      this.http.post(
        `/api/patient/appointments/${encodeURIComponent(appointmentId)}/cancel`,
        {},
        { headers },
      ),
    );
  }

  // ------------------------------------------------------------------ chat IA
  /** Historique de la conversation IA du patient. */
  async getChatHistory(): Promise<ChatHistoryResponse> {
    const headers = await this.authHeaders();
    return firstValueFrom(
      this.http.get<ChatHistoryResponse>('/api/patient/chat/history', { headers }),
    );
  }

  /** Envoie un message à l'assistant IA. */
  async sendChatMessage(message: string, sessionId?: string): Promise<ChatResponse> {
    const headers = await this.authHeaders();
    return firstValueFrom(
      this.http.post<ChatResponse>(
        '/api/patient/chat',
        { message, session_id: sessionId ?? '' },
        { headers },
      ),
    );
  }

  private async authHeaders(): Promise<{ Authorization: string }> {
    const token = await this.firebase.getIdToken();
    return { Authorization: `Bearer ${token}` };
  }
}

/** Message d'erreur lisible pour l'utilisateur. */
export function humanizeError(error: unknown): string {
  if (error instanceof HttpErrorResponse) {
    const detail = error.error?.detail ?? error.message;
    if (error.status === 0) {
      return 'Le serveur est injoignable. Merci de réessayer plus tard.';
    }
    if (error.status === 401) {
      return 'Session expirée, merci de vous reconnecter.';
    }
    if (error.status === 403) {
      return String(detail);
    }
    if (error.status === 409) {
      return String(detail);
    }
    return String(detail ?? 'Une erreur est survenue.');
  }
  if (error instanceof Error) {
    // Erreurs Firebase (auth/...)
    const message = error.message;
    if (message.includes('auth/invalid-credential') || message.includes('auth/wrong-password')) {
      return 'Email ou mot de passe incorrect.';
    }
    if (message.includes('auth/user-not-found')) {
      return 'Aucun compte ne correspond à cette adresse email. Contactez Emilie pour recevoir vos identifiants.';
    }
    if (message.includes('auth/email-already-in-use')) {
      return 'Un compte existe déjà avec cette adresse email.';
    }
    if (message.includes('auth/weak-password')) {
      return 'Le mot de passe doit contenir au moins 6 caractères.';
    }
    if (message.includes('auth/invalid-email')) {
      return "L'adresse email n'est pas valide.";
    }
    if (message.includes('auth/too-many-requests')) {
      return 'Trop de tentatives, merci de réessayer dans quelques minutes.';
    }
    return message;
  }
  return 'Une erreur est survenue.';
}
