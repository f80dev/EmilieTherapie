import { Injectable, inject } from '@angular/core';
import { HttpClient, HttpHeaders } from '@angular/common/http';
import { firstValueFrom } from 'rxjs';
import { AuthService } from './auth.service';

/** Résumé d'un patient (liste de l'espace admin). */
export interface PatientSummary {
  id: string;
  email: string;
  firstName: string;
  lastName: string;
  phone: string;
  accessCreatedAt?: string | null;
  accessSentAt?: string | null;
  appointmentCount: number;
  upcomingCount: number;
  notesCount?: number;
  recommendationsCount?: number;
  promptsCount?: number;
  lastAppointment?: { start?: string; end?: string; status?: string } | null;
}

/** Note interne sur le patient (invisible du patient). */
export interface AdminNote {
  id: string;
  content: string;
  createdAt?: string;
}

/** Recommandation de lecture (visible dans l'espace patient). */
export interface AdminRecommendation {
  id: string;
  title: string;
  url: string;
  description?: string;
  createdAt?: string;
}

/** Prompt attaché au patient (usage interne). */
export interface AdminPrompt {
  id: string;
  title: string;
  content: string;
  createdAt?: string;
}

/** Fiche complète d'un patient. */
export interface AdminPatientDetail {
  patient: {
    id: string;
    email: string;
    firstName: string;
    lastName: string;
    phone: string;
    createdAt?: string;
    accessCreatedAt?: string | null;
    accessSentAt?: string | null;
    firebaseUid?: string | null;
  };
  appointments: {
    id: string;
    calendarEventId?: string | null;
    title: string;
    start: string;
    end: string;
    type: string;
    medium: string;
    lieu: string;
    duration: number | string;
    status: string;
  }[];
  notes: AdminNote[];
  recommendations: AdminRecommendation[];
  prompts: AdminPrompt[];
}

/**
 * Accès à l'API d'administration des patients (Firestore, via le proxy).
 *
 * Toutes les requêtes portent l'en-tête `X-Admin-Password` (mot de passe
 * saisi à la connexion admin, conservé en mémoire).
 */
@Injectable({ providedIn: 'root' })
export class PatientAdminService {
  private readonly http = inject(HttpClient);
  private readonly auth = inject(AuthService);

  private headers(): HttpHeaders {
    return new HttpHeaders({ 'X-Admin-Password': this.auth.password() });
  }

  listPatients(): Promise<{ patients: PatientSummary[] }> {
    return firstValueFrom(
      this.http.get<{ patients: PatientSummary[] }>('/api/admin/patients', {
        headers: this.headers(),
      }),
    );
  }

  getPatient(patientId: string): Promise<AdminPatientDetail> {
    return firstValueFrom(
      this.http.get<AdminPatientDetail>(`/api/admin/patients/${encodeURIComponent(patientId)}`, {
        headers: this.headers(),
      }),
    );
  }

  async addNote(patientId: string, content: string): Promise<void> {
    await firstValueFrom(
      this.http.post(
        `/api/admin/patients/${encodeURIComponent(patientId)}/notes`,
        { content },
        { headers: this.headers() },
      ),
    );
  }

  async deleteNote(patientId: string, noteId: string): Promise<void> {
    await firstValueFrom(
      this.http.delete(
        `/api/admin/patients/${encodeURIComponent(patientId)}/notes/${encodeURIComponent(noteId)}`,
        { headers: this.headers() },
      ),
    );
  }

  async addRecommendation(
    patientId: string,
    recommendation: { title: string; url: string; description?: string },
  ): Promise<void> {
    await firstValueFrom(
      this.http.post(
        `/api/admin/patients/${encodeURIComponent(patientId)}/recommendations`,
        recommendation,
        { headers: this.headers() },
      ),
    );
  }

  async deleteRecommendation(patientId: string, itemId: string): Promise<void> {
    await firstValueFrom(
      this.http.delete(
        `/api/admin/patients/${encodeURIComponent(patientId)}/recommendations/${encodeURIComponent(itemId)}`,
        { headers: this.headers() },
      ),
    );
  }

  async addPrompt(patientId: string, prompt: { title: string; content: string }): Promise<void> {
    await firstValueFrom(
      this.http.post(`/api/admin/patients/${encodeURIComponent(patientId)}/prompts`, prompt, {
        headers: this.headers(),
      }),
    );
  }

  async deletePrompt(patientId: string, promptId: string): Promise<void> {
    await firstValueFrom(
      this.http.delete(
        `/api/admin/patients/${encodeURIComponent(patientId)}/prompts/${encodeURIComponent(promptId)}`,
        { headers: this.headers() },
      ),
    );
  }

  async sendMessage(
    patientId: string,
    message: { subject: string; body: string; html?: boolean },
  ): Promise<void> {
    await firstValueFrom(
      this.http.post(`/api/admin/patients/${encodeURIComponent(patientId)}/message`, message, {
        headers: this.headers(),
      }),
    );
  }

  async cancelAppointment(
    patientId: string,
    appointmentId: string,
    reason: string,
    sendEmail = true,
  ): Promise<void> {
    await firstValueFrom(
      this.http.post(
        `/api/admin/patients/${encodeURIComponent(patientId)}/appointments/${encodeURIComponent(appointmentId)}/cancel`,
        { reason, send_email: sendEmail },
        { headers: this.headers() },
      ),
    );
  }

  /** Envoie (ou réinitialise) les identifiants de l'espace patient. */
  sendAccess(
    email: string,
    firstName: string,
    reset = false,
  ): Promise<{ status: string; email: string; password?: string }> {
    return firstValueFrom(
      this.http.post<{ status: string; email: string; password?: string }>(
        '/api/patient/access',
        { email, first_name: firstName, reset },
        { headers: this.headers() },
      ),
    );
  }
}
