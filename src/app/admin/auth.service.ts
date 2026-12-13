import { Injectable, signal } from '@angular/core';

@Injectable({
  providedIn: 'root'
})
export class AuthService {
  private readonly ADMIN_PASSWORD = 'lapin123';
  isAuthenticated = signal<boolean>(false);

  /**
   * Mot de passe admin saisi à la connexion. Conservé en mémoire (jamais
   * écrit sur disque) pour être transmis à l'API `/api/admin/*` via l'en-tête
   * `X-Admin-Password`.
   */
  password = signal<string>('');

  login(password: string): boolean {
    if (password === this.ADMIN_PASSWORD) {
      this.isAuthenticated.set(true);
      this.password.set(password);
      return true;
    }
    return false;
  }

  logout(): void {
    this.isAuthenticated.set(false);
    this.password.set('');
  }
}
