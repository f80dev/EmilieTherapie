import { Component, computed, effect, inject, input, output, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import { MatCardModule } from '@angular/material/card';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatTabsModule } from '@angular/material/tabs';
import { MatChipsModule } from '@angular/material/chips';
import { MatDividerModule } from '@angular/material/divider';
import { MatProgressSpinnerModule } from '@angular/material/progress-spinner';
import { MatDialog, MatDialogModule } from '@angular/material/dialog';
import { MatSnackBar, MatSnackBarModule } from '@angular/material/snack-bar';
import { AdminPatientDetail, PatientAdminService } from '../patient-admin.service';
import { ChatMessage, ChatStats } from '../../core/patient.service';
import { PatientMessageDialog } from '../patient-message-dialog/patient-message-dialog';

/**
 * Fiche détaillée d'un patient (espace admin) : rendez-vous, notes,
 * recommandations de lecture et prompts attachés.
 */
@Component({
  selector: 'app-patient-detail',
  standalone: true,
  imports: [
    CommonModule,
    FormsModule,
    MatButtonModule,
    MatIconModule,
    MatCardModule,
    MatFormFieldModule,
    MatInputModule,
    MatTabsModule,
    MatChipsModule,
    MatDividerModule,
    MatProgressSpinnerModule,
    MatSnackBarModule,
    MatDialogModule,
  ],
  templateUrl: './patient-detail.html',
  styleUrl: './patient-detail.scss',
})
export class PatientDetail {
  /** Identifiant du patient affiché (doc Firestore). */
  readonly patientId = input.required<string>();
  /** Émis lorsque l'utilisateur demande le retour à la liste. */
  readonly closed = output<void>();

  private readonly api = inject(PatientAdminService);
  private readonly snackBar = inject(MatSnackBar);
  private readonly dialog = inject(MatDialog);

  readonly detail = signal<AdminPatientDetail | null>(null);
  readonly loading = signal(false);
  readonly saving = signal(false);

  /* formulaires */
  readonly noteContent = signal('');
  readonly recoTitle = signal('');
  readonly recoUrl = signal('');
  readonly recoDescription = signal('');
  readonly promptTitle = signal('');
  readonly promptContent = signal('');
  /** Durée maximale de conversation IA (en jours, 0 = illimité). */
  readonly maxDurationDays = signal<number | null>(null);
  readonly chatSettingsLoaded = signal(false);

  readonly patientName = computed(() => {
    const patient = this.detail()?.patient;
    if (!patient) return '';
    const full = `${patient.firstName ?? ''} ${patient.lastName ?? ''}`.trim();
    return full || patient.email;
  });

  readonly appointments = computed(() => this.detail()?.appointments ?? []);
  readonly upcoming = computed(() =>
    this.appointments()
      .filter(
        (appointment) =>
          appointment.status !== 'cancelled' && new Date(appointment.start).getTime() >= Date.now(),
      )
      .sort((a, b) => a.start.localeCompare(b.start)),
  );
  readonly past = computed(() =>
    this.appointments()
      .filter(
        (appointment) =>
          appointment.status !== 'cancelled' && new Date(appointment.start).getTime() < Date.now(),
      )
      .sort((a, b) => b.start.localeCompare(a.start)),
  );
  readonly cancelled = computed(() =>
    this.appointments()
      .filter((appointment) => appointment.status === 'cancelled')
      .sort((a, b) => b.start.localeCompare(a.start)),
  );

  /* ------------------------------------------------- conversation IA */
  readonly chatMessages = computed<ChatMessage[]>(() => this.detail()?.chat?.messages ?? []);
  readonly chatStats = computed<ChatStats | null>(() => this.detail()?.chat?.stats ?? null);
  readonly chatOpen = computed(() => !this.chatStats()?.settings?.closed);

  constructor() {
    effect(() => {
      const id = this.patientId();
      if (id) {
        this.load();
      }
    });
  }

  async load(): Promise<void> {
    this.loading.set(true);
    try {
      const detail = await this.api.getPatient(this.patientId());
      this.detail.set(detail);
      if (!this.chatSettingsLoaded()) {
        this.maxDurationDays.set(detail.chat?.stats?.settings?.maxDurationDays ?? null);
        this.chatSettingsLoaded.set(true);
      }
    } catch (error) {
      console.error('Chargement de la fiche patient impossible', error);
      this.snackBar.open('Erreur lors du chargement de la fiche patient', 'Fermer', {
        duration: 4000,
      });
    } finally {
      this.loading.set(false);
    }
  }

  // ------------------------------------------------------------------ notes
  async addNote(): Promise<void> {
    const content = this.noteContent().trim();
    if (!content) return;
    this.saving.set(true);
    try {
      await this.api.addNote(this.patientId(), content);
      this.noteContent.set('');
      await this.load();
      this.snackBar.open('Note enregistrée', 'Fermer', { duration: 2000 });
    } catch (error) {
      this.snackBar.open("Erreur lors de l'enregistrement de la note", 'Fermer', {
        duration: 4000,
      });
    } finally {
      this.saving.set(false);
    }
  }

  async deleteNote(noteId: string): Promise<void> {
    if (!window.confirm('Supprimer cette note ?')) return;
    try {
      await this.api.deleteNote(this.patientId(), noteId);
      await this.load();
    } catch (error) {
      this.snackBar.open('Erreur lors de la suppression', 'Fermer', { duration: 4000 });
    }
  }

  // -------------------------------------------------------- recommandations
  async addRecommendation(): Promise<void> {
    const title = this.recoTitle().trim();
    const url = this.recoUrl().trim();
    if (!title || !url) {
      this.snackBar.open('Le titre et le lien sont obligatoires', 'Fermer', {
        duration: 3000,
      });
      return;
    }
    this.saving.set(true);
    try {
      await this.api.addRecommendation(this.patientId(), {
        title,
        url,
        description: this.recoDescription().trim(),
      });
      this.recoTitle.set('');
      this.recoUrl.set('');
      this.recoDescription.set('');
      await this.load();
      this.snackBar.open('Recommandation ajoutée (visible par le patient)', 'Fermer', {
        duration: 3000,
      });
    } catch (error) {
      this.snackBar.open("Erreur lors de l'ajout de la recommandation", 'Fermer', {
        duration: 4000,
      });
    } finally {
      this.saving.set(false);
    }
  }

  async deleteRecommendation(itemId: string): Promise<void> {
    if (!window.confirm('Supprimer cette recommandation ?')) return;
    try {
      await this.api.deleteRecommendation(this.patientId(), itemId);
      await this.load();
    } catch (error) {
      this.snackBar.open('Erreur lors de la suppression', 'Fermer', { duration: 4000 });
    }
  }

  // ---------------------------------------------------------------- prompts
  async addPrompt(): Promise<void> {
    const title = this.promptTitle().trim();
    const content = this.promptContent().trim();
    if (!title || !content) {
      this.snackBar.open('Le titre et le contenu du prompt sont obligatoires', 'Fermer', {
        duration: 3000,
      });
      return;
    }
    this.saving.set(true);
    try {
      await this.api.addPrompt(this.patientId(), { title, content });
      this.promptTitle.set('');
      this.promptContent.set('');
      await this.load();
      this.snackBar.open('Prompt enregistré', 'Fermer', { duration: 2000 });
    } catch (error) {
      this.snackBar.open("Erreur lors de l'enregistrement du prompt", 'Fermer', {
        duration: 4000,
      });
    } finally {
      this.saving.set(false);
    }
  }

  async deletePrompt(promptId: string): Promise<void> {
    if (!window.confirm('Supprimer ce prompt ?')) return;
    try {
      await this.api.deletePrompt(this.patientId(), promptId);
      await this.load();
    } catch (error) {
      this.snackBar.open('Erreur lors de la suppression', 'Fermer', { duration: 4000 });
    }
  }

  // -------------------------------------------------------------- rendez-vous
  async cancelAppointment(appointmentId: string, start: string): Promise<void> {
    const reason = window.prompt(
      `Annuler le rendez-vous du ${this.formatDate(start)} ?\nMotif (facultatif) :`,
      '',
    );
    if (reason === null) return;

    try {
      await this.api.cancelAppointment(this.patientId(), appointmentId, reason);
      await this.load();
      this.snackBar.open('Rendez-vous annulé (le patient a été prévenu par email)', 'Fermer', {
        duration: 4000,
      });
    } catch (error) {
      this.snackBar.open("Erreur lors de l'annulation", 'Fermer', { duration: 4000 });
    }
  }

  // -------------------------------------------------------------- chat IA
  /** Fixe la durée maximale de conversation IA (en jours, 0 = illimité). */
  async saveChatSettings(): Promise<void> {
    this.saving.set(true);
    try {
      const days = this.maxDurationDays();
      await this.api.setChatSettings(this.patientId(), {
        max_duration_days: days === null || days < 0 ? 0 : days,
      });
      await this.load();
      this.snackBar.open('Durée maximale de conversation mise à jour', 'Fermer', {
        duration: 3000,
      });
    } catch (error) {
      this.snackBar.open('Erreur lors de la mise à jour', 'Fermer', { duration: 4000 });
    } finally {
      this.saving.set(false);
    }
  }

  /** Ouvre ou ferme la conversation IA pour ce patient. */
  async toggleChatClosed(): Promise<void> {
    this.saving.set(true);
    try {
      await this.api.setChatSettings(this.patientId(), {
        closed: this.chatOpen(),
      });
      await this.load();
      this.snackBar.open(
        this.chatOpen() ? 'Conversation ouverte' : 'Conversation fermée',
        'Fermer',
        { duration: 3000 },
      );
    } catch (error) {
      this.snackBar.open('Erreur lors de la mise à jour', 'Fermer', { duration: 4000 });
    } finally {
      this.saving.set(false);
    }
  }

  /** Efface la conversation IA et les métriques. */
  async clearChat(): Promise<void> {
    if (!window.confirm('Effacer toute la conversation IA et ses métriques ?')) return;
    this.saving.set(true);
    try {
      await this.api.clearChat(this.patientId());
      await this.load();
      this.snackBar.open('Conversation effacée', 'Fermer', { duration: 3000 });
    } catch (error) {
      this.snackBar.open('Erreur lors de la suppression', 'Fermer', { duration: 4000 });
    } finally {
      this.saving.set(false);
    }
  }

  // ----------------------------------------------------------------- message
  openMessageDialog(): void {
    const detail = this.detail();
    if (!detail) return;

    const dialogRef = this.dialog.open(PatientMessageDialog, {
      width: '620px',
      maxWidth: '95vw',
      maxHeight: '90vh',
      data: {
        email: detail.patient.email,
        firstName: detail.patient.firstName,
        prompts: (detail.prompts ?? []).map((prompt) => ({
          id: prompt.id,
          title: prompt.title,
          content: prompt.content,
        })),
      },
    });

    dialogRef.afterClosed().subscribe((result) => {
      if (!result) return;
      this.saving.set(true);
      this.api
        .sendMessage(this.patientId(), {
          subject: result.subject,
          body: result.body,
        })
        .then(() => {
          this.snackBar.open(`Message envoyé à ${detail.patient.email}`, 'Fermer', {
            duration: 4000,
          });
        })
        .catch(() => {
          this.snackBar.open("Erreur lors de l'envoi du message", 'Fermer', {
            duration: 4000,
          });
        })
        .finally(() => this.saving.set(false));
    });
  }

  // ---------------------------------------------------------------- affichage
  formatDate(iso?: string | null): string {
    if (!iso) return '';
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return '';
    return date.toLocaleDateString('fr-FR', {
      weekday: 'short',
      year: 'numeric',
      month: 'short',
      day: 'numeric',
    });
  }

  formatTime(iso?: string | null): string {
    if (!iso) return '';
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return '';
    return date.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' });
  }

  formatDateTime(iso?: string | null): string {
    if (!iso) return '';
    return `${this.formatDate(iso)} à ${this.formatTime(iso)}`;
  }

  statusLabel(status: string): string {
    switch (status) {
      case 'confirmed':
        return 'Confirmé';
      case 'pending':
        return 'À confirmer';
      case 'cancel_requested':
        return 'Annulation demandée';
      case 'cancelled':
        return 'Annulé';
      default:
        return status;
    }
  }

  statusClass(status: string): string {
    switch (status) {
      case 'confirmed':
        return 'status-confirmed';
      case 'pending':
        return 'status-pending';
      case 'cancel_requested':
        return 'status-cancel-requested';
      case 'cancelled':
        return 'status-cancelled';
      default:
        return '';
    }
  }

  mediumLabel(appointment: { medium: string; lieu: string }): string {
    const text = `${appointment.medium ?? ''} ${appointment.lieu ?? ''}`.toLowerCase();
    if (text.includes('visio')) return 'Visioconférence';
    if (text.includes('présentiel')) return 'Présentiel';
    return appointment.medium || appointment.lieu || '';
  }

  /** Durée formatée (ms -> « 12 min »). */
  formatDuration(ms?: number | null): string {
    const total = Math.max(0, Math.round((ms ?? 0) / 1000));
    if (total < 60) return `${total} s`;
    const minutes = Math.floor(total / 60);
    const seconds = total % 60;
    if (minutes < 60) return seconds ? `${minutes} min ${seconds}` : `${minutes} min`;
    const hours = Math.floor(minutes / 60);
    return `${hours} h ${minutes % 60}`;
  }
}
