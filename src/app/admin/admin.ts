import { Component, signal, inject, OnInit, OnDestroy } from '@angular/core';
import { CommonModule } from '@angular/common';
import { HttpClient, HttpHeaders } from '@angular/common/http';
import { MatToolbarModule } from '@angular/material/toolbar';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import { MatCardModule } from '@angular/material/card';
import { MatSnackBar, MatSnackBarModule } from '@angular/material/snack-bar';
import { MatDialog, MatDialogModule } from '@angular/material/dialog';
import { MatTabsModule } from '@angular/material/tabs';
import { EmailDialog } from './email-dialog/email-dialog';
import { BilletDialog } from './billet-dialog/billet-dialog';
import {
  PatientAccessDialog,
  PatientAccessData,
} from './patient-access-dialog/patient-access-dialog';
import { AuthService } from './auth.service';
import * as QRCode from 'qrcode';
import { dateToStr, read_email_template } from '../../main';

interface CalendarEvent {
  id: string;
  summary: string;
  description: string;
  start: string;
  end: string;
  status: string;
  colorId: string;
}

/** Résumé d'un patient (API /api/admin/patients). */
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
  lastAppointment?: { start?: string; status?: string } | null;
}

@Component({
  selector: 'app-admin',
  standalone: true,
  imports: [
    CommonModule,
    MatToolbarModule,
    MatButtonModule,
    MatIconModule,
    MatCardModule,
    MatSnackBarModule,
    MatDialogModule,
    MatTabsModule,
  ],
  templateUrl: './admin.html',
  styleUrl: './admin.scss',
})
export class Admin implements OnInit, OnDestroy {
  private http = inject(HttpClient);
  private snackBar = inject(MatSnackBar);
  private dialog = inject(MatDialog);
  private auth = inject(AuthService);

  pendingEvents = signal<CalendarEvent[]>([]);
  loading = signal(false);
  lastQrCodeUrl = signal<string>('');
  lastQrCodeDataUrl = signal<string>('');
  homeUrl = signal<string>('');

  /* --- Espace patient (Firebase) --- */
  showPatients = signal(false);
  patients = signal<PatientSummary[]>([]);
  loadingPatients = signal(false);
  sendingAccess = signal<string | null>(null);

  private refreshIntervalId: ReturnType<typeof setInterval> | null = null;
  private readonly REFRESH_INTERVAL_MS = 2 * 60 * 1000; // 2 minutes

  ngOnInit() {
    this.loadPendingEvents();
    this.refreshIntervalId = setInterval(() => {
      this.loadPendingEvents();
    }, this.REFRESH_INTERVAL_MS);
  }
  ngOnDestroy() {
    if (this.refreshIntervalId !== null) {
      clearInterval(this.refreshIntervalId);
      this.refreshIntervalId = null;
    }
  }

  loadPendingEvents() {
    this.loading.set(true);
    this.http.get<CalendarEvent[]>('/api/calendar/list').subscribe({
      next: (events) => {
        this.pendingEvents.set(events);
        this.loading.set(false);
      },
      error: (err) => {
        console.error('Failed to load pending events:', err);
        this.loading.set(false);
        this.snackBar.open('Erreur lors du chargement des événements', 'Fermer', {
          duration: 3000,
        });
      },
    });
  }

  formatDateTime(dateTimeStr: string | undefined | null): string {
    if (!dateTimeStr) return '';
    const date = new Date(dateTimeStr);
    return date.toLocaleDateString('fr-FR', {
      weekday: 'short',
      year: 'numeric',
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    });
  }

  getEventDetails(description: string): {
    duration: string;
    firstname: string;
    lastname: string;
    media: string;
    email: string;
    phone: string;
    type: string;
    lieu: string;
  } {
    const lines = description.split('\n');
    const details = {
      firstname: '',
      lastname: '',
      duration: '',
      media: '',
      lieu: '',
      email: '',
      phone: '',
      type: '',
    };
    for (const line of lines) {
      if (line.startsWith('Email: ')) details.email = line.replace('Email: ', '');
      if (line.startsWith('Prenom: ')) details.firstname = line.replace('Prenom: ', '');
      if (line.startsWith('Nom: ')) details.lastname = line.replace('Nom: ', '');
      if (line.startsWith('En: ')) details.media = line.replace('En: ', '');
      if (line.startsWith('Téléphone: ')) details.phone = line.replace('Téléphone: ', '');
      if (line.startsWith('Type: ')) details.type = line.replace('Type: ', '');
      if (line.startsWith('Lieu: ')) details.lieu = line.replace('Lieu: ', '');
      if (line.startsWith('Durée: ')) details.duration = line.replace('Durée: ', '');
    }
    return details;
  }

  async confirmEvent(event: CalendarEvent) {
    const emailRegex = /[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}/;
    const emailMatch = event.description.match(emailRegex);
    const extractedEmail = emailMatch ? emailMatch[0] : '';

    const status = this.getEventDetails(event.description);

    let mail = status.lieu.indexOf('visio') > -1 ? 'confirmation_rendezvous_visio' : 'confirmation_rendezvous_surplace';
    if(status.duration=="30min")mail = 'confirmation_rendezvous_visio_gratuit';  //TODO a vérifier

    const body = await read_email_template(
      mail,
      {
        start_str: dateToStr(new Date(event.start)),
        summary: event.summary,
        firstname: status.firstname,
        lastname: status.lastname,
        lieu_rendezvous: status.lieu,
        duration: status.duration,
      },
    );

    this.http
      .post(`/api/calendar/confirm`, {
        event_id: event.id,
        dest_email: extractedEmail,
        email_body: body,
        email_subject: 'Confirmation de votre rendez-vous le ' + dateToStr(new Date(event.start)),
      })
      .subscribe({
        next: () => {
          this.snackBar.open('Événement confirmé', 'Fermer', { duration: 3000 });
          this.loadPendingEvents();
        },
        error: (err) => {
          console.error('Failed to confirm event:', err);
          this.snackBar.open('Erreur lors de la confirmation', 'Fermer', { duration: 3000 });
        },
      });
  }

  async cancelEvent(event: CalendarEvent) {
    const detail = this.getEventDetails(event.description);
    const emailBody = await read_email_template('cancel_rendezvous', {
      start_str: dateToStr(new Date(event.start)),
      firstname: detail.firstname,
      summary: event.summary,
    });

    const dialogRef = this.dialog.open(EmailDialog, {
      width: '500px',
      maxWidth: '95vw',
      maxHeight: '90vh',
      data: { emailBody },
    });

    dialogRef.afterClosed().subscribe((confirmedEmailBody) => {
      if (confirmedEmailBody) {
        this.http
          .post(`/api/calendar/events/${event.id}`, {
            emailBody: confirmedEmailBody,
            emailSubject:
              'Annulation pour votre demande de rendez-vous du ' + dateToStr(new Date(event.start)),
          })
          .subscribe({
            next: () => {
              this.snackBar.open('Événement annulé', 'Fermer', { duration: 3000 });
              this.loadPendingEvents();
            },
            error: (err) => {
              console.error('Failed to cancel event:', err);
              this.snackBar.open("Erreur lors de l'annulation", 'Fermer', { duration: 3000 });
            },
          });
      }
    });
  }

  async sendEmail(event: CalendarEvent) {
    const detail = this.getEventDetails(event.description);
    const emailBody = await read_email_template('envoi_message', {
      firstname: detail.firstname
    });

    const dialogRef = this.dialog.open(EmailDialog, {
      width: '500px',
      maxWidth: '95vw',
      maxHeight: '90vh',
      data: { emailBody }
    });

    dialogRef.afterClosed().subscribe((result) => {
      if (result) {
        this.http.post('/api/sendemail', { event_id: event.id, body: result }).subscribe({
          next: () => {
            this.snackBar.open('Email envoyé', 'Fermer', { duration: 3000 });
          },
          error: (err) => {
            console.error('Failed to send email:', err);
            this.snackBar.open("Erreur lors de l'envoi de l'email", 'Fermer', { duration: 3000 });
          },
        });
      }
    });
  }

  openBilletDialog(): void {
    this.dialog.open(BilletDialog, {
      width: '640px',
      maxWidth: '95vw',
      maxHeight: '90vh',
    });
  }

  // ------------------------------------------------------- espace patient
  /** En-tête d'authentification de l'espace admin. */
  private adminHeaders(): HttpHeaders {
    return new HttpHeaders({ 'X-Admin-Password': this.auth.password() });
  }

  togglePatients(): void {
    this.showPatients.set(!this.showPatients());
    if (this.showPatients()) {
      this.loadPatients();
    }
  }

  loadPatients(): void {
    this.loadingPatients.set(true);
    this.http
      .get<{ patients: PatientSummary[] }>('/api/admin/patients', {
        headers: this.adminHeaders(),
      })
      .subscribe({
        next: (response) => {
          this.patients.set(response.patients ?? []);
          this.loadingPatients.set(false);
        },
        error: (err) => {
          console.error('Failed to load patients:', err);
          this.loadingPatients.set(false);
          this.snackBar.open(
            'Erreur lors du chargement des patients (Firebase configuré ?)',
            'Fermer',
            { duration: 4000 },
          );
        },
      });
  }

  /**
   * Envoie les identifiants de l'espace patient par email (ou réinitialise
   * le mot de passe si `reset` est vrai).
   */
  sendPatientAccess(patient: PatientSummary, reset: boolean): void {
    this.sendingAccess.set(patient.id);
    this.http
      .post<{ status: string; email: string; password?: string }>(
        '/api/patient/access',
        {
          email: patient.email,
          first_name: patient.firstName ?? '',
          reset,
        },
        { headers: this.adminHeaders() },
      )
      .subscribe({
        next: (response) => {
          this.sendingAccess.set(null);
          this.dialog.open(PatientAccessDialog, {
            width: '520px',
            maxWidth: '95vw',
            data: {
              email: response.email ?? patient.email,
              password: response.password ?? '',
              sent: response.status === 'sent',
            } satisfies PatientAccessData,
          });
          this.loadPatients();
        },
        error: (err) => {
          console.error('Failed to send patient access:', err);
          this.sendingAccess.set(null);
          this.snackBar.open(
            err?.error?.detail ?? "Erreur lors de l'envoi des accès",
            'Fermer',
            { duration: 5000 },
          );
        },
      });
  }

  patientName(patient: PatientSummary): string {
    const full = `${patient.firstName ?? ''} ${patient.lastName ?? ''}`.trim();
    return full || patient.email;
  }



  generateQrCode() {
    const timestamp = Date.now().toString(16);
    const baseUrl = window.location.origin;
    const url = `${baseUrl}/from?t=${timestamp}`;
    this.lastQrCodeUrl.set(url);
    this.homeUrl.set(`${baseUrl}/?t=${timestamp}`);

    QRCode.toDataURL(url, { width: 512, margin: 2 })
      .then((dataUrl: any) => {
        this.lastQrCodeDataUrl.set(dataUrl);
        const link = document.createElement('a');
        link.href = dataUrl;
        link.download = `qrcode-carte-${timestamp}.png`;
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
        this.snackBar.open('QR Code généré et téléchargé', 'Fermer', { duration: 3000 });
      })
      .catch((err: any) => {
        console.error('Failed to generate QR code:', err);
        this.snackBar.open('Erreur lors de la génération du QR code', 'Fermer', { duration: 3000 });
      });
  }

  async copierUrl(url?: string): Promise<void> {
    const value = url ?? this.lastQrCodeUrl();
    if (!value) {
      return;
    }
    try {
      await navigator.clipboard.writeText(value);
      this.snackBar.open('URL copiée dans le presse-papiers', 'Fermer', { duration: 3000 });
    } catch {
      this.snackBar.open('Copie impossible — sélectionnez le lien manuellement', 'Fermer', { duration: 4000 });
    }
  }

  async copierQrCode(): Promise<void> {
    const dataUrl = this.lastQrCodeDataUrl();
    if (!dataUrl) {
      return;
    }
    try {
      const blob = await (await fetch(dataUrl)).blob();
      await navigator.clipboard.write([
        new ClipboardItem({ [blob.type]: blob }),
      ]);
      this.snackBar.open('QR Code copié dans le presse-papiers', 'Fermer', { duration: 3000 });
    } catch {
      this.snackBar.open('Copie impossible — téléchargez le QR code', 'Fermer', { duration: 4000 });
    }
  }
}
