import { Component, ElementRef, OnInit, ViewChild, effect, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import { MatCardModule } from '@angular/material/card';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatProgressSpinnerModule } from '@angular/material/progress-spinner';
import { MatSnackBar, MatSnackBarModule } from '@angular/material/snack-bar';
import { ChatMessage, ChatStats, PatientService, humanizeError } from '../../core/patient.service';

/**
 * Conversation avec l'assistant IA (DeepSeek) dans l'espace patient.
 *
 * La conversation est enregistrée côté serveur (Firestore) ; l'assistant
 * reçoit le prompt de la thérapeute injecté au début de la conversation.
 */
@Component({
  selector: 'app-patient-chat',
  standalone: true,
  imports: [
    CommonModule,
    FormsModule,
    MatButtonModule,
    MatIconModule,
    MatCardModule,
    MatFormFieldModule,
    MatInputModule,
    MatProgressSpinnerModule,
    MatSnackBarModule,
  ],
  templateUrl: './patient-chat.html',
  styleUrl: './patient-chat.scss',
})
export class PatientChat implements OnInit {
  private readonly patientService = inject(PatientService);
  private readonly snackBar = inject(MatSnackBar);

  @ViewChild('scrollArea') private scrollArea?: ElementRef<HTMLDivElement>;

  readonly messages = signal<ChatMessage[]>([]);
  readonly draft = signal('');
  readonly sending = signal(false);
  readonly loading = signal(false);
  readonly open = signal(true);
  readonly closedReason = signal<string | null>(null);
  readonly aiAvailable = signal(true);
  readonly stats = signal<ChatStats | null>(null);
  /** Date de fin de la période d'échange (si le thérapeute l'a fixée). */
  readonly deadlineAt = signal<string | null>(null);

  private readonly sessionId = `s-${Math.random().toString(36).slice(2, 10)}`;

  constructor() {
    // Fait défiler la conversation vers le dernier message
    effect(() => {
      this.messages();
      setTimeout(() => this.scrollToBottom(), 0);
    });
  }

  ngOnInit(): void {
    this.load();
  }

  async load(): Promise<void> {
    this.loading.set(true);
    try {
      const history = await this.patientService.getChatHistory();
      this.messages.set(history.messages ?? []);
      this.open.set(history.open);
      this.closedReason.set(history.reason ?? null);
      this.aiAvailable.set(history.aiAvailable);
      this.stats.set(history.stats);
      this.deadlineAt.set(history.settings?.deadlineAt ?? null);
    } catch (error) {
      this.snackBar.open(humanizeError(error), 'Fermer', { duration: 4000 });
    } finally {
      this.loading.set(false);
    }
  }

  async send(): Promise<void> {
    const message = this.draft().trim();
    if (!message || this.sending()) return;

    this.draft.set('');
    this.sending.set(true);
    try {
      const response = await this.patientService.sendChatMessage(message, this.sessionId);
      this.messages.set(response.messages ?? []);
      this.stats.set(response.stats);
      if (response.closed) {
        this.open.set(false);
        this.closedReason.set('duration_reached');
      }
    } catch (error) {
      this.snackBar.open(humanizeError(error), 'Fermer', { duration: 5000 });
      this.draft.set(message);
    } finally {
      this.sending.set(false);
    }
  }

  // ---------------------------------------------------------------- affichage
  formatTime(iso?: string): string {
    if (!iso) return '';
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return '';
    return date.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' });
  }

  formatDate(iso?: string | null): string {
    if (!iso) return '';
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return '';
    return date.toLocaleDateString('fr-FR', {
      day: 'numeric',
      month: 'long',
      year: 'numeric',
    });
  }

  formatDuration(ms?: number | null): string {
    const total = Math.max(0, Math.round((ms ?? 0) / 1000));
    if (total < 60) return `${total} s`;
    const minutes = Math.floor(total / 60);
    const seconds = total % 60;
    if (minutes < 60) return seconds ? `${minutes} min ${seconds}` : `${minutes} min`;
    const hours = Math.floor(minutes / 60);
    return `${hours} h ${minutes % 60}`;
  }

  private scrollToBottom(): void {
    const element = this.scrollArea?.nativeElement;
    if (element) {
      element.scrollTop = element.scrollHeight;
    }
  }
}
