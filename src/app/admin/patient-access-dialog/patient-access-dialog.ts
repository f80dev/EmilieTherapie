import { Component, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import { MatCardModule } from '@angular/material/card';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatSnackBar, MatSnackBarModule } from '@angular/material/snack-bar';
import { MAT_DIALOG_DATA, MatDialogModule, MatDialogRef } from '@angular/material/dialog';

export interface PatientAccessData {
  email: string;
  password: string;
  sent: boolean;
}

/**
 * Affiche les identifiants de l'espace patient après envoi par email,
 * pour permettre à Emilie de les communiquer oralement si besoin.
 */
@Component({
  selector: 'app-patient-access-dialog',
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
    MatDialogModule,
  ],
  templateUrl: './patient-access-dialog.html',
  styleUrl: './patient-access-dialog.scss',
})
export class PatientAccessDialog {
  protected readonly data = inject<PatientAccessData>(MAT_DIALOG_DATA);
  private readonly dialogRef = inject(MatDialogRef<PatientAccessDialog>);
  private readonly snackBar = inject(MatSnackBar);

  protected close(): void {
    this.dialogRef.close();
  }

  protected async copyPassword(): Promise<void> {
    try {
      await navigator.clipboard.writeText(this.data.password);
      this.snackBar.open('Mot de passe copié', 'Fermer', { duration: 2000 });
    } catch {
      this.snackBar.open('Copie impossible', 'Fermer', { duration: 3000 });
    }
  }
}
