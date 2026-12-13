import { Component, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatSelectModule } from '@angular/material/select';
import { MatCheckboxModule } from '@angular/material/checkbox';
import { MAT_DIALOG_DATA, MatDialogModule, MatDialogRef } from '@angular/material/dialog';

export interface PatientMessageData {
  email: string;
  firstName?: string;
  prompts: { id: string; title: string; content: string }[];
}

/**
 * Composeur de message pour un patient.
 *
 * Les prompts attachés au patient peuvent être insérés en un clic comme
 * base du message (ils servent de trames de réponse).
 */
@Component({
  selector: 'app-patient-message-dialog',
  standalone: true,
  imports: [
    CommonModule,
    FormsModule,
    MatButtonModule,
    MatIconModule,
    MatFormFieldModule,
    MatInputModule,
    MatSelectModule,
    MatCheckboxModule,
    MatDialogModule,
  ],
  templateUrl: './patient-message-dialog.html',
  styleUrl: './patient-message-dialog.scss',
})
export class PatientMessageDialog {
  protected readonly data = inject<PatientMessageData>(MAT_DIALOG_DATA);
  private readonly dialogRef = inject(MatDialogRef<PatientMessageDialog>);

  protected readonly subject = signal('');
  protected readonly body = signal('');
  protected readonly selectedPrompt = signal<string | null>(null);

  protected usePrompt(promptId: string | null): void {
    this.selectedPrompt.set(promptId);
    if (!promptId) return;
    const prompt = this.data.prompts.find((item) => item.id === promptId);
    if (prompt) {
      this.body.set(prompt.content);
    }
  }

  protected send(): void {
    const subject = this.subject().trim();
    const body = this.body().trim();
    if (!subject || !body) return;
    this.dialogRef.close({ subject, body });
  }

  protected cancel(): void {
    this.dialogRef.close();
  }
}
