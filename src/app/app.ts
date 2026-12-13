import { Component, signal, inject, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { firstValueFrom } from 'rxjs';
import { MatToolbarModule } from '@angular/material/toolbar';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import { MatCardModule } from '@angular/material/card';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatCheckboxModule } from '@angular/material/checkbox';
import { MatDatepickerModule } from '@angular/material/datepicker';
import { MatNativeDateModule } from '@angular/material/core';
import { MatSnackBar, MatSnackBarModule } from '@angular/material/snack-bar';
import { MatChipsModule } from '@angular/material/chips';
import { MatButtonToggleModule } from '@angular/material/button-toggle';
import { MatExpansionModule } from '@angular/material/expansion';
import { MatSelectModule } from '@angular/material/select';
import { MatDialog, MatDialogModule } from '@angular/material/dialog';
import { FormsModule } from '@angular/forms';
import { ConfirmRdvDialog, ConfirmRdvDialogData } from './confirm-rdv-dialog/confirm-rdv-dialog';
import * as packageJson from '../../package.json';
import { VerticalCard } from './vertical-card/vertical-card';
import { ScreenService } from './screen.service';
import { AnalyticsService } from './analytics.service';
import { dateToStr, read_email_template } from '../main';
import { Router, RouterLink } from '@angular/router';

interface BusySlot {
  time: string;
  duration: number;
}

interface GpsCoordinates {
  latitude: number;
  longitude: number;
}

export interface Lieu {
  id: string;
  nom: string;
  adresse: string;
  gps: GpsCoordinates;
  indisponibilites: { date: string; time: string; duration: number }[];
}

export interface Faq {
  id: number;
  question: string;
  reponse: string;
  icon: string;
}

export interface TypeSeance {
  id: string;
  nom: string;
  duree: number;
  contenu: string;
  objectif: string;
  description: string;
}

interface UserContactData {
  nom: string;
  prenom: string;
  email: string;
  telephone: string;
  selectedLieuId?: string;
}

const LOCALSTORAGE_KEY = 'emilie_therapie_user_data';
const SITE_VERSION = packageJson.version;

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [
    CommonModule,
    FormsModule,
    MatToolbarModule,
    MatButtonModule,
    MatIconModule,
    MatCardModule,
    MatFormFieldModule,
    MatInputModule,
    MatCheckboxModule,
    MatDatepickerModule,
    MatNativeDateModule,
    MatSnackBarModule,
    MatChipsModule,
    MatButtonToggleModule,
    MatExpansionModule,
    MatSelectModule,
    MatDialogModule,
    VerticalCard,
    RouterLink,
  ],
  templateUrl: './app.html',
  styleUrl: './app.scss',
})
export class App implements OnInit {
  private http = inject(HttpClient);
  private snackBar = inject(MatSnackBar);
  private dialog = inject(MatDialog);
  protected screenService = inject(ScreenService);
  protected analytics = inject(AnalyticsService);

  protected readonly title = signal('Psychothérapie');
  protected readonly siteVersion = SITE_VERSION;

  // Form fields
  nom = signal('');
  prenom = signal('');
  email = signal('');
  telephone = signal('');
  message = signal('');
  selectedDate = signal<Date | null>(null);
  selectedTime = signal<string>('');
  seanceType = signal<'callback' | 'distant' | 'presentiel'>('distant');
  selectedTypeSeance = signal<TypeSeance | null>(null);
  selectedLieu = signal<Lieu | null>(null);
  isMobileMenuOpen = signal(false);
  acceptTerms = signal(false);

  // Time slots are now generated dynamically based on selected appointment type duration
  timeSlots = signal<string[]>([]);

  // Busy slots fetched from Google Calendar: date string → busy slots for that day
  busySlots = signal<Map<string, BusySlot[]>>(new Map());

  // Loading state for calendar
  loadingSlots = signal(false);

  // FAQs loaded from JSON
  faqs: Faq[] = [];

  // Lieux (locations) loaded from JSON
  lieux: Lieu[] = [];

  // Types de séances loaded from JSON
  typesSeances: TypeSeance[] = [];

  methodPrinciples = [
    {
      icon: 'handshake',
      title: "L'Intelligence Relationnelle (IR®)",
      description:
        'Approche neurobiologique à la fois profonde (par son action sur le système nerveux) et douce (par la sécurité que la co-régulation instaure durablement)',
      description_back:
        "L'IR® s\'appuie sur trois socles scientifiques pour \"reconfigurer\" le système nerveux autonome, c'est-à-dire ramener de l'apaisement et de la souplesse " +
        'là où le trauma a instauré de la rigidité et de la coupure : ' +
        "<br>1. la théorie de l'attachement ou comment, à travers le lien thérapeutique sécure, je vous propose de vivre une expérience réparatrice " +
        "dans ces zones douloureuses d'insécurité affective et relationnelle ; " +
        "<br>2. la théorie polyvagale pour vous apprendre à repérer, 'apprivoiser et recalibrer ensemble (puis de façon autonome) les réactions" +
        'automatiques de votre système nerveux, puis revenir à la sécurité ; ' +
        '<br>3. le modèle IFS (système familial intérieur) ou comment le dialogue doux et bienveillant avec vos différentes Parts* ' +
        "permet de retrouver un profond sentiment de paix intérieure (* ces sous-personnalités qui trahissent et portent vos blessures ou qui s'épuisent, au contraire, à protéger vos zones de fragilité)",
    },
    {
      icon: 'visibility',
      title: "L'EMDR et les ressources de stabilisation",
      description:
        'Approche de désensibilisation et de retraitement du vécu traumatique, par une stimulation bilatérale alternée',
      description_back:
        "Le traumatisme, ça n'est pas tant l'évènement en lui-même que votre ressenti d'une insécurité extrême, au moment où il s'est produit. En situation de grand danger, le cerveau humain peut aller jusqu'à \"dysjoncter\" et empêcher ce vécu traumatique d'être \"digéré\" normalement. L'EMDR a pour objectif de relancer le processus naturel de guérison du psychisme, en permettant à votre vécu - resté bloqué dans la mémoire traumatique - de rejoindre la mémoire autobiographique... et d'être ainsi classé dans vos \"archives personnelles\". Dans ce cadre, les techniques d'ancrage et de stabilisation émotionnelle sont autant de ressources précieuses, pour accompagner ce processus - à votre rythme et en toute sécurité",
    },
    {
      icon: 'self_improvement',
      title: 'La thérapie sensori-motrice',
      description:
        "Approche somatique qui utilise le corps comme ressource principale d'informations et de changements",
      description_back:
        "Là où la parole s\'arrête, le corps - lui -  se souvient. Ainsi, vos blessures profondes et vos carences s'inscrivent dans la mémoire implicite, sous la forme de tensions, micro-expressions, postures ou gestes chroniques. Dans une approche \"Bottom-Up\" (du corps vers l'esprit), je vous aide à décrypter votre récit somatique, j'accompagne votre corps à achever les actions de défense qui ont possiblement été inhibées, et je soutiens votre régulation émotionnelle par les mouvements du corps",
    },
    {
      icon: 'psychology',
      title: 'Les thérapies cognitivo-comportementales et émotionnelles (TCCE)',
      description: "Approche pragmatique centrée sur l'ancrage dans le ici & maintenant",
      description_back:
        'Les TCCE permettent de modifier les pensées et comportements inadaptés en restant concentré.e sur le présent. Cette approche est idéale pour identifier la manière dont vos pensées influencent directement vos émotions, vos comportements, voire vos boucles anxieuses ou de rumination',
    },
  ];

  flippedCards: { [key: string]: boolean } = {};

  flipCard(title: string): void {
    this.flippedCards[title] = !this.flippedCards[title];
  }

  private cloudSizes = ['xl', 'lg', 'md', 'sm', 'xs'];
  private cloudRotations = [0, 5, -5, 10, -10, 3, -3, 8, -8];
  private cloudColors = [
    '#5c6f7d',
    '#7a8fa3',
    '#4a5c6a',
    '#6b8299',
    '#8fa4b8',
    '#9eb3c4',
    '#5d7a8f',
    '#4e6d7a',
    '#6a8a9e',
    '#7d97a8',
  ];

  getCloudSize(index: number): string {
    return this.cloudSizes[index % this.cloudSizes.length];
  }

  getCloudRotation(index: number): number {
    return this.cloudRotations[index % this.cloudRotations.length];
  }

  getCloudColor(index: number): string {
    return this.cloudColors[index % this.cloudColors.length];
  }

  private router = inject(Router);

  ngOnInit() {
    // Handle redirect from 404.html for GitHub Pages SPA routing
    const redirectTo = sessionStorage.getItem('redirectTo');
    if (redirectTo && redirectTo !== '/') {
      sessionStorage.removeItem('redirectTo');
      console.log('[Router] Handling redirect to:', redirectTo);
      // Navigate using Angular Router after initialization
      this.router.navigateByUrl(redirectTo);
    }

    // DEBUG: Log URL fragment for debugging navigation issues
    console.log('[Debug] Current URL:', window.location.href);
    console.log('[Debug] Hash fragment:', window.location.hash);
    if (window.location.hash) {
      const fragment = window.location.hash.substring(1);
      console.log('[Debug] Fragment to scroll to:', fragment);
      // Scroll to fragment after a brief delay to ensure DOM is ready
      setTimeout(() => {
        console.log('[Debug] Attempting scroll to:', fragment);
        this.scrollTo(fragment);
      }, 100);
    }

    this.loadUserDataFromLocalStorage();
    this.loadFaqs();
    this.loadLieux();
    this.loadTypesSeances();
  }

  private loadFaqs(): void {
    this.http.get<Faq[]>('data/faqs.json').subscribe({
      next: (data) => {
        this.faqs = data;
      },
      error: (err) => {
        console.error('Failed to load FAQs:', err);
      },
    });
  }

  private loadLieux(): void {
    this.http.get<Lieu[]>('data/lieux.json').subscribe({
      next: (data) => {
        this.lieux = data;
        // Restore selected lieu from localStorage if available
        const stored = localStorage.getItem(LOCALSTORAGE_KEY);
        if (stored) {
          try {
            const data: UserContactData = JSON.parse(stored);
            if (data.selectedLieuId) {
              const lieu = this.lieux.find((l) => l.id === data.selectedLieuId);
              if (lieu) {
                this.selectedLieu.set(lieu);
              }
            }
          } catch (err) {
            console.error('Failed to parse stored user data:', err);
          }
        }
      },
      error: (err) => {
        console.error('Failed to load lieux:', err);
      },
    });
  }

  private loadTypesSeances(): void {
    this.http.get<TypeSeance[]>('data/types-seances.json').subscribe({
      next: (data) => {
        this.typesSeances = data;
        // Set default selection to first type
        if (data.length > 0) {
          this.selectedTypeSeance.set(data[0]);
          this.generateTimeSlots();
        }
      },
      error: (err) => {
        console.error('Failed to load types seances:', err);
      },
    });
  }

  selectTypeSeance(typeSeance: TypeSeance): void {
    this.selectedTypeSeance.set(typeSeance);
    if(typeSeance.id==="prise-contact"){
      this.seanceType.set("distant")
      this.selectedLieu.set(null)
    }
    this.selectedTime.set(''); // Reset time when type changes
    this.generateTimeSlots();
  }



  private generateTimeSlots(): void {
    const duration = (this.selectedTypeSeance()?.duree || 60) + 15; // Add 15 min buffer between sessions
    const slots: string[] = [];
    const startHour = 8 * 60; // 8h in minutes
    const endHour = 20 * 60; // 20h in minutes

    for (let time = startHour; time + duration <= endHour; time += duration) {
      const hours = Math.floor(time / 60);
      const minutes = time % 60;
      slots.push(`${hours.toString().padStart(2, '0')}:${minutes.toString().padStart(2, '0')}`);
    }

    this.timeSlots.set(slots);
  }

  private loadUserDataFromLocalStorage(): void {
    console.log('[LocalStorage] Attempting to load user data...');
    try {
      const stored = localStorage.getItem(LOCALSTORAGE_KEY);
      if (stored) {
        const data: UserContactData = JSON.parse(stored);
        console.log('[LocalStorage] Data found:', data);
        this.nom.set(data.nom || '');
        this.prenom.set(data.prenom || '');
        this.email.set(data.email || '');
        this.telephone.set(data.telephone || '');
        console.log('[LocalStorage] User data loaded successfully');
      } else {
        console.log('[LocalStorage] No stored data found');
      }
    } catch (err) {
      console.error('[LocalStorage] Failed to load user data:', err);
    }
  }

  protected share() {
    let url=window.location.protocol
    if (navigator.share) {
      navigator.share({
        title: 'Emilie Pommier Thérapeute',
        url: url,
      }).then(() => {
        console.log('Merci pour le partage');
      })
        .catch(console.error);
    } else {
      navigator.clipboard.writeText(url).then(r => alert("lien copié dans le presse papier"));
    }
  }


  private saveUserDataToLocalStorage(): void {
    console.log('[LocalStorage] Attempting to save user data...');
    try {
      const data: UserContactData = {
        nom: this.nom(),
        prenom: this.prenom(),
        email: this.email(),
        telephone: this.telephone(),
        selectedLieuId: this.selectedLieu()?.id,
      };
      localStorage.setItem(LOCALSTORAGE_KEY, JSON.stringify(data));
      console.log('[LocalStorage] User data saved:', data);
    } catch (err) {
      console.error('[LocalStorage] Failed to save user data:', err);
    }
  }

  onContactFieldChange(): void {
    this.saveUserDataToLocalStorage();
  }

  scrollTo(section: string) {
    const element = document.getElementById(section);
    if (element) {
      element.scrollIntoView({ behavior: 'smooth', block: 'start' });
      // Analytics — tracking des sections visitées via le menu
      if (section === 'rdv') this.analytics.viewRdvSection();
    }
  }

  isSlotAvailable(time: string): boolean {
    const date = this.selectedDate();
    if (!date) return false;

    const dateStr = this.dateToString(date);
    const busy = this.busySlots().get(dateStr) || [];

    const [slotH, slotM] = time.split(':').map(Number);
    const slotStartMin = slotH * 60 + slotM;
    const duration = this.selectedTypeSeance()?.duree || 60;
    const slotEndMin = slotStartMin + duration;

    for (const b of busy) {
      const [bH, bM] = b.time.split(':').map(Number);
      const bStartMin = bH * 60 + bM;
      const bEndMin = bStartMin + b.duration;

      if (slotStartMin < bEndMin && slotEndMin > bStartMin) {
        return false;
      }
    }

    // Check lieu-specific busy slots if a lieu is selected
    const lieu = this.selectedLieu();
    if (lieu) {
      const lieuBusySlots = lieu.indisponibilites.filter((i) => i.date === dateStr);
      for (const b of lieuBusySlots) {
        const [bH, bM] = b.time.split(':').map(Number);
        const bStartMin = bH * 60 + bM;
        const bEndMin = bStartMin + b.duration;

        if (slotStartMin < bEndMin && slotEndMin > bStartMin) {
          return false;
        }
      }
    }

    return true;
  }

  availableSlots(): string[] {
    return this.timeSlots().filter((s) => this.isSlotAvailable(s));
  }

  selectTimeSlot(time: string) {
    if (this.isSlotAvailable(time)) {
      this.selectedTime.set(time);
    }
  }

  selectLieu(lieu: Lieu) {
    this.selectedLieu.set(lieu);
    this.selectedTime.set(''); // Reset time when lieu changes
  }

  isFormValid(): boolean {
    const lieuValid = (this.seanceType() === 'distant' || this.selectedLieu() !== null);
    return (
      this.nom().trim().length > 0 &&
      this.prenom().trim().length > 0 &&
      this.email().trim().length > 0 &&
      this.email().includes('@') &&
      this.selectedTypeSeance != null &&
      this.selectedDate() !== null &&
      this.selectedTime() !== '' &&
      this.acceptTerms() &&
      lieuValid
    );
  }



  async submitAppointment() {
    if (!this.isFormValid()) {
      this.snackBar.open('Veuillez remplir tous les champs obligatoires', 'Fermer', {
        duration: 3000,
        panelClass: ['error-snackbar'],
      });
      return;
    }

    const date = this.selectedDate();
    const dateStr = date
      ? date.toLocaleDateString('fr-FR', {
          weekday: 'long',
          year: 'numeric',
          month: 'long',
          day: 'numeric',
        })
      : '';

    const lieu = this.selectedLieu();
    const dialogData: ConfirmRdvDialogData = {
      dateStr,
      heure: this.selectedTime(),
      duree: this.selectedTypeSeance()?.duree || 60,
      typeSeance: this.selectedTypeSeance()?.nom || '',
      medium: this.seanceType() === 'distant' ? 'distant' : 'presentiel',
      lieuNom: lieu?.nom,
      lieuAdresse: lieu?.adresse,
    };

    const dialogRef = this.dialog.open(ConfirmRdvDialog, {
      width: '520px',
      maxWidth: '95vw',
      data: dialogData,
      disableClose: false,
      autoFocus: 'dialog',
    });

    const confirmed = await firstValueFrom(dialogRef.afterClosed());
    if (!confirmed) {
      return;
    }

    await this.processAppointmentSubmission();
  }

  private async processAppointmentSubmission() {
    // Save user data to localStorage before submitting
    this.saveUserDataToLocalStorage();

    const date = this.selectedDate();
    const dateStr = date
      ? date.toLocaleDateString('fr-FR', {
          weekday: 'long',
          year: 'numeric',
          month: 'long',
          day: 'numeric',
        })
      : '';

    const seanceTypeLabel = (this.seanceType() === 'distant') ? 'En: visioconference' : 'En: présentiel'

    const lieu =
      this.seanceType() === 'presentiel' && this.selectedLieu()
        ? `Lieu: ${this.selectedLieu()!.nom} - ${this.selectedLieu()!.adresse}`
        : 'Lieu: En visioconference';

    const typeSeanceInfo = this.selectedTypeSeance() ? `\nType de séance: ${this.selectedTypeSeance()!.description}` : '';
    const typeSeanceDuration = this.selectedTypeSeance()?.duree || 60;
    const taskTitle = `RDV: ${this.prenom()} ${this.nom()} — ${dateStr} à ${this.selectedTime()}`;
    const taskNotes = `${typeSeanceInfo}\n${lieu}\nEmail: ${this.email()}\nTéléphone: ${this.telephone()}\nMessage: ${this.message()}\nPrenom: ${this.prenom()}\nNom: ${this.nom()}\nDurée: ${typeSeanceDuration}min`;

    // Calculate start and end times for calendar event
    const selectedDate = this.selectedDate();
    const selectedTime = this.selectedTime();


    if (selectedDate && selectedTime) {
      const [hours, minutes] = selectedTime.split(':').map(Number);
      const startDateTime = new Date(selectedDate);
      startDateTime.setHours(hours, minutes, 0, 0);

      const endDateTime = new Date(startDateTime);
      endDateTime.setMinutes(endDateTime.getMinutes() + typeSeanceDuration);

      const formatDateTime = (d: Date) => d.toISOString();

      let body= await read_email_template('confirmation_demande', {
        start_time: dateToStr(startDateTime),
        firstname: this.prenom(),
        lastname: this.nom(),
        medium: this.seanceType() == 'distant' ? 'en visio' : 'en présentiel',
        duration: typeSeanceDuration + 'min',
      })

      let event:any = {
        title: taskTitle,
        start_time: startDateTime,
        end_time: endDateTime,
        description: taskNotes,
        email: this.email(),
        email_body:body,
        email_subject: 'Réception de votre demande',
        phone: this.telephone(),
        seance_type: this.selectedTypeSeance()?.nom || seanceTypeLabel,
      };
      // Add to Google Calendar as "à confirmer"
      this.http
        .post('/api/calendar/add-to-calendar',event)
        .subscribe({
          next: (created: any) => {
            event.id=created.id
            this.notifyEmilie(event);
          },
          error: (err) => console.error('Failed to add calendar event:', err),
        });
    }

    const message = `Merci ${this.prenom()} ! Votre demande de rendez-vous a bien été envoyée. Je vous contacterai sous 24 à 48h pour confirmer ce rendez-vous.`;

    this.snackBar.open(message, 'Fermer', {
      duration: 5000,
      panelClass: ['success-snackbar'],
    });

    // Analytics — lead capturé (home form)
    this.analytics.leadCaptured('direct');

    // Keep user contact info in localStorage, only reset appointment-specific fields
    this.message.set('');
    this.selectedDate.set(null);
    this.selectedTime.set('');
    this.seanceType.set('presentiel');
    this.selectedTypeSeance.set(this.typesSeances.length > 0 ? this.typesSeances[0] : null);
    this.selectedLieu.set(null);
    this.acceptTerms.set(false);
  }

  getMinDate(): Date {
    return new Date();
  }

  getMaxDate(): Date {
    const date = new Date();
    date.setMonth(date.getMonth() + 2);
    return date;
  }

  // Called when a date is selected in the calendar
  version: string = packageJson.version;
  async onDateSelected(date: Date | null) {
    this.selectedDate.set(date);
    this.selectedTime.set('');

    if (!date) return;

    // Analytics — vue du calendrier
    this.analytics.viewCalendar();

    const day = date.getDay();
    if (day === 0) {
      // Sunday — no slots
      return;
    }

    this.loadingSlots.set(true);

    const dateStr = this.dateToString(date);
    const startStr = dateStr + 'T00:00:00Z';
    const endStr = dateStr + 'T23:59:59Z';

    try {
      const busyMap: Record<string, { time: string; duration: number }[]> =
        (await this.http
          .get<
            Record<string, { time: string; duration: number }[]>
          >(`/api/calendar/busy?start=${dateStr}&end=${dateStr}`)
          .toPromise()) || {};

      // Update busySlots signal
      const newMap = new Map<string, BusySlot[]>();
      for (const [d, slots] of Object.entries(busyMap)) {
        newMap.set(d, slots);
      }
      this.busySlots.set(newMap);
    } catch (err) {
      console.warn('Could not fetch busy slots:', err);
      this.busySlots.set(new Map());
    } finally {
      this.loadingSlots.set(false);
    }
  }

  private dateToString(date: Date): string {
    const y = date.getFullYear();
    const m = String(date.getMonth() + 1).padStart(2, '0');
    const d = String(date.getDate()).padStart(2, '0');
    return `${y}-${m}-${d}`;
  }


  private async notifyEmilie(created: any) {
    console.log("Notification therapeute "+JSON.stringify(created))
    const eventId = created?.id;
    if (!eventId) {
      console.warn('Cannot notify Emilie: missing event id in calendar response');
      return;
    }
    const body = await read_email_template('nouvelle_demande', {
      firstname: this.prenom(),
      lastname: this.nom(),
      phone: created.phone,
      start_time: dateToStr(created.start_time),
      type: created.seance_type
    });
    this.http
      .post('/api/sendemail', {
        event_id: eventId,
        subject:"Nouvelle demande de rendez-vous",
        to:"pommier.therapeute@gmail.com",
        body:body
      })
      .subscribe({
        next: () => {console.log("Confirmation envoyé")},
        error: (err) => console.error("Échec de l'envoi de la notification à Emilie:", err),
      });
  }
}
