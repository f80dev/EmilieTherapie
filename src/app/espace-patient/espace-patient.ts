import { Component, OnInit, computed, effect, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import { MatCardModule } from '@angular/material/card';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatSnackBar, MatSnackBarModule } from '@angular/material/snack-bar';
import { MatChipsModule } from '@angular/material/chips';
import { MatProgressSpinnerModule } from '@angular/material/progress-spinner';
import { MatDividerModule } from '@angular/material/divider';
import { Router, RouterLink } from '@angular/router';
import { FirebaseService } from '../core/firebase.service';
import { PatientChat } from './patient-chat/patient-chat';
import {
  Appointment,
  AppointmentStatus,
  PatientService,
  PatientSpace,
  Recommendation,
  humanizeError,
} from '../core/patient.service';

/**
 * Espace patient : connexion Firebase, profil et historique des rendez-vous.
 *
 * Les identifiants (email + mot de passe) sont envoyés au patient par email à
 * l'occasion de son premier rendez-vous : il n'y a pas d'inscription en ligne.
 *
 * Les données proviennent de l'API `/api/patient/*` (Firestore côté serveur),
 * jamais directement de Firestore.
 */
@Component({
  selector: 'app-espace-patient',
  standalone: true,
  imports: [
    CommonModule,
    FormsModule,
    MatButtonModule,
    MatIconModule,
    MatCardModule,
    MatFormFieldModule,
    MatInputModule,
    MatSnackBarModule,
    MatChipsModule,
    MatProgressSpinnerModule,
    MatDividerModule,
    RouterLink,
    PatientChat,
  ],
  templateUrl: './espace-patient.html',
  styleUrl: './espace-patient.scss',
})
export class EspacePatient implements OnInit {
  private readonly firebase = inject(FirebaseService);
  private readonly patientService = inject(PatientService);
  private readonly snackBar = inject(MatSnackBar);
  private readonly router = inject(Router);

  readonly user = this.firebase.user;
  readonly ready = this.firebase.ready;
  readonly configured = this.firebase.configured;
  readonly initError = this.firebase.initError;
  readonly emailVerified = computed(() => this.firebase.user()?.emailVerified ?? false);

  readonly email = signal('');
  readonly password = signal('');
  readonly loading = signal(false);
  readonly error = signal<string | null>(null);
  readonly notice = signal<string | null>(null);
  readonly space = signal<PatientSpace | null>(null);
  readonly loadingSpace = signal(false);
  readonly cancellingId = signal<string | null>(null);

  /** Rendez-vous à venir (date >= maintenant, non annulés). */
  readonly upcoming = computed<Appointment[]>(() => {
    const list = this.space()?.appointments ?? [];
    const now = Date.now();
    return list
      .filter((appointment) => {
        if (appointment.status === 'cancelled') return false;
        const start = appointment.start ? new Date(appointment.start).getTime() : NaN;
        return Number.isNaN(start) ? false : start >= now - 60 * 60 * 1000;
      })
      .sort((a, b) => (a.start ?? '').localeCompare(b.start ?? ''));
  });

  /** Rendez-vous passés (historique). */
  readonly past = computed<Appointment[]>(() => {
    const list = this.space()?.appointments ?? [];
    const now = Date.now();
    return list
      .filter((appointment) => {
        const start = appointment.start ? new Date(appointment.start).getTime() : NaN;
        return Number.isNaN(start) ? false : start < now - 60 * 60 * 1000;
      })
      .sort((a, b) => (b.start ?? '').localeCompare(a.start ?? ''));
  });

  /** Recommandations de lecture envoyées par Emilie. */
  readonly recommendations = computed<Recommendation[]>(() => this.space()?.recommendations ?? []);

  constructor() {
    // Réagit aux changements d'état d'authentification Firebase.
    effect(() => {
      const user = this.firebase.user();
      if (!user) {
        this.space.set(null);
        return;
      }
      if (!user.emailVerified) {
        this.space.set(null);
        this.notice.set(
          'Merci de vérifier votre adresse email : un lien de validation vous a été envoyé. Cliquez sur ce lien, puis sur « Vérifier mon email ».',
        );
        return;
      }
      this.loadSpace();
    });
  }

  ngOnInit(): void {
    // La connexion est gérée par l'effect ci-dessus.
  }

  // ------------------------------------------------------------- authentification
  async submit(): Promise<void> {
    this.error.set(null);
    this.notice.set(null);

    const email = this.email().trim();
    const password = this.password();

    if (!email || !password) {
      this.error.set('Merci de renseigner votre email et votre mot de passe.');
      return;
    }

    this.loading.set(true);
    try {
      const user = await this.firebase.signIn(email, password);
      this.password.set('');
      if (user.emailVerified) {
        await this.linkAndLoad();
      } else {
        this.notice.set(
          "Votre adresse email n'est pas encore vérifiée. Contactez Emilie pour recevoir vos identifiants.",
        );
      }
    } catch (error) {
      this.error.set(humanizeError(error));
    } finally {
      this.loading.set(false);
    }
  }

  async checkVerification(): Promise<void> {
    this.loading.set(true);
    try {
      const user = await this.firebase.refreshUser();
      if (user?.emailVerified) {
        this.notice.set(null);
        await this.linkAndLoad();
      } else {
        this.notice.set(
          "Votre adresse email n'est pas encore vérifiée. Contactez Emilie pour recevoir vos identifiants.",
        );
      }
    } catch (error) {
      this.error.set(humanizeError(error));
    } finally {
      this.loading.set(false);
    }
  }

  async forgotPassword(): Promise<void> {
    const email = this.email().trim();
    if (!email) {
      this.error.set('Renseignez votre email pour recevoir un lien de réinitialisation.');
      return;
    }
    this.loading.set(true);
    try {
      await this.firebase.resetPassword(email);
      this.notice.set(
        'Si un compte existe pour cette adresse, un email de réinitialisation vient d’être envoyé.',
      );
    } catch (error) {
      this.error.set(humanizeError(error));
    } finally {
      this.loading.set(false);
    }
  }

  async logout(): Promise<void> {
    await this.firebase.signOut();
    this.space.set(null);
    this.password.set('');
    this.snackBar.open('Vous êtes déconnecté.', 'Fermer', { duration: 3000 });
  }

  // ------------------------------------------------------------------ données
  /** Rattache la fiche patient au compte, puis charge les rendez-vous. */
  private async linkAndLoad(): Promise<void> {
    try {
      await this.patientService.claimSpace();
    } catch (error) {
      // Un conflit (adresse déjà rattachée à un autre compte) est remonté tel quel.
      this.error.set(humanizeError(error));
      this.loadingSpace.set(false);
      return;
    }
    await this.loadSpace();
  }

  async loadSpace(): Promise<void> {
    this.loadingSpace.set(true);
    this.error.set(null);
    try {
      const space = await this.patientService.getMySpace();
      this.space.set(space);
    } catch (error) {
      this.error.set(humanizeError(error));
      this.space.set(null);
    } finally {
      this.loadingSpace.set(false);
    }
  }

  async requestCancel(appointment: Appointment): Promise<void> {
    const confirmed = window.confirm(
      `Souhaitez-vous demander l’annulation du rendez-vous du ${this.formatDate(appointment.start)} ? Emilie vous répondra pour valider l’annulation.`,
    );
    if (!confirmed) return;

    this.cancellingId.set(appointment.id);
    try {
      await this.patientService.requestCancel(appointment.id);
      this.snackBar.open('Demande d’annulation envoyée.', 'Fermer', { duration: 4000 });
      await this.loadSpace();
    } catch (error) {
      this.error.set(humanizeError(error));
    } finally {
      this.cancellingId.set(null);
    }
  }

  // -------------------------------------------------------------- affichage
  formatDate(iso?: string): string {
    if (!iso) return '';
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return '';
    return date.toLocaleDateString('fr-FR', {
      weekday: 'long',
      year: 'numeric',
      month: 'long',
      day: 'numeric',
    });
  }

  formatTime(iso?: string): string {
    if (!iso) return '';
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return '';
    return date.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' });
  }

  formatRange(appointment: Appointment): string {
    const start = this.formatTime(appointment.start);
    const end = this.formatTime(appointment.end);
    return start && end ? `${start} – ${end}` : start;
  }

  durationLabel(appointment: Appointment): string {
    const duration = Number(appointment.duration);
    if (!Number.isFinite(duration) || duration <= 0) return '';
    if (duration >= 60) {
      const hours = Math.floor(duration / 60);
      const minutes = duration % 60;
      return minutes ? `${hours}h${minutes}` : `${hours}h`;
    }
    return `${duration} min`;
  }

  statusLabel(status: AppointmentStatus): string {
    switch (status) {
      case 'confirmed':
        return 'Confirmé';
      case 'pending':
        return 'En attente de confirmation';
      case 'cancel_requested':
        return 'Annulation demandée';
      case 'cancelled':
        return 'Annulé';
      default:
        return status;
    }
  }

  statusClass(status: AppointmentStatus): string {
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

  mediumLabel(appointment: Appointment): string {
    const medium = (appointment.medium ?? '').toLowerCase();
    const lieu = (appointment.lieu ?? '').toLowerCase();
    if (lieu.includes('visio') || medium.includes('visio')) {
      return 'Visioconférence';
    }
    if (lieu.includes('présentiel') || medium.includes('présentiel')) {
      return 'Présentiel';
    }
    return appointment.medium || appointment.lieu || '';
  }

  patientName(): string {
    const patient = this.space()?.patient;
    if (!patient) return '';
    const full = `${patient.firstName ?? ''} ${patient.lastName ?? ''}`.trim();
    return full || patient.email;
  }

  goHome(): void {
    this.router.navigate(['/']);
  }
}
