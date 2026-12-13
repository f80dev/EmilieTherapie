import { Component } from '@angular/core';
import { environment } from '../../environments/environment';

/**
 * Bandeau « environnement de test ».
 *
 * Affiché sur toutes les pages (via app.root) quand la build a été réalisée
 * avec la configuration `test` : évite toute confusion entre les données de
 * recette et celles de la production.
 */
@Component({
  selector: 'app-test-banner',
  standalone: true,
  template: `
    @if (visible) {
      <a class="test-banner" [href]="siteUrl" target="_blank" rel="noopener">
        <span class="test-dot"></span>
        <strong>ENVIRONNEMENT DE TEST</strong>
        <span class="test-url">{{ siteUrl }}</span>
      </a>
    }
  `,
  styles: [
    `
      .test-banner {
        position: fixed;
        left: 12px;
        bottom: 12px;
        z-index: 9999;
        display: inline-flex;
        align-items: center;
        gap: 8px;
        padding: 8px 14px;
        border-radius: 999px;
        background: #7c2d12;
        color: #fff;
        font-family: 'Source Sans Pro', system-ui, sans-serif;
        font-size: 0.78rem;
        letter-spacing: 0.04em;
        text-decoration: none;
        box-shadow: 0 6px 20px rgba(0, 0, 0, 0.28);
      }

      .test-dot {
        width: 8px;
        height: 8px;
        border-radius: 50%;
        background: #fbbf24;
      }

      .test-url {
        opacity: 0.85;
      }

      @media (max-width: 600px) {
        .test-banner {
          left: 8px;
          right: 8px;
          justify-content: center;
          font-size: 0.7rem;
        }
      }
    `,
  ],
})
export class TestBanner {
  readonly visible = environment.isTestEnvironment;
  readonly siteUrl = environment.siteUrl;
}
