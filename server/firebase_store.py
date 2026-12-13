"""Stockage Firebase (Authentication + Firestore) des patients et de leurs rendez-vous.

Architecture de sécurité
-----------------------
* Le SDK **Admin** (serveur uniquement) est le seul à écrire dans Firestore.
* Le client web ne lit **jamais** Firestore directement : il passe par les
  endpoints `/api/patient/*` du proxy FastAPI, qui exigent un jeton Firebase ID
  (`Authorization: Bearer <idToken>`) et ne renvoient que les données du
  patient authentifié.
* Les règles Firestore livrées (`firestore.rules`) interdisent tout accès
  client : `allow read, write: if false;`. Le SDK Admin contourne ces règles.

Modèle de données
------------------
```
patients/{patientId}                       # patientId = hash de l'email
  email, firstName, lastName, phone
  firebaseUid: null | "<uid>"              # rempli à la création du compte
  accessCreatedAt, accessSentAt             # création / envoi des identifiants
  createdAt, updatedAt (ISO 8601)

patients/{patientId}/appointments/{apptId} # apptId = id évènement Google Calendar
  calendarEventId, title, start, end        # ISO 8601 avec fuseau
  type, medium, lieu, duration              # minutes
  status: pending | confirmed | cancelled | cancel_requested
  createdAt, updatedAt

patients/{patientId}/notes/{noteId}         # usage interne, invisible du patient
  content, createdAt

patients/{patientId}/recommendations/{id}   # visibles dans l'espace patient
  title, url, description, createdAt

patients/{patientId}/prompts/{id}           # usage interne (trames de travail)
  title, content, createdAt

patients/{patientId}/chat/{messageId}        # conversation IA (DeepSeek)
  role: user | assistant
  content, createdAt, durationMs, sessionId
```

Métriques de conversation (agrégées sur la fiche patient) :
`chatMessageCount`, `chatUserMessageCount`, `chatAssistantMessageCount`,
`chatFirstMessageAt`, `chatLastMessageAt`, `chatSpanMs` (durée totale),
`chatActiveMs` (durée active : les écarts > 5 min ne sont pas comptés),
`chatMaxDurationDays` + `chatDeadlineAt` (durée maximale fixée par la
thérapeute), `chatClosed`.

Variables d'environnement
-------------------------
| Nom | Requis | Description |
|---|---|---|
| `FIREBASE_SERVICE_ACCOUNT` | prod | JSON du compte de service (clé privée incluse). Secret Cloud Run. |
| `GOOGLE_APPLICATION_CREDENTIALS` | alternative | Chemin du fichier JSON du compte de service (ADC). |
| `FIREBASE_PROJECT_ID` | optionnel | ID du projet Firebase (sinon déduit du compte de service). |
| `FIREBASE_DATABASE_ID` | si base régionale | Nom complet de la base Firestore, ex. `projects/MON-PROJET/databases/europe-west1`. À définir si la base n'est pas en localisation par défaut. |
| `DEEPSEEK_API_KEY` | chat IA | Clé API DeepSeek (secret Cloud Run). |
| `DEEPSEEK_MODEL` | optionnel | Défaut `deepseek-chat`. |
| `DEEPSEEK_BASE_URL` | optionnel | Défaut `https://api.deepseek.com`. |
"""

from __future__ import annotations

import datetime
import hashlib
import json
import logging
import os
import re
import secrets
import uuid
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

try:  # firebase-admin est optionnel : le proxy doit démarrer même sans Firebase
    import firebase_admin
    from firebase_admin import auth as fb_auth
    from firebase_admin import credentials as fb_credentials
    from firebase_admin import firestore as fb_firestore

    FIREBASE_AVAILABLE = True
except Exception as exc:  # pragma: no cover
    firebase_admin = None  # type: ignore[assignment]
    fb_auth = None  # type: ignore[assignment]
    fb_credentials = None  # type: ignore[assignment]
    fb_firestore = None  # type: ignore[assignment]
    FIREBASE_AVAILABLE = False
    logger.warning("firebase-admin indisponible: %s", exc)


class FirebaseUnavailable(RuntimeError):
    """Levée quand Firebase n'est pas configuré ou injoignable."""


class PatientAlreadyLinked(RuntimeError):
    """Levée quand le patient est déjà rattaché à un autre compte utilisateur."""


class InvalidToken(RuntimeError):
    """Levée quand un jeton Firebase ID est invalide, expiré ou révoqué."""


STATUS_PENDING = "pending"
STATUS_CONFIRMED = "confirmed"
STATUS_CANCELLED = "cancelled"
STATUS_CANCEL_REQUESTED = "cancel_requested"

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_email(email: str) -> str:
    """Normalise un email (casse + espaces) pour servir de clé de patient."""
    return (email or "").strip().lower()


def is_valid_email(email: str) -> bool:
    return bool(_EMAIL_RE.match(normalize_email(email)))


def patient_doc_id(email: str) -> str:
    """Identifiant de document Firestore déterministe dérivé de l'email.

    On évite l'email brut comme ID : Firestore interdit `/` dans les IDs et
    l'email est une donnée personnelle (meilleure pratique : ID non lisible).
    On utilise donc un hash SHA-256 tronqué, déterministe et réversible via
    le champ `email` stocké dans le document.
    """
    digest = hashlib.sha256(normalize_email(email).encode("utf-8")).hexdigest()
    return digest[:24]


def _now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _to_iso(value: Any) -> Optional[str]:
    """Normalise une date (datetime / str Firestore / timestamp) en ISO 8601."""
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, datetime.datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=datetime.timezone.utc)
        return value.astimezone(datetime.timezone.utc).isoformat()
    return str(value)


def _parse_calendar_datetime(value: Any) -> Optional[str]:
    """Convertit une date Google Calendar ('2026-06-01T10:00:00+02:00') en ISO UTC."""
    if not value:
        return None
    if isinstance(value, datetime.datetime):
        return _to_iso(value)
    text = str(value).strip()
    try:
        parsed = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed.astimezone(datetime.timezone.utc).isoformat()


DESCRIPTION_PATTERNS = {
    "email": re.compile(r"^Email:\s*(.+)$", re.MULTILINE),
    "phone": re.compile(r"^Téléphone:\s*(.+)$", re.MULTILINE),
    "firstName": re.compile(r"^Prenom:\s*(.+)$", re.MULTILINE),
    "lastName": re.compile(r"^Nom:\s*(.+)$", re.MULTILINE),
    "type": re.compile(r"^Type de séance:\s*(.+)$", re.MULTILINE),
    "duration": re.compile(r"^Durée:\s*(.+)$", re.MULTILINE),
    "lieu": re.compile(r"^Lieu:\s*(.+)$", re.MULTILINE),
    "medium": re.compile(r"^En:\s*(.+)$", re.MULTILINE),
}


def parse_description(description: str) -> Dict[str, str]:
    """Extrait les informations patient depuis la description d'un évènement."""
    parsed: Dict[str, str] = {}
    if not description:
        return parsed
    for key, pattern in DESCRIPTION_PATTERNS.items():
        match = pattern.search(description)
        if match:
            parsed[key] = match.group(1).strip()
    return parsed


def generate_password(length: int = 12) -> str:
    """Génère un mot de passe lisible (sans caractères ambigus)."""
    alphabet = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def parse_duration_minutes(duration: str) -> Optional[int]:
    """'60min' / '1h30' / '90' -> minutes."""
    if not duration:
        return None
    text = duration.strip().lower()
    match = re.search(r"(\d+)\s*min", text)
    if match:
        return int(match.group(1))
    match = re.search(r"(\d+)\s*h\s*(\d*)", text)
    if match:
        minutes = int(match.group(1)) * 60
        if match.group(2):
            minutes += int(match.group(2))
        return minutes
    match = re.search(r"^(\d+)$", text)
    if match:
        return int(match.group(1))
    return None


class FirebaseStore:
    """Accès Firestore (patients + rendez-vous) via le SDK Admin."""

    def __init__(self) -> None:
        self._db = None
        self._auth = None
        self._init_error: Optional[str] = None

    # ------------------------------------------------------------------ init
    def _credentials(self):
        raw = os.environ.get("FIREBASE_SERVICE_ACCOUNT", "").strip()
        if raw:
            try:
                info = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise FirebaseUnavailable(
                    "FIREBASE_SERVICE_ACCOUNT n'est pas un JSON valide"
                ) from exc
            return fb_credentials.Certificate(info)
        path = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
        if path:
            return fb_credentials.Certificate(path)
        return fb_credentials.ApplicationDefault()

    def _initialize(self):
        if self._db is not None:
            return
        if not FIREBASE_AVAILABLE:
            raise FirebaseUnavailable(
                "firebase-admin n'est pas installé sur le serveur"
            )
        if not firebase_admin._apps:  # noqa: SLF001 (usage documenté de l'API)
            try:
                firebase_admin.initialize_app(self._credentials())
            except Exception as exc:
                self._init_error = str(exc)
                raise FirebaseUnavailable(
                    f"Initialisation Firebase impossible: {exc}"
                ) from exc
        # Base Firestore régionale : il faut indiquer son nom complet
        # (ex. "projects/MON-PROJET/databases/europe-west1"). Sans cette
        # variable, le SDK Admin utilise la base "(default)".
        database_id = os.environ.get("FIREBASE_DATABASE_ID", "").strip()
        if database_id:
            self._db = fb_firestore.client(database=database_id)
        else:
            self._db = fb_firestore.client()
        self._auth = fb_auth

    @property
    def enabled(self) -> bool:
        """Firebase est-il utilisable sur ce serveur (SDK + configuration) ?"""
        if not FIREBASE_AVAILABLE:
            return False
        return bool(
            os.environ.get("FIREBASE_SERVICE_ACCOUNT", "").strip()
            or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
            or os.environ.get("GOOGLE_CLOUD_PROJECT", "").strip()
            or os.environ.get("GCLOUD_PROJECT", "").strip()
        )

    def db(self):
        self._initialize()
        return self._db

    # ------------------------------------------------------------------ auth
    def verify_id_token(self, token: str) -> Dict[str, Any]:
        """Vérifie un jeton Firebase ID et retourne ses decoded claims."""
        self._initialize()
        try:
            return self._auth.verify_id_token(token)
        except Exception as exc:
            raise InvalidToken(f"Jeton Firebase invalide ou expiré: {exc}") from exc

    # --------------------------------------------------------------- patients
    def _patients_ref(self):
        return self.db().collection("patients")

    # --------------------------------------------------------- comptes Auth
    def ensure_user_access(
        self,
        email: str,
        password: Optional[str] = None,
        display_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Crée (ou réinitialise) le compte Firebase Auth d'un patient.

        Le mot de passe généré est destiné à être envoyé par email au patient :
        il n'est jamais stocké en clair côté serveur (Firebase ne conserve que
        son hash).

        Returns:
            ``{"email": ..., "password": ..., "created": bool}``
        """
        self._initialize()
        email = normalize_email(email)
        if not is_valid_email(email):
            raise ValueError(f"Email patient invalide: {email!r}")

        password = password or generate_password()

        try:
            user = self._auth.get_user_by_email(email)
        except Exception:
            user = None

        if user is None:
            self._auth.create_user(
                email=email,
                password=password,
                email_verified=True,  # l'email est validé par l'envoi des accès
                display_name=display_name or None,
            )
            created = True
        else:
            updates: Dict[str, Any] = {
                "password": password,
                "email_verified": True,
            }
            if display_name:
                updates["display_name"] = display_name
            self._auth.update_user(user.uid, **updates)
            created = False

        self._patients_ref().document(patient_doc_id(email)).set(
            {
                "email": email,
                "accessCreatedAt": _now_iso(),
                "accessUpdatedAt": _now_iso(),
                "updatedAt": _now_iso(),
            },
            merge=True,
        )

        return {"email": email, "password": password, "created": created}

    def has_user_access(self, email: str) -> bool:
        """Le patient possède-t-il déjà un compte Firebase Auth ?"""
        try:
            self._initialize()
            self._auth.get_user_by_email(normalize_email(email))
            return True
        except Exception:
            return False

    def mark_access_sent(self, email: str) -> None:
        """Trace l'envoi des identifiants au patient."""
        try:
            self._patients_ref().document(patient_doc_id(email)).set(
                {"accessSentAt": _now_iso(), "updatedAt": _now_iso()},
                merge=True,
            )
        except Exception as exc:  # pragma: no cover
            logger.error("Mise à jour accessSentAt impossible: %s", exc)

    def list_patients(self) -> List[Dict[str, Any]]:
        """Liste des patients connus avec un résumé de leurs rendez-vous."""
        patients: List[Dict[str, Any]] = []
        try:
            for doc in self._patients_ref().stream():
                data = doc.to_dict() or {}
                appointments = self.list_appointments(doc.id)
                upcoming = [
                    appointment
                    for appointment in appointments
                    if appointment.get("status") != STATUS_CANCELLED
                    and (appointment.get("start") or "") >= _now_iso()[:10]
                ]
                last_appointment = appointments[0] if appointments else None
                patients.append(
                    {
                        "id": doc.id,
                        "email": data.get("email", ""),
                        "firstName": data.get("firstName", ""),
                        "lastName": data.get("lastName", ""),
                        "phone": data.get("phone", ""),
                        "accessCreatedAt": data.get("accessCreatedAt"),
                        "accessSentAt": data.get("accessSentAt"),
                        "appointmentCount": len(appointments),
                        "upcomingCount": len(upcoming),
                        "notesCount": len(self.list_notes(doc.id)),
                        "recommendationsCount": len(self.list_recommendations(doc.id)),
                        "promptsCount": len(self.list_prompts(doc.id)),
                        "chatMessageCount": int(data.get("chatMessageCount", 0)),
                        "chatActiveMs": int(data.get("chatActiveMs", 0)),
                        "chatMaxDurationDays": data.get("chatMaxDurationDays"),
                        "chatClosed": bool(data.get("chatClosed", False)),
                        "chatDeadlineAt": data.get("chatDeadlineAt"),
                        "lastAppointment": last_appointment,
                    }
                )
        except Exception as exc:  # pragma: no cover
            logger.error("Lecture de la liste des patients impossible: %s", exc)
            return []

        patients.sort(
            key=lambda patient: patient.get("lastAppointment", {}).get("start") or "",
            reverse=True,
        )
        return patients

    def _appointment_ref(self, patient_id: str, appointment_id: str):
        return (
            self._patients_ref()
            .document(patient_id)
            .collection("appointments")
            .document(appointment_id)
        )

    def upsert_patient(
        self,
        email: str,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        phone: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Crée ou met à jour la fiche patient (sans toucher au firebaseUid)."""
        email = normalize_email(email)
        if not is_valid_email(email):
            raise ValueError(f"Email patient invalide: {email!r}")

        doc_id = patient_doc_id(email)
        ref = self._patients_ref().document(doc_id)
        snapshot = ref.get()
        data = snapshot.to_dict() if snapshot.exists else {}

        payload: Dict[str, Any] = {
            "email": email,
            "updatedAt": _now_iso(),
        }
        if first_name:
            payload["firstName"] = first_name
        if last_name:
            payload["lastName"] = last_name
        if phone:
            payload["phone"] = phone
        if not snapshot.exists:
            payload["createdAt"] = _now_iso()
            payload["firebaseUid"] = None
        elif first_name and not data.get("firstName"):
            payload["firstName"] = first_name
        elif last_name and not data.get("lastName"):
            payload["lastName"] = last_name
        elif phone and not data.get("phone"):
            payload["phone"] = phone

        ref.set(payload, merge=True)
        return {"id": doc_id, **{**data, **payload}}

    def find_patient_by_uid(self, uid: str) -> Optional[Dict[str, Any]]:
        """Retrouve la fiche patient rattachée à un compte Firebase."""
        if not uid:
            return None
        for doc in self._patients_ref().stream():
            data = doc.to_dict() or {}
            if data.get("firebaseUid") == uid:
                return {"id": doc.id, **data}
        return None

    def claim_patient(self, email: str, uid: str) -> Dict[str, Any]:
        """Rattache la fiche patient (par email) à un compte Firebase.

        - Crée la fiche si le patient s'inscrit avant de prendre rendez-vous.
        - Refuse si la fiche est déjà rattachée à un autre compte.
        """
        email = normalize_email(email)
        if not is_valid_email(email):
            raise ValueError(f"Email patient invalide: {email!r}")

        doc_id = patient_doc_id(email)
        ref = self._patients_ref().document(doc_id)
        snapshot = ref.get()
        data = snapshot.to_dict() if snapshot.exists else {}

        current_uid = data.get("firebaseUid")
        if current_uid and current_uid != uid:
            raise PatientAlreadyLinked(
                "Cette adresse est déjà rattachée à un autre compte."
            )

        payload = {
            "email": email,
            "firebaseUid": uid,
            "updatedAt": _now_iso(),
        }
        if not snapshot.exists:
            payload["createdAt"] = _now_iso()
        ref.set(payload, merge=True)

        return {"id": doc_id, **{**data, **payload}}

    # ------------------------------------------------------------------ chat IA
    def _chat_ref(self, patient_id: str):
        return self._patients_ref().document(patient_id).collection("chat")

    def chat_settings(self, patient_id: str) -> Dict[str, Any]:
        """Réglages de conversation IA du patient (durée max, fermeture...)."""
        snapshot = self._patients_ref().document(patient_id).get()
        data = snapshot.to_dict() if snapshot.exists else {}
        return {
            "maxDurationDays": data.get("chatMaxDurationDays"),
            "deadlineAt": data.get("chatDeadlineAt"),
            "closed": bool(data.get("chatClosed", False)),
            "startedAt": data.get("chatFirstMessageAt"),
            "closedAt": data.get("chatClosedAt"),
        }

    def set_chat_settings(
        self,
        patient_id: str,
        max_duration_days: Optional[int] = None,
        closed: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """Fixe la durée maximale de conversation et/ou ferme la conversation."""
        payload: Dict[str, Any] = {"updatedAt": _now_iso()}

        if max_duration_days is not None:
            days = max(0, int(max_duration_days))
            payload["chatMaxDurationDays"] = days
            # La limite court à partir du premier échange (ou de maintenant si
            # la conversation n'a pas encore commencé).
            snapshot = self._patients_ref().document(patient_id).get()
            data = snapshot.to_dict() if snapshot.exists else {}
            start = data.get("chatFirstMessageAt") or _now_iso()
            if days <= 0:
                payload["chatDeadlineAt"] = None
            else:
                deadline = datetime.datetime.fromisoformat(start) + datetime.timedelta(
                    days=days
                )
                payload["chatDeadlineAt"] = deadline.isoformat()

        if closed is not None:
            payload["chatClosed"] = bool(closed)
            payload["chatClosedAt"] = _now_iso() if closed else None

        self._patients_ref().document(patient_id).set(payload, merge=True)
        return self.chat_settings(patient_id)

    def is_chat_open(self, patient_id: str) -> Dict[str, Any]:
        """La conversation est-elle encore ouverte pour ce patient ?"""
        settings = self.chat_settings(patient_id)
        if settings.get("closed"):
            return {"open": False, "reason": "closed", "settings": settings}

        deadline = settings.get("deadlineAt")
        if deadline:
            try:
                limit = datetime.datetime.fromisoformat(deadline)
                now = datetime.datetime.now(datetime.timezone.utc)
                if limit.tzinfo is None:
                    limit = limit.replace(tzinfo=datetime.timezone.utc)
                if now > limit:
                    return {"open": False, "reason": "duration_reached", "settings": settings}
            except ValueError:
                pass
        return {"open": True, "reason": None, "settings": settings}

    def save_chat_message(
        self,
        patient_id: str,
        role: str,
        content: str,
        duration_ms: int = 0,
        session_id: str = "",
    ) -> Dict[str, Any]:
        """Enregistre un message de la conversation IA et met à jour les compteurs."""
        doc_id = uuid.uuid4().hex[:16]
        now = datetime.datetime.now(datetime.timezone.utc)
        data = {
            "role": role,
            "content": content,
            "createdAt": now.isoformat(),
            "durationMs": int(duration_ms or 0),
            "sessionId": session_id or "",
        }
        self._chat_ref(patient_id).document(doc_id).set(data)

        # Compteurs et métriques sur la fiche patient
        snapshot = self._patients_ref().document(patient_id).get()
        patient = snapshot.to_dict() if snapshot.exists else {}

        previous_last = patient.get("chatLastMessageAt")
        message_count = int(patient.get("chatMessageCount", 0)) + 1
        user_count = int(patient.get("chatUserMessageCount", 0)) + (
            1 if role == "user" else 0
        )
        assistant_count = int(patient.get("chatAssistantMessageCount", 0)) + (
            1 if role == "assistant" else 0
        )

        span_ms = int(patient.get("chatSpanMs", 0))
        active_ms = int(patient.get("chatActiveMs", 0))
        if previous_last:
            try:
                previous = datetime.datetime.fromisoformat(previous_last)
                if previous.tzinfo is None:
                    previous = previous.replace(tzinfo=datetime.timezone.utc)
                delta_ms = int((now - previous).total_seconds() * 1000)
                span_ms += max(0, delta_ms)
                # Temps « actif » : les échanges à plus de 5 min d'écart comptent
                # pour la durée d'une session (au-delà, on considère que la
                # personne n'était pas là).
                active_ms += max(0, min(delta_ms, 5 * 60 * 1000))
            except ValueError:
                pass

        payload = {
            "chatMessageCount": message_count,
            "chatUserMessageCount": user_count,
            "chatAssistantMessageCount": assistant_count,
            "chatLastMessageAt": now.isoformat(),
            "chatSpanMs": span_ms,
            "chatActiveMs": active_ms,
            "updatedAt": _now_iso(),
        }
        if not patient.get("chatFirstMessageAt"):
            payload["chatFirstMessageAt"] = now.isoformat()
        # La limite de durée court à partir du premier échange
        max_days = patient.get("chatMaxDurationDays")
        if max_days and not patient.get("chatDeadlineAt"):
            deadline = now + datetime.timedelta(days=int(max_days))
            payload["chatDeadlineAt"] = deadline.isoformat()

        self._patients_ref().document(patient_id).set(payload, merge=True)
        return {"id": doc_id, **data}

    def list_chat_messages(
        self, patient_id: str, limit: int = 200
    ) -> List[Dict[str, Any]]:
        """Historique de la conversation (ordre chronologique)."""
        messages: List[Dict[str, Any]] = []
        try:
            for doc in self._chat_ref(patient_id).stream():
                messages.append({"id": doc.id, **(doc.to_dict() or {})})
        except Exception as exc:  # pragma: no cover
            logger.error("Lecture de la conversation impossible: %s", exc)
            return []

        messages.sort(key=lambda item: item.get("createdAt") or "")
        if limit and len(messages) > limit:
            messages = messages[-limit:]
        return messages

    def clear_chat(self, patient_id: str) -> int:
        """Efface la conversation et réinitialise les métriques."""
        deleted = 0
        try:
            for doc in self._chat_ref(patient_id).stream():
                doc.reference.delete()
                deleted += 1
        except Exception as exc:  # pragma: no cover
            logger.error("Suppression de la conversation impossible: %s", exc)
        self._patients_ref().document(patient_id).set(
            {
                "chatMessageCount": 0,
                "chatUserMessageCount": 0,
                "chatAssistantMessageCount": 0,
                "chatFirstMessageAt": None,
                "chatLastMessageAt": None,
                "chatSpanMs": 0,
                "chatActiveMs": 0,
                "updatedAt": _now_iso(),
            },
            merge=True,
        )
        return deleted

    def chat_stats(self, patient_id: str) -> Dict[str, Any]:
        """Métriques de la conversation IA (durée + quantité d'échange)."""
        snapshot = self._patients_ref().document(patient_id).get()
        data = snapshot.to_dict() if snapshot.exists else {}
        messages = self.list_chat_messages(patient_id)

        ai_durations = [
            int(message.get("durationMs", 0))
            for message in messages
            if message.get("role") == "assistant" and message.get("durationMs")
        ]
        return {
            "messageCount": int(data.get("chatMessageCount", len(messages))),
            "userMessageCount": int(data.get("chatUserMessageCount", 0)),
            "assistantMessageCount": int(data.get("chatAssistantMessageCount", 0)),
            "exchangeCount": int(data.get("chatUserMessageCount", 0)),
            "firstMessageAt": data.get("chatFirstMessageAt"),
            "lastMessageAt": data.get("chatLastMessageAt"),
            "spanMs": int(data.get("chatSpanMs", 0)),
            "activeMs": int(data.get("chatActiveMs", 0)),
            "averageResponseMs": int(sum(ai_durations) / len(ai_durations))
            if ai_durations
            else 0,
            "settings": self.chat_settings(patient_id),
        }

    # ------------------------------- notes / recommandations / prompts patient
    def _subcollection(self, patient_id: str, name: str):
        return self._patients_ref().document(patient_id).collection(name)

    def _list_subcollection(self, patient_id: str, name: str) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        try:
            for doc in self._subcollection(patient_id, name).stream():
                items.append({"id": doc.id, **(doc.to_dict() or {})})
        except Exception as exc:  # pragma: no cover
            logger.error("Lecture de %s impossible: %s", name, exc)
            return []
        items.sort(key=lambda item: item.get("createdAt") or "", reverse=True)
        return items

    def _add_subcollection_item(
        self, patient_id: str, name: str, payload: Dict[str, Any]
    ) -> Dict[str, Any]:
        doc_id = uuid.uuid4().hex[:16]
        data = {**payload, "createdAt": _now_iso(), "updatedAt": _now_iso()}
        self._subcollection(patient_id, name).document(doc_id).set(data)
        return {"id": doc_id, **data}

    def _delete_subcollection_item(self, patient_id: str, name: str, item_id: str) -> bool:
        try:
            ref = self._subcollection(patient_id, name).document(item_id)
            if not ref.get().exists:
                return False
            ref.delete()
            return True
        except Exception as exc:  # pragma: no cover
            logger.error("Suppression de %s/%s impossible: %s", name, item_id, exc)
            return False

    # -- notes (usage interne thérapeute, jamais visibles du patient) --------
    def list_notes(self, patient_id: str) -> List[Dict[str, Any]]:
        return self._list_subcollection(patient_id, "notes")

    def add_note(self, patient_id: str, content: str) -> Dict[str, Any]:
        content = (content or "").strip()
        if not content:
            raise ValueError("Le contenu de la note est vide")
        return self._add_subcollection_item(
            patient_id, "notes", {"content": content, "visibility": "therapist"}
        )

    def delete_note(self, patient_id: str, note_id: str) -> bool:
        return self._delete_subcollection_item(patient_id, "notes", note_id)

    # -- recommandations de lecture (visibles dans l'espace patient) ---------
    def list_recommendations(self, patient_id: str) -> List[Dict[str, Any]]:
        return self._list_subcollection(patient_id, "recommendations")

    def add_recommendation(
        self, patient_id: str, title: str, url: str, description: str = ""
    ) -> Dict[str, Any]:
        title = (title or "").strip()
        url = (url or "").strip()
        if not title:
            raise ValueError("Le titre de la recommandation est vide")
        if not url:
            raise ValueError("Le lien de la recommandation est vide")
        if not url.lower().startswith(("http://", "https://")):
            url = f"https://{url}"
        return self._add_subcollection_item(
            patient_id,
            "recommendations",
            {
                "title": title,
                "url": url,
                "description": (description or "").strip(),
                "visibility": "patient",
            },
        )

    def delete_recommendation(self, patient_id: str, item_id: str) -> bool:
        return self._delete_subcollection_item(patient_id, "recommendations", item_id)

    # -- prompts attachés au patient (usage interne) -------------------------
    def list_prompts(self, patient_id: str) -> List[Dict[str, Any]]:
        return self._list_subcollection(patient_id, "prompts")

    def add_prompt(self, patient_id: str, title: str, content: str) -> Dict[str, Any]:
        title = (title or "").strip()
        content = (content or "").strip()
        if not title:
            raise ValueError("Le titre du prompt est vide")
        if not content:
            raise ValueError("Le contenu du prompt est vide")
        return self._add_subcollection_item(
            patient_id,
            "prompts",
            {"title": title, "content": content, "visibility": "therapist"},
        )

    def delete_prompt(self, patient_id: str, item_id: str) -> bool:
        return self._delete_subcollection_item(patient_id, "prompts", item_id)

    def patient_detail(self, patient_id: str) -> Dict[str, Any]:
        """Fiche complète d'un patient (espace admin)."""
        snapshot = self._patients_ref().document(patient_id).get()
        patient = snapshot.to_dict() if snapshot.exists else {}
        return {
            "patient": {
                "id": patient_id,
                "email": patient.get("email", ""),
                "firstName": patient.get("firstName", ""),
                "lastName": patient.get("lastName", ""),
                "phone": patient.get("phone", ""),
                "createdAt": patient.get("createdAt"),
                "accessCreatedAt": patient.get("accessCreatedAt"),
                "accessSentAt": patient.get("accessSentAt"),
                "firebaseUid": patient.get("firebaseUid"),
            },
            "appointments": self.list_appointments(patient_id),
            "notes": self.list_notes(patient_id),
            "recommendations": self.list_recommendations(patient_id),
            "prompts": self.list_prompts(patient_id),
            "chat": {
                "messages": self.list_chat_messages(patient_id),
                "stats": self.chat_stats(patient_id),
            },
        }

    # ----------------------------------------------------------- rendez-vous
    def save_appointment(
        self,
        email: str,
        *,
        appointment_id: Optional[str] = None,
        title: str = "",
        start: Any = None,
        end: Any = None,
        type: Optional[str] = None,
        medium: Optional[str] = None,
        lieu: Optional[str] = None,
        duration: Optional[int] = None,
        status: str = STATUS_PENDING,
        description: str = "",
    ) -> Optional[Dict[str, Any]]:
        """Enregistre (ou met à jour) un rendez-vous dans Firestore."""
        email = normalize_email(email)
        if not is_valid_email(email):
            logger.warning("Rendez-vous sans email valide, ignoré: %r", email)
            return None

        details = parse_description(description)
        patient = self.upsert_patient(
            email,
            first_name=details.get("firstName"),
            last_name=details.get("lastName"),
            phone=details.get("phone"),
        )
        patient_id = patient["id"]

        appt_id = appointment_id or hashlib.sha1(
            f"{email}|{start}|{title}".encode("utf-8")
        ).hexdigest()[:20]

        start_iso = _parse_calendar_datetime(start)
        end_iso = _parse_calendar_datetime(end)

        payload: Dict[str, Any] = {
            "calendarEventId": appointment_id,
            "title": title,
            "start": start_iso,
            "end": end_iso,
            "type": type or details.get("type") or "",
            "medium": medium or details.get("medium") or "",
            "lieu": lieu or details.get("lieu") or "",
            "duration": duration
            or parse_duration_minutes(details.get("duration", ""))
            or "",
            "status": status,
            "updatedAt": _now_iso(),
        }

        ref = self._appointment_ref(patient_id, appt_id)
        snapshot = ref.get()
        if not snapshot.exists:
            payload["createdAt"] = _now_iso()
        ref.set(payload, merge=True)

        return {"id": appt_id, "patientId": patient_id, **payload}

    def set_appointment_status(
        self, email: str, calendar_event_id: str, status: str
    ) -> bool:
        """Met à jour le statut d'un rendez-vous (confirmé / annulé)."""
        email = normalize_email(email)
        if not is_valid_email(email) or not calendar_event_id:
            return False
        patient_id = patient_doc_id(email)
        appt_ref = self._appointment_ref(patient_id, calendar_event_id)
        snapshot = appt_ref.get()
        if not snapshot.exists:
            logger.info(
                "Aucun rendez-vous Firestore pour %s / %s", email, calendar_event_id
            )
            return False
        appt_ref.set(
            {"status": status, "updatedAt": _now_iso()}, merge=True
        )
        return True

    def list_appointments(self, patient_id: str) -> List[Dict[str, Any]]:
        """Liste les rendez-vous d'un patient, du plus récent au plus ancien."""
        appointments: List[Dict[str, Any]] = []
        try:
            query = (
                self._patients_ref()
                .document(patient_id)
                .collection("appointments")
            )
            for doc in query.stream():
                data = doc.to_dict() or {}
                appointments.append({"id": doc.id, **data})
        except Exception as exc:  # pragma: no cover
            logger.error("Lecture des rendez-vous impossible: %s", exc)
            return []

        appointments.sort(key=lambda item: item.get("start") or "", reverse=True)
        return appointments

    def patient_space(self, patient: Dict[str, Any]) -> Dict[str, Any]:
        """Construit la charge utile renvoyée au client (profil + rendez-vous).

        Seules les recommandations de lecture sont visibles du patient : les
        notes et les prompts restent dans l'espace admin.
        """
        patient_id = patient.get("id", "")
        return {
            "patient": {
                "id": patient_id,
                "email": patient.get("email", ""),
                "firstName": patient.get("firstName", ""),
                "lastName": patient.get("lastName", ""),
                "phone": patient.get("phone", ""),
                "createdAt": patient.get("createdAt"),
            },
            "appointments": self.list_appointments(patient_id),
            "recommendations": self.list_recommendations(patient_id),
        }


store = FirebaseStore()


__all__ = [
    "FirebaseStore",
    "FirebaseUnavailable",
    "InvalidToken",
    "PatientAlreadyLinked",
    "STATUS_CANCELLED",
    "STATUS_CANCEL_REQUESTED",
    "STATUS_CONFIRMED",
    "STATUS_PENDING",
    "is_valid_email",
    "normalize_email",
    "parse_description",
    "parse_duration_minutes",
    "patient_doc_id",
    "store",
]
