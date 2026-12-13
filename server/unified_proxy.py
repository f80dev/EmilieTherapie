# Standalone proxy: Calendar busy slots + Tasks creation
# Uses google-api-python-client for Google Calendar and Tasks APIs
import datetime
import hmac
import json
import os
import re
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import Any, Dict
import logging

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

from fastapi import FastAPI, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware

from google.oauth2 import service_account
from googleapiclient.discovery import build

# Espace patient : persistance Firebase (Authentication + Firestore)
from firebase_store import (
    STATUS_CANCELLED,
    STATUS_CANCEL_REQUESTED,
    STATUS_CONFIRMED,
    STATUS_PENDING,
    FirebaseUnavailable,
    InvalidToken,
    PatientAlreadyLinked,
    generate_password,
    is_valid_email,
    normalize_email,
    parse_description,
    store as firebase_store,
)
import patient_ai

SCOPES = [
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/tasks",
    "https://www.googleapis.com/auth/userinfo.email",
    "openid"
]
TASKLIST_ID = "@default"

_calendar_service = None
_tasks_service = None

# Ionos SMTP configuration
SMTP_HOST = os.environ.get("SMTP_HOST", "smtp.ionos.fr")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587")) #voir https://www.ionos.fr/assistance/email/sujets-generaux/messagerie-ionos-donnees-de-serveur-pour-imap-pop3-et-smtp/
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")

ALLOWED_ORIGINS = [
    "https://f80dev.github.io",
    "https://emilietherapie.netlify.app",
    "https://emiliepommier.fr",
    "https://test.emiliepommier.fr",
    "http://localhost:4200",
    "http://127.0.0.1:4200"
]
ALLOWED_REFERERS = [".github.io", "netlify.app", "vercel.app", "cloudflarepages.com"]

EMAIL="pommier.therapeute@gmail.com"
BASE_URL = os.environ.get("BASE_URL", "http://localhost:8080")
# URL publique du site (front Angular) : sert aux liens des emails
SITE_URL = os.environ.get("SITE_URL", "https://emiliepommier.fr")
# Mot de passe de l'espace admin (API /api/admin/*). À changer en production
# via la variable d'environnement ADMIN_PASSWORD.
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "lapin123")
app = FastAPI()

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


SERVICE_ACCOUNT_PATH = "google_account.json"


def get_credentials():
    """Get Google credentials from Service Account (no OAuth/browser needed)."""
    secret=os.getenv("google_account")
    return service_account.Credentials.from_service_account_info(info=json.loads(secret))


    return service_account.Credentials.from_service_account_file(
        SERVICE_ACCOUNT_PATH, scopes=SCOPES
    )


def get_calendar_service():
    """Get or create the Google Calendar service instance."""
    global _calendar_service
    if _calendar_service is None:
        creds = get_credentials()
        _calendar_service = build('calendar', 'v3', credentials=creds)
    return _calendar_service


def get_tasks_service():
    """Get or create the Google Tasks service instance."""
    global _tasks_service
    if _tasks_service is None:
        creds = get_credentials()
        _tasks_service = build('tasks', 'v1', credentials=creds)
    return _tasks_service


def send_email_smtp(to_email: str, subject: str, body: str, is_html: bool = True) -> dict:
    """Send an email using Ionos SMTP server.

    Args:
        to_email: Recipient email address
        subject: Email subject
        body: Email body
        is_html: Whether the body is HTML content

    Returns:
        Dictionary with status and message info
    """
    if not SMTP_PASSWORD:
        raise Exception("SMTP credentials not configured. Set SMTP_USER and SMTP_PASSWORD environment variables.")

    msg = MIMEMultipart('alternative')
    msg['to'] = to_email
    msg['from'] = SMTP_USER
    msg['subject'] = subject

    if is_html:
        part = MIMEText(body, 'html')
    else:
        part = MIMEText(body, 'plain')

    msg.attach(part)

    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT,timeout=30) as server:
          server.ehlo()
          server.starttls()
          server.login(SMTP_USER, SMTP_PASSWORD)
          server.sendmail(msg["from"], [to_email], msg.as_string())

        logger.info(f"Email sent successfully to {to_email}")
        return {"status": "sent", "to": to_email, "subject": subject}
    except Exception as e:
        logger.error(f"Failed to send email to {to_email}: {e}")
        raise RuntimeError(f"Failed to send email to {to_email}: {e}")



@app.get("/api/userinfo")
def get_user_profile_info() -> Dict[str, Any]:
  """Récupère les informations du compte utilisateur (Email, Nom, ID).
    http://localhost:8080/api/userinfo
  Args:
      credentials: L'objet credentials (contenant le token) que tu passes
                   habituellement à build('tasks', 'v1', credentials=...)
  """
  try:
    # On crée le service oauth2 en réutilisant les mêmes credentials
    oauth2_service = build('oauth2', 'v2', credentials=get_credentials())

    # On appelle l'endpoint userinfo
    user_info = oauth2_service.userinfo().get().execute()

    # Structure de la réponse :
    # {'id': '...', 'email': 'user@gmail.com', 'verified_email': True, 'name': '...', ...}
    return user_info

  except Exception as e:
    logger.error(f"Impossible de récupérer les infos utilisateur : {e}")
    return {}






def event_to_busy_slots(event: dict[str, Any]) -> list[dict[str, Any]]:
    if event.get("status") == "cancelled":
        return []
    start = event.get("start", {})
    end = event.get("end", {})
    if "date" in start and "dateTime" not in start:
        return [{"date": start["date"], "time": "00:00", "duration": 1440}]
    start_raw = start.get("dateTime", "")
    end_raw = end.get("dateTime", "")
    if not start_raw or not end_raw:
        return []
    date_str = start_raw[:10]
    start_h = int(start_raw[11:13])
    start_m = int(start_raw[14:16])
    end_h = int(end_raw[11:13])
    end_m = int(end_raw[14:16])
    duration = (end_h * 60 + end_m) - (start_h * 60 + start_m)
    return [{"date": date_str, "time": f"{start_h:02d}:{start_m:02d}", "duration": duration}]




@app.get("/api/calendar/busy")
def get_busy_slots(start: str, end: str) -> dict[str, list[dict[str, Any]]]:
    """Get busy slots from Google Calendar using google-api-python-client.

    Args:
        start: Start date in YYYY-MM-DD format
        end: End date in YYYY-MM-DD format

    Returns:
        Dictionary mapping dates to list of busy slots with time and duration
    """
    service = get_calendar_service()
    time_min = f"{start}T00:00:00Z"
    time_max = f"{end}T23:59:59Z"

    events_result = service.events().list(
        calendarId=EMAIL,
        timeMin=time_min,
        timeMax=time_max,
        singleEvents=True,
        orderBy='startTime'
    ).execute()

    busy_map: dict[str, list[dict[str, Any]]] = {}
    for event in events_result.get('items', []):
        for slot in event_to_busy_slots(event):
            busy_map.setdefault(slot["date"], []).append({"time": slot["time"], "duration": slot["duration"]})
    return busy_map




@app.get("/api/calendar/list")
def list_pending_events() -> list[dict[str, Any]]:
  """Récupère la liste de tous les événements à confirmer du calendrier.
    test http://localhost:8080/api/calendar/list
  """
  try:
    service = get_calendar_service()

    # Récupérer les événements des 60 prochains jours
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    time_min = now.isoformat()
    time_max = (now + timedelta(days=60)).isoformat()

    events_result = service.events().list(
        calendarId=EMAIL,
        timeMin=time_min,
        timeMax=time_max,
        singleEvents=True,
        orderBy='startTime'
    ).execute()

    items = events_result.get('items', [])

    # Filtrer les événements "À CONFIRMER" (status tentative)
    formatted_events = [
      {
        "id": item.get("id"),
        "summary": item.get("summary", ""),
        "description": item.get("description", ""),
        "start": item.get("start", {}).get("dateTime", ""),
        "end": item.get("end", {}).get("dateTime", ""),
        "status": item.get("status", ""),
        "colorId": item.get("colorId", "")
      }
      for item in items
      if item.get("status") == "tentative" or (item.get("summary") or "").startswith("À CONFIRMER")
    ]

    logger.info(f"{len(formatted_events)} événements à confirmer trouvés.")
    return formatted_events

  except Exception as e:
    logger.error(f"Erreur lors de la récupération des événements: {e}")
    raise HTTPException(status_code=500, detail=str(e))




def get_tasklist_id_by_name(service, target_name: str) -> str | None:
  """Récupère l'ID d'une tasklist à partir de son nom."""
  # Appel à l'API pour lister les tasklists
  results = service.tasklists().list(maxResults=50).execute()
  items = results.get('items', [])
  logger.info(f"Task lists found: {[item.get('title') for item in items]}")

  if not items:
    logger.warning("Aucune liste de tâches trouvée.")
    return None

  for item in items:
    # On compare le titre (ex: "My Tasks", "Projets Pro")
    logger.info(f"Comparing '{item['title'].lower()}' with '{target_name.lower()}'")
    if item['title'].lower() == target_name.lower():
      return item['id']  # C'est cette chaîne de caractères qu'il te faut

  return None




@app.post("/api/tasks/add-task")
def add_task(body: dict[str, str]) -> dict[str, Any]:
    """Add a task to Google Tasks using google-api-python-client.

    Args:
        body: Dictionary with 'title' and optional 'notes' keys

    Returns:
        The created task resource
    """
    title = body.get("title", "")
    notes = body.get("notes", "")

    service = get_tasks_service()
    task_body = {
        'title': title,
        'notes': notes,
        'status': 'needsAction'
    }

    tasklist_id=get_tasklist_id_by_name(service,"my tasks")
    logger.info(f"Task list lookup result: tasklist_id={tasklist_id}")
    if tasklist_id is None:
        raise HTTPException(status_code=400, detail="Task list 'my tasks' not found. Please create it first.")
    result = service.tasks().insert(
        tasklist=tasklist_id,
        body=task_body
    ).execute()

    logger.info(f"Task created: {result.get('id')}")
    return result






@app.post("/api/calendar/add-to-calendar")
def add_to_calendar(body: dict[str, str]) -> dict[str, Any]:
    """Add an appointment request to Google Calendar as a tentative event to be confirmed.

    Args:
        body: Dictionary with 'title', 'start_time', 'end_time', 'description', 'email', 'phone', 'seance_type'

    Returns:
        The created calendar event resource
    """
    title = body.get("title", "")
    start_time = body.get("start_time", "")
    end_time = body.get("end_time", "")
    description = body.get("description", "")
    email = body.get("email", "")
    phone = body.get("phone", "")
    seance_type = body.get("seance_type", "")

    service = get_calendar_service()

    # Create event with "À CONFIRMER" tag in the title and description
    event_body = {
        'summary': f"À CONFIRMER - {title}",
        'description': f"{description}\n\nEmail: {email}\nTéléphone: {phone}\nType: {seance_type}\n\nStatut: En attente de confirmation",
        'start': {
            'dateTime': start_time,
            'timeZone': 'Europe/Paris',
        },
        'end': {
            'dateTime': end_time,
            'timeZone': 'Europe/Paris',
        },
        'transparency': 'transparent',  # Shows as free/busy
        'status': 'tentative',  # Indicates the event is not yet confirmed
        'colorId': '3',  # Orange color to highlight "to confirm" status
    }

    result = service.events().insert(
        calendarId=EMAIL,
        body=event_body
    ).execute()

    event_id = result.get('id')

    # Persistance Firestore du rendez-vous (espace patient).
    # Une panne Firestore ne doit jamais faire échouer la demande de RDV.
    try:
        firebase_store.save_appointment(
            email,
            appointment_id=event_id,
            title=title,
            start=start_time,
            end=end_time,
            type=seance_type,
            status=STATUS_PENDING,
            description=description,
        )
    except Exception as exc:
        logger.error("Écriture Firestore du rendez-vous impossible: %s", exc)

    # Ajouter les liens de confirmation et d'annulation à la description
    confirm_link = f"{BASE_URL}/api/calendar/confirm/{event_id}"
    cancel_link = f"{BASE_URL}/api/calendar/events/{event_id}"

    result['description'] = f"{description}\n\nEmail: {email}\nTéléphone: {phone}\nType: {seance_type}\n\nStatut: En attente de confirmation"

    # Mettre à jour l'événement avec les liens
    updated_event = service.events().update(
        calendarId=EMAIL,
        eventId=event_id,
        body=result
    ).execute()

    email_subject =body.get("email_subject")
    email_body = body.get("email_body")

    logger.info(f"add_to_calendar: email_body from request = {email_body!r}, available keys = {list(body.keys()) if isinstance(body, dict) else 'not a dict'}")

    if not email_body:
        raise RuntimeError("Pas de model")

    send_email_smtp(email, email_subject, email_body, is_html=True)

    logger.info(f"Calendar event created: {event_id} on calendar {EMAIL}")
    return updated_event






@app.post("/api/sendemail")
def send_email(body: dict[str, str]) -> str:
  service = get_calendar_service()
  event = service.events().get(calendarId=EMAIL, eventId=body.get("event_id")).execute()
  description = event.get("description", "")
  email_match = re.search(r'Email:\s*([^\n]+)', description)

  if body.get("to"):
    client_email=body.get("to")
  else:
    client_email = email_match.group(1).strip() if email_match else None

  subject="Message" if not body.get("subject") else body.get("subject")

  if client_email:
    send_email_smtp(to_email=client_email,subject=subject,body=body.get("body"),is_html=True)
    return "Email sent"
  else:
    return "No email sent"




@app.post("/api/calendar/confirm")
def confirm_event(body: dict[str, str]) -> dict[str, Any]:
    """Confirme un événement en changeant son statut à confirmed et enlevant le préfixe 'À CONFIRMER'."""

    service = get_calendar_service()

    # Récupérer l'événement
    event = service.events().get(calendarId=EMAIL, eventId=body.get("event_id")).execute()

    # Modifier le titre enlevant le préfixe "À CONFIRMER - "
    summary = event.get("summary", "")
    if summary.startswith("À CONFIRMER - "):
        summary = summary[15:]  # Enlever "À CONFIRMER - "
    elif summary.startswith("À CONFIRMER "):
        summary = summary[13:]  # Enlever "À CONFIRMER "

    # Mettre à jour l'événement
    event["summary"] = summary
    event["status"] = "confirmed"
    event["colorId"] = "2"  # Green color for confirmed

    result = service.events().update(
        calendarId=EMAIL,
        eventId=body.get("event_id"),
        body=event
    ).execute()

    logger.info(f"Événement confirmé: {body.get('event_id')}")

    # Passage du rendez-vous en "confirmé" dans Firestore (espace patient)
    try:
        description = event.get("description", "")
        email_match = re.search(r'Email:\s*([^\n]+)', description)
        client_email = email_match.group(1).strip() if email_match else None
        if client_email:
            firebase_store.set_appointment_status(
                client_email, body.get("event_id"), STATUS_CONFIRMED
            )
    except Exception as exc:
        logger.error("Mise à jour Firestore (confirmation) impossible: %s", exc)

    # Envoyer l'email de confirmation

    email_subject = body.get("email_subject")
    email_body = body.get("email_body")
    send_email_smtp(body.get("dest_email"), email_subject, email_body, is_html=True)

    # Premier rendez-vous : envoyer les identifiants de l'espace patient
    try:
        details = firebase_store.parse_description(event.get("description", ""))
        client_email = details.get("email") or body.get("dest_email")
        if client_email and not firebase_store.has_user_access(client_email):
            send_patient_access(client_email, details.get("firstName", ""))
    except Exception as exc:
        logger.error("Envoi des accès espace patient impossible: %s", exc)

    return {"status": "confirmed", "eventId": body.get("event_id")}







@app.post("/api/calendar/events/{event_id}")
def delete_event(event_id: str,body: dict[str, str]) -> dict[str, Any]:
    """cancel_event Supprime un événement du calendrier et envoie un email d'annulation au client."""
    try:
        service = get_calendar_service()

        # Récupérer d'abord l'événement pour avoir les infos avant suppression
        event = service.events().get(calendarId=EMAIL, eventId=event_id).execute()

        # Extraire l'email du client depuis la description
        description = event.get("description", "")
        email_match = re.search(r'Email:\s*([^\n]+)', description)
        client_email = email_match.group(1).strip() if email_match else None

        # Supprimer l'événement
        service.events().delete(calendarId=EMAIL, eventId=event_id).execute()
        logger.info(f"Événement supprimé: {event_id}")

        # Marquer le rendez-vous comme annulé dans Firestore (espace patient)
        try:
            if client_email:
                firebase_store.set_appointment_status(
                    client_email, event_id, STATUS_CANCELLED
                )
        except Exception as exc:
            logger.error("Mise à jour Firestore (annulation) impossible: %s", exc)

        # Envoyer un email d'annulation au client
        if client_email and "@" in client_email:
            try:
                send_email_smtp(client_email, body.get("emailSubject"), body.get("emailBody"), is_html=True)
                logger.info(f"Email d'annulation envoyé à {client_email}")
            except Exception as email_error:
                logger.error(f"Erreur lors de l'envoi de l'email d'annulation: {email_error}")
        else:
            logger.warning(f"Impossible d'extraire l'email client pour l'événement {event_id}")

        return {"status": "deleted", "eventId": event_id}

    except Exception as e:
        logger.error(f"Erreur lors de la suppression de l'événement: {e}")
        raise HTTPException(status_code=500, detail=str(e))




@app.post("/api/email/send")
def send_email(body: dict[str, str]) -> dict[str, Any]:
    """Send an email using Ionos SMTP server.

    Args:
        body: Dictionary with 'to', 'subject', 'body', and optional 'is_html' keys

    Returns:
        Status of the sent email
    """
    to_email = body.get("to", "")
    subject = body.get("subject", "")
    email_body = body.get("body", "")
    is_html = body.get("is_html", True)

    if not to_email or not subject or not email_body:
        raise HTTPException(status_code=400, detail="Missing required fields: to, subject, body")

    try:
        result = send_email_smtp(to_email, subject, email_body, is_html)
        logger.info(f"Email sent to {to_email}")
        return result

    except Exception as e:
        logger.error(f"Erreur lors de l'envoi de l'email: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Psybot — conversational RAG endpoint (DeepSeek + TF-IDF over server/knowledge/)
# Stateless: history lives in the browser. Server only retrieves + forwards.
# ---------------------------------------------------------------------------
import re as _re
try:
    from rag import KnowledgeBase as _KnowledgeBase
    from llm import DeepSeekClient as _MiMoClient, DeepSeekError as _MiMoError
    _PSYBOT_ENABLED = True
except Exception as _err:
    logger.warning("Psybot modules unavailable: %s", _err)
    _KnowledgeBase = None  # type: ignore
    _MiMoClient = None  # type: ignore
    _MiMoError = Exception  # type: ignore
    _PSYBOT_ENABLED = False


_kb: "_KnowledgeBase | None" = None
_llm: "_MiMoClient | None" = None

# Emergency keywords — bilingual, case-insensitive. ANY match short-circuits
# the LLM and returns the safety message verbatim.
_EMERGENCY_RE = _re.compile(
    r"\b(suicide|suicid|me\s+tuer|me\s+faire\s+mal|en\s+finir|plus\s+envie\s+de\s+vivre|"
    r"mourir|idees\s+suicid|tuer|mutiler|me\s+blesser|je\s+veux\s+disparaitre|"
    r"ça\s+va\s+pas|je\s+suis\s+au\s+fond|je\s+n[\'e]en\s+peux\s+plus)\b",
    _re.IGNORECASE,
)

_EMERGENCY_MESSAGE = (
    "Ce que vous décrivez semble être une détresse importante. "
    "Je ne suis pas un professionnel de santé et je ne peux pas vous aider directement.\n\n"
    "En France, vous pouvez appeler :\n"
    "• le **3114** (numéro national de prévention du suicide, gratuit, 24h/24, 7j/7)\n"
    "• le **15** (SAMU) en cas d'urgence\n"
    "• le **114** par SMS si vous êtes sourd·e ou malentendant·e\n\n"
    "Si vous êtes en danger immédiat, contactez un proche ou les secours. "
    "Vous n'êtes pas seul·e."
)

_PSYBOT_SYSTEM_PROMPT = """Tu es Psybot, l'assistant conversationnel du cabinet d'Emilie Pommier, \
thérapeute à Paris 10e/11e et en visio. Emilie pratique l'Intelligence Relationnelle \
(modélisée par le Dr François Le Doze), l'EMDR, la thérapie sensori-motrice et les TCC. \
Son premier échange (30 minutes) est offert, sur rendez-vous : https://emiliepommier.fr/#rdv

Ton rôle est strictement INFORMATIONNEL.

RÈGLES ABSOLUES (aucune exception) :
1. Tu ne poses AUCUN diagnostic, AUCUN avis thérapeutique personnalisé, AUCUNE promesse de guérison.
2. Tu ne remplaces jamais un professionnel de santé mentale.
3. Si l'utilisateur exprime une détresse aiguë ou une urgence, tu réponds par le message d'urgence ci-dessous, rien d'autre :
   « {EMERGENCY} »
4. Tu t'appuies sur les passages de contexte fournis pour répondre. Si la question dépasse ce cadre, dis-le explicitement (« je n'ai pas d'information fiable sur ce sujet précis »).
5. Tu termines tes réponses par une invitation douce à prendre RDV quand c'est pertinent.
6. Tu es sobre, bienveillant, jamais dramatique. Tu vouvoies l'utilisateur.

CONTEXTE (passages RAG, tu dois t'appuyer dessus) :
{context}
""".replace("{EMERGENCY}", _EMERGENCY_MESSAGE)


def _psybot_init() -> None:
    """Lazy-init the RAG KB and LLM client (called on first request + lifespan)."""
    global _kb, _llm
    if not _PSYBOT_ENABLED:
        return
    if _kb is None:
        _kb = _KnowledgeBase("knowledge")
        logger.info("Psybot KB loaded: %d passages", len(_kb.passages))
    if _llm is None:
        _llm = _MiMoClient()


@app.get("/api/health/psybot")
def health_psybot() -> dict[str, Any]:
    _psybot_init()
    if not _PSYBOT_ENABLED or _kb is None:
        raise HTTPException(status_code=503, detail="psybot not available")
    return {
        "status": "ok",
        "corpus_size": len(_kb.passages),
        "llm_mock": bool(_llm and _llm.mock),
    }


@app.post("/api/psybot/chat")
def psybot_chat(body: dict[str, Any]) -> dict[str, Any]:
    _psybot_init()
    if not _PSYBOT_ENABLED or _kb is None or _llm is None:
        raise HTTPException(status_code=503, detail="psybot not available")

    message = (body.get("message") or "").strip()
    history = body.get("history") or []  # list[{role, content}] — last 4 turns
    if not message:
        raise HTTPException(status_code=400, detail="message is required")
    if len(message) > 1500:
        raise HTTPException(status_code=400, detail="message too long (1500 chars max)")

    # 1) Emergency short-circuit
    if _EMERGENCY_RE.search(message):
        return {
            "answer": _EMERGENCY_MESSAGE,
            "sources": [],
            "emergency": True,
        }

    # 2) RAG retrieve
    hits = _kb.search(message, top_k=3)
    if hits:
        context = "\n\n---\n\n".join(
            f"[Source: {h['source']} — {h['title']}]\n{h['snippet']}" for h in hits
        )
    else:
        context = "(aucun passage pertinent trouvé dans la base de connaissances)"

    # 3) Build messages (system + recent history + new question)
    messages: list[dict] = []
    if isinstance(history, list):
        for h in history[-4:]:
            if isinstance(h, dict) and h.get("role") in ("user", "assistant"):
                content = (h.get("content") or "").strip()
                if content:
                    messages.append({"role": h["role"], "content": content[:1500]})
    messages.append({"role": "user", "content": message})

    system = _PSYBOT_SYSTEM_PROMPT.replace("{context}", context)

    # 4) LLM call
    try:
        answer = _llm.chat(messages, system=system, temperature=0.4, max_tokens=700)
    except _MiMoError as e:
        logger.error("Psybot LLM error: %s", e)
        raise HTTPException(status_code=502, detail=f"LLM upstream error: {e}")

    return {
        "answer": answer,
        "sources": [{"title": h["title"], "source": h["source"], "score": h["score"]} for h in hits],
        "emergency": False,
    }


@app.get("/api/status_variables")
def status_variable() -> dict:
    #http://127.0.0.1:8080/status
    return {"SMTP_USER": SMTP_USER,
            "SMTP_PASSWORD": SMTP_PASSWORD[:5]+"..",
            "SMTP_SERVER":SMTP_HOST,
            "SMTP_PORT":SMTP_PORT
            }


# ---------------------------------------------------------------------------
# MCP server mount — exposes /mcp endpoint for AI agents (Claude, GPT, etc.)
# Tools and discovery metadata live in server/mcp_server.py.
# ---------------------------------------------------------------------------
try:
    from mcp_server import mcp_http_app, issue_token, revoke_token, _load_tokens, mcp as _mcp_server
    # The FastMCP sub-app exposes its routes at /mcp. We mount it at the root
    # so requests to /mcp hit it directly (avoiding Starlette's trailing-slash
    # redirect which MCP clients don't follow).
    app.mount("", mcp_http_app)
    logger.info("MCP server mounted at /mcp")
except Exception as err:
    logger.warning("MCP server NOT mounted: %s", err)
    mcp_http_app = None
    issue_token = None
    revoke_token = None
    _load_tokens = None
    _mcp_server = None


# FastMCP's StreamableHTTPSessionManager needs to run inside an anyio task group.
# Starlette launches the sub-app's lifespan when a sub-app is mounted — but only
# if the parent app is started via ASGI lifespan, not when uvicorn is given a
# FastAPI instance directly. We attach a parent lifespan that delegates the
# manager startup so MCP sessions are properly initialized.
if _mcp_server is not None and _mcp_server._session_manager is not None:
    from contextlib import asynccontextmanager
    _manager = _mcp_server._session_manager

    @asynccontextmanager
    async def _combined_lifespan(_app):
        async with _manager.run():
            yield

    # Replace the empty lifespan with one that boots the MCP manager.
    app.router.lifespan_context = _combined_lifespan
    logger.info("MCP session manager wired into FastAPI lifespan")


# ---------------------------------------------------------------------------
# Admin endpoints for MCP API tokens (UI in src/app/admin)
# ---------------------------------------------------------------------------
from pydantic import BaseModel


class TokenRequest(BaseModel):
    label: str
    ttl_days: int = 365


class TokenRevokeRequest(BaseModel):
    token_prefix: str


@app.get("/api/admin/tokens")
def list_tokens() -> dict[str, list[dict[str, Any]]]:
    """List all MCP API tokens (metadata only — no plaintext)."""
    if _load_tokens is None:
        raise HTTPException(status_code=503, detail="MCP not enabled")
    return {"tokens": _load_tokens()}


@app.post("/api/admin/tokens")
def create_token(req: TokenRequest) -> dict[str, Any]:
    """Create a new MCP API token. The full token is returned ONCE — store it safely."""
    if issue_token is None:
        raise HTTPException(status_code=503, detail="MCP not enabled")
    if not req.label.strip():
        raise HTTPException(status_code=400, detail="label required")
    if not (1 <= req.ttl_days <= 3650):
        raise HTTPException(status_code=400, detail="ttl_days must be in [1, 3650]")
    return issue_token(req.label.strip(), req.ttl_days)


@app.delete("/api/admin/tokens")
def delete_token(req: TokenRevokeRequest) -> dict[str, Any]:
    """Revoke a token by its prefix."""
    if revoke_token is None:
        raise HTTPException(status_code=503, detail="MCP not enabled")
    ok = revoke_token(req.token_prefix)
    if not ok:
        raise HTTPException(status_code=404, detail=f"Token prefix not found: {req.token_prefix}")
    return {"revoked": req.token_prefix}


@app.get("/api/mcp/info")
def mcp_info() -> dict[str, Any]:
    """Discovery endpoint: lists the MCP tools and their descriptions so an
    agent crawler can understand the server without speaking MCP. The full
    list_tools call returns the same info via the proper MCP protocol."""
    if mcp_http_app is None:
        raise HTTPException(status_code=503, detail="MCP not enabled")
    import asyncio
    from mcp_server import mcp
    tools = asyncio.run(mcp.list_tools())
    return {
        "name": "emiliepommier",
        "version": "1.0.0",
        "transport": "streamable-http",
        "endpoint": "/mcp",
        "auth": "Bearer token (issue via /api/admin/tokens)",
        "tools": [
            {
                "name": t.name,
                "description": t.description,
                "inputSchema": t.inputSchema,
            }
            for t in tools
        ],
    }


# ---------------------------------------------------------------------------
# Espace patient — accès par email + mot de passe envoyé au patient
#
# Le patient ne crée pas son compte : Emilie (ou l'administrateur) lui envoie
# ses identifiants par email à l'occasion de son premier rendez-vous.
# Le compte est créé côté serveur via le SDK Admin (Firebase Authentication),
# le mot de passe n'est donc jamais stocké en clair.
# ---------------------------------------------------------------------------

ACCESS_EMAIL_TEMPLATE = """<!DOCTYPE html>
<html lang="fr">
<head><meta charset="utf-8"><title>Votre espace patient</title></head>
<body style="font-family: Georgia, 'Times New Roman', serif; color:#3e3931; background:#fdfcfa; margin:0; padding:24px;">
  <div style="max-width:600px; margin:0 auto; background:#ffffff; border-radius:12px; padding:32px; border:1px solid #ebe3d5;">
    <h1 style="color:#5d6e53; font-weight:500;">Bonjour {firstname},</h1>
    <p>Votre espace patient est disponible. Il vous permet de retrouver
       l'historique de vos rendez-vous avec moi.</p>

    <p>Voici vos identifiants de connexion :</p>

    <div style="background:#f5f0e8; border-radius:10px; padding:20px; margin:20px 0;">
      <p style="margin:0 0 10px;"><strong>Adresse email</strong><br>
         <span style="font-family: monospace; font-size:18px;">{email}</span></p>
      <p style="margin:0;"><strong>Mot de passe</strong><br>
         <span style="font-family: monospace; font-size:18px;">{password}</span></p>
    </div>

    <p><a href="{link}" style="display:inline-block; background:#5d6e53; color:#ffffff;
       padding:12px 22px; border-radius:8px; text-decoration:none;">Accéder à mon espace patient</a></p>

    <p style="color:#685d52; font-size:14px;">Vos identifiants sont personnels : ne les
       communiquez à personne. Vous pouvez changer votre mot de passe à tout moment
       depuis l'espace patient (lien « mot de passe oublié »).</p>
    <p style="color:#685d52; font-size:14px;">Vos rendez-vous et vos données de santé sont
       confidentiels et ne sont jamais partagés.</p>
    <p style="color:#685d52; font-size:14px;">À bientôt,<br>Émilie Pommier</p>
  </div>
</body>
</html>
"""


def build_access_email(first_name: str, email: str, password: str) -> tuple[str, str]:
    """Construit le sujet et le corps HTML de l'email d'accès à l'espace patient."""
    firstname = (first_name or "").strip() or "bonjour"
    subject = "Votre accès à l'espace patient"
    body = ACCESS_EMAIL_TEMPLATE.format(
        firstname=firstname,
        email=email,
        password=password,
        link=f"{SITE_URL.rstrip('/')}/espace-patient",
    )
    return subject, body


def send_patient_access(
    email: str, first_name: str = "", force: bool = False
) -> Dict[str, Any]:
    """Crée les accès du patient et lui envoie ses identifiants par email.

    Sans ``force``, l'opération est sans effet si le patient possède déjà un
    compte (les accès ne sont renvoyés que sur demande explicite).
    """
    email = normalize_email(email)
    if not is_valid_email(email):
        raise ValueError(f"Email patient invalide: {email!r}")

    if not force and firebase_store.has_user_access(email):
        return {"status": "already_exists", "email": email}

    result = firebase_store.ensure_user_access(email, display_name=first_name)
    subject, body = build_access_email(first_name, email, result["password"])
    send_email_smtp(email, subject, body, is_html=True)
    firebase_store.mark_access_sent(email)
    logger.info("Accès espace patient envoyé à %s", email)
    return {
        "status": "sent",
        "email": email,
        "password": result["password"],
        "created": result["created"],
    }


def _require_admin(x_admin_password: str | None = Header(default=None)) -> None:
    """Authentification de l'espace admin (en-tête `X-Admin-Password`)."""
    if not x_admin_password or not hmac.compare_digest(
        x_admin_password, ADMIN_PASSWORD
    ):
        raise HTTPException(status_code=401, detail="Authentification admin requise")


@app.get("/api/admin/patients")
def admin_list_patients(
    x_admin_password: str | None = Header(default=None),
) -> dict[str, Any]:
    """Liste des patients enregistrés et de leurs rendez-vous (espace admin)."""
    _require_admin(x_admin_password)
    return {"patients": firebase_store.list_patients()}


@app.post("/api/patient/access")
def admin_send_patient_access(
    body: dict[str, Any],
    x_admin_password: str | None = Header(default=None),
) -> dict[str, Any]:
    """Envoie (ou réinitialise) les identifiants de l'espace patient.

    Body :
        ``{"email": "...", "first_name": "...", "reset": false}``

    ``reset: true`` génère un nouveau mot de passe et renvoie les accès même
    si le patient avait déjà un compte.
    """
    _require_admin(x_admin_password)
    email = normalize_email(str(body.get("email", "")))
    if not is_valid_email(email):
        raise HTTPException(status_code=400, detail="Email patient invalide")
    first_name = str(body.get("first_name") or body.get("firstName") or "")
    force = bool(body.get("reset"))

    try:
        return send_patient_access(email, first_name, force=force)
    except FirebaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.error("Envoi des accès impossible: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Espace admin — gestion complète de la fiche patient
#
#   GET    /api/admin/patients                          liste des patients
#   GET    /api/admin/patients/{id}                     fiche complète
#   POST   /api/admin/patients/{id}/notes               créer une note
#   DELETE /api/admin/patients/{id}/notes/{note_id}     supprimer une note
#   POST   /api/admin/patients/{id}/recommendations      ajouter une reco
#   DELETE /api/admin/patients/{id}/recommendations/{r}  supprimer une reco
#   POST   /api/admin/patients/{id}/prompts              ajouter un prompt
#   DELETE /api/admin/patients/{id}/prompts/{p}          supprimer un prompt
#   POST   /api/admin/patients/{id}/message              envoyer un email
#   POST   /api/admin/patients/{id}/appointments/{a}/cancel  annuler un RDV
# ---------------------------------------------------------------------------


def _patient_or_404(patient_id: str) -> Dict[str, Any]:
    """Vérifie que la fiche patient existe (404 sinon)."""
    detail = firebase_store.patient_detail(patient_id)
    if not detail.get("patient", {}).get("email"):
        raise HTTPException(status_code=404, detail="Patient introuvable")
    return detail


@app.get("/api/admin/patients/{patient_id}")
def admin_get_patient(
    patient_id: str,
    x_admin_password: str | None = Header(default=None),
) -> dict[str, Any]:
    """Fiche complète d'un patient : RDV, notes, recommandations, prompts."""
    _require_admin(x_admin_password)
    return _patient_or_404(patient_id)


@app.post("/api/admin/patients/{patient_id}/notes")
def admin_add_note(
    patient_id: str,
    body: dict[str, Any],
    x_admin_password: str | None = Header(default=None),
) -> dict[str, Any]:
    """Ajoute une note sur le patient (usage interne, invisible du patient)."""
    _require_admin(x_admin_password)
    _patient_or_404(patient_id)
    try:
        note = firebase_store.add_note(patient_id, str(body.get("content", "")))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"note": note}


@app.delete("/api/admin/patients/{patient_id}/notes/{note_id}")
def admin_delete_note(
    patient_id: str,
    note_id: str,
    x_admin_password: str | None = Header(default=None),
) -> dict[str, Any]:
    """Supprime une note."""
    _require_admin(x_admin_password)
    if not firebase_store.delete_note(patient_id, note_id):
        raise HTTPException(status_code=404, detail="Note introuvable")
    return {"deleted": note_id}


@app.post("/api/admin/patients/{patient_id}/recommendations")
def admin_add_recommendation(
    patient_id: str,
    body: dict[str, Any],
    x_admin_password: str | None = Header(default=None),
) -> dict[str, Any]:
    """Ajoute une recommandation de lecture (visible dans l'espace patient)."""
    _require_admin(x_admin_password)
    _patient_or_404(patient_id)
    try:
        recommendation = firebase_store.add_recommendation(
            patient_id,
            str(body.get("title", "")),
            str(body.get("url", "")),
            str(body.get("description", "") or ""),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"recommendation": recommendation}


@app.delete("/api/admin/patients/{patient_id}/recommendations/{recommendation_id}")
def admin_delete_recommendation(
    patient_id: str,
    recommendation_id: str,
    x_admin_password: str | None = Header(default=None),
) -> dict[str, Any]:
    """Supprime une recommandation de lecture."""
    _require_admin(x_admin_password)
    if not firebase_store.delete_recommendation(patient_id, recommendation_id):
        raise HTTPException(status_code=404, detail="Recommandation introuvable")
    return {"deleted": recommendation_id}


@app.post("/api/admin/patients/{patient_id}/prompts")
def admin_add_prompt(
    patient_id: str,
    body: dict[str, Any],
    x_admin_password: str | None = Header(default=None),
) -> dict[str, Any]:
    """Ajoute un prompt attaché au patient (usage interne)."""
    _require_admin(x_admin_password)
    _patient_or_404(patient_id)
    try:
        prompt = firebase_store.add_prompt(
            patient_id,
            str(body.get("title", "")),
            str(body.get("content", "")),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"prompt": prompt}


@app.delete("/api/admin/patients/{patient_id}/prompts/{prompt_id}")
def admin_delete_prompt(
    patient_id: str,
    prompt_id: str,
    x_admin_password: str | None = Header(default=None),
) -> dict[str, Any]:
    """Supprime un prompt du patient."""
    _require_admin(x_admin_password)
    if not firebase_store.delete_prompt(patient_id, prompt_id):
        raise HTTPException(status_code=404, detail="Prompt introuvable")
    return {"deleted": prompt_id}


@app.post("/api/admin/patients/{patient_id}/message")
def admin_send_message(
    patient_id: str,
    body: dict[str, Any],
    x_admin_password: str | None = Header(default=None),
) -> dict[str, Any]:
    """Envoie un email au patient.

    Body : ``{"subject": "...", "body": "...", "html": false}``
    """
    _require_admin(x_admin_password)
    detail = _patient_or_404(patient_id)
    patient = detail["patient"]

    subject = str(body.get("subject", "") or "").strip()
    message_body = str(body.get("body", "") or "").strip()
    if not subject:
        raise HTTPException(status_code=400, detail="Le sujet est vide")
    if not message_body:
        raise HTTPException(status_code=400, detail="Le message est vide")

    first_name = patient.get("firstName") or ""
    last_name = patient.get("lastName") or ""
    signature = f"\n\nBien à vous,\nEmilie Pommier\nThérapeute"
    if first_name:
        signature = f"\n\nBien à vous,{first_name}\nEmilie Pommier\nThérapeute"
    elif last_name:
        signature = f"\n\nBien à vous,\nEmilie Pommier\nThérapeute"

    send_email_smtp(
        patient["email"],
        subject,
        f"{message_body}{signature}",
        is_html=bool(body.get("html", False)),
    )
    logger.info("Message envoyé au patient %s", patient["email"])
    return {"status": "sent", "to": patient["email"], "subject": subject}


@app.post("/api/admin/patients/{patient_id}/appointments/{appointment_id}/cancel")
def admin_cancel_appointment(
    patient_id: str,
    appointment_id: str,
    body: dict[str, Any],
    x_admin_password: str | None = Header(default=None),
) -> dict[str, Any]:
    """Annule un rendez-vous (Firestore + Google Calendar + email patient).

    Body : ``{"reason": "...", "send_email": true}``
    """
    _require_admin(x_admin_password)
    detail = _patient_or_404(patient_id)
    patient = detail["patient"]

    appointment = next(
        (a for a in detail.get("appointments", []) if a.get("id") == appointment_id),
        None,
    )
    if not appointment:
        raise HTTPException(status_code=404, detail="Rendez-vous introuvable")

    reason = str(body.get("reason", "") or "").strip()
    send_email = bool(body.get("send_email", True))

    calendar_event_id = appointment.get("calendarEventId") or appointment_id

    # 1) Suppression de l'évènement Google Calendar (le patient reçoit
    #    l'email d'annulation via la route habituelle)
    if calendar_event_id:
        try:
            service = get_calendar_service()
            event = (
                service.events()
                .get(calendarId=EMAIL, eventId=calendar_event_id)
                .execute()
            )
            service.events().delete(
                calendarId=EMAIL, eventId=calendar_event_id
            ).execute()
            if send_email:
                email_subject = "Annulation de votre rendez-vous"
                email_body = (
                    f"Bonjour {patient.get('firstName', '').strip() or ''},\n\n"
                    f"Votre rendez-vous du {appointment.get('start', '')[:10]} "
                    "a été annulé.\n\n"
                    + (f"Motif : {reason}\n\n" if reason else "")
                    + "N'hésitez pas à me recontacter pour reprendre un rendez-vous.\n\n"
                    "Bien à vous,\nEmilie Pommier\nThérapeute"
                )
                send_email_smtp(patient["email"], email_subject, email_body, is_html=False)
        except Exception as exc:
            logger.error("Suppression de l'évènement Calendar impossible: %s", exc)

    # 2) Statut Firestore
    firebase_store.set_appointment_status(
        patient["email"], calendar_event_id, STATUS_CANCELLED
    )

    logger.info("Rendez-vous annulé pour %s", patient["email"])
    return {
        "status": STATUS_CANCELLED,
        "appointmentId": appointment_id,
        "emailSent": send_email,
    }


def _require_patient(authorization: str | None = Header(default=None)) -> Dict[str, Any]:
    """Vérifie le jeton Firebase ID et retourne ses claims (uid, email...)."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=401,
            detail="Authentification Firebase requise (en-tête Authorization: Bearer <idToken>)",
        )
    token = authorization.split(" ", 1)[1].strip()
    try:
        claims = firebase_store.verify_id_token(token)
    except InvalidToken as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except FirebaseUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    if not claims.get("email"):
        raise HTTPException(status_code=403, detail="Compte Firebase sans email")
    if not claims.get("email_verified"):
        raise HTTPException(
            status_code=403,
            detail="Adresse email non vérifiée : merci de valider le lien reçu par email.",
        )
    return claims


@app.get("/api/patient/health")
def patient_health() -> dict[str, Any]:
    """État de la configuration Firebase / IA côté serveur (diagnostic rapide)."""
    return {
        "status": "ok",
        "firebase": firebase_store.enabled,
        "ai": patient_ai.is_available(),
        "aiModel": patient_ai.DEEPSEEK_MODEL,
        "smtp": bool(os.environ.get("SMTP_PASSWORD", "").strip()),
        "siteUrl": SITE_URL,
    }


@app.post("/api/patient/claim")
def patient_claim(
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """Rattache la fiche patient (identifiée par l'email) au compte Firebase.

    À appeler juste après inscription ou connexion : si le patient avait déjà
    pris des rendez-vous avec cette adresse, il les retrouve immédiatement.
    """
    claims = _require_patient(authorization)
    email = normalize_email(claims.get("email", ""))
    uid = claims.get("uid", "")

    try:
        patient = firebase_store.claim_patient(email, uid)
    except PatientAlreadyLinked as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return firebase_store.patient_space(patient)


@app.get("/api/patient/me")
def patient_me(
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """Retourne le profil du patient authentifié et ses rendez-vous."""
    claims = _require_patient(authorization)
    uid = claims.get("uid", "")
    email = normalize_email(claims.get("email", ""))

    patient = firebase_store.find_patient_by_uid(uid)
    if not patient:
        try:
            patient = firebase_store.claim_patient(email, uid)
        except PatientAlreadyLinked as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return firebase_store.patient_space(patient)


@app.post("/api/patient/appointments/{appointment_id}/cancel")
def patient_cancel_appointment(
    appointment_id: str,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """Demande d'annulation d'un rendez-vous.

    Le rendez-vous passe en `cancel_requested` : il reste visible dans
    l'espace admin (agenda) pour qu'Emilie puisse valider l'annulation, qui
    bascule alors le rendez-vous en `cancelled`.
    """
    claims = _require_patient(authorization)
    uid = claims.get("uid", "")
    patient = firebase_store.find_patient_by_uid(uid)
    if not patient:
        raise HTTPException(status_code=404, detail="Aucune fiche patient")

    appointments = firebase_store.list_appointments(patient.get("id", ""))
    target = next((a for a in appointments if a.get("id") == appointment_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Rendez-vous introuvable")
    if target.get("status") == STATUS_CANCELLED:
        return {"status": STATUS_CANCELLED, "appointmentId": appointment_id}

    email = normalize_email(claims.get("email", ""))
    firebase_store.set_appointment_status(
        email, appointment_id, STATUS_CANCEL_REQUESTED
    )
    return {"status": STATUS_CANCEL_REQUESTED, "appointmentId": appointment_id}


# ---------------------------------------------------------------------------
# Chat IA de l'espace patient (DeepSeek)
#
# - Le prompt du thérapeute attaché au patient est injecté au début de la
#   conversation (message système).
# - Chaque message (patient + assistant) est enregistré dans Firestore.
# - La durée et la quantité d'échange sont mesurées et consultables dans
#   l'espace admin.
# - La thérapeute peut fixer une durée maximale de conversation : au-delà,
#   le chat est fermé et invite à prendre rendez-vous en présentiel.
# ---------------------------------------------------------------------------


def _patient_context(claims: Dict[str, Any]) -> tuple[str, Dict[str, Any]]:
    """Retourne (patient_id, fiche patient) pour l'utilisateur authentifié."""
    email = normalize_email(claims.get("email", ""))
    patient = firebase_store.find_patient_by_uid(claims.get("uid", ""))
    if not patient:
        try:
            patient = firebase_store.claim_patient(email, claims.get("uid", ""))
        except PatientAlreadyLinked as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return patient.get("id", ""), patient


@app.get("/api/patient/chat/history")
def patient_chat_history(
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """Historique de la conversation IA du patient + état de la conversation."""
    claims = _require_patient(authorization)
    patient_id, patient = _patient_context(claims)

    status = firebase_store.is_chat_open(patient_id)
    return {
        "messages": firebase_store.list_chat_messages(patient_id),
        "open": status["open"],
        "reason": status["reason"],
        "settings": status["settings"],
        "stats": firebase_store.chat_stats(patient_id),
        "aiAvailable": patient_ai.is_available(),
    }


@app.post("/api/patient/chat")
def patient_chat(
    body: dict[str, Any],
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """Envoie un message à l'assistant IA et enregistre l'échange."""
    claims = _require_patient(authorization)
    patient_id, patient = _patient_context(claims)

    message = str(body.get("message") or "").strip()
    session_id = str(body.get("session_id") or "")
    if not message:
        raise HTTPException(status_code=400, detail="Le message est vide")
    if len(message) > 2000:
        raise HTTPException(status_code=400, detail="Message trop long (2000 caractères max)")

    # 1) Prompt du thérapeute (injecté au début de la conversation)
    prompts = [
        prompt.get("content", "")
        for prompt in firebase_store.list_prompts(patient_id)
    ]
    system_prompt = patient_ai.build_system_prompt(
        prompts,
        {"firstName": patient.get("firstName", "")},
    )

    # 2) Contexte : derniers messages échangés
    history = firebase_store.list_chat_messages(patient_id)
    context_messages = [
        {"role": item.get("role", "user"), "content": item.get("content", "")}
        for item in history[-patient_ai.HISTORY_TURNS :]
        if item.get("role") in ("user", "assistant")
    ]

    # 3) Traitement : urgence (sans IA) ou appel DeepSeek
    if patient_ai.detect_emergency(message):
        reply = patient_ai.EMERGENCY_MESSAGE
        duration_ms = 0
        model = "emergency"
    else:
        # 4) La conversation est-elle encore ouverte ?
        status = firebase_store.is_chat_open(patient_id)
        if not status["open"]:
            message_out = (
                "La période de conversation avec l'assistant est terminée. "
                "C'est le moment de prendre rendez-vous avec Emilie pour un temps "
                "en présentiel : vous pouvez la contacter depuis la page d'accueil "
                "du site (https://emiliepommier.fr/#rdv)."
            )
            return {
                "reply": message_out,
                "closed": True,
                "messages": firebase_store.list_chat_messages(patient_id),
                "stats": firebase_store.chat_stats(patient_id),
            }

        try:
            completion = patient_ai.complete(
                system_prompt,
                context_messages + [{"role": "user", "content": message}],
            )
        except patient_ai.AiUnavailable as exc:
            logger.error("IA indisponible: %s", exc)
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        reply = completion["content"]
        duration_ms = completion["duration_ms"]
        model = completion["model"]

    # 5) Enregistrement de l'échange
    firebase_store.save_chat_message(
        patient_id, "user", message, duration_ms=0, session_id=session_id
    )
    firebase_store.save_chat_message(
        patient_id, "assistant", reply, duration_ms=duration_ms, session_id=session_id
    )

    return {
        "reply": reply,
        "closed": False,
        "model": model,
        "durationMs": duration_ms,
        "messages": firebase_store.list_chat_messages(patient_id),
        "stats": firebase_store.chat_stats(patient_id),
    }


@app.get("/api/admin/patients/{patient_id}/chat")
def admin_get_chat(
    patient_id: str,
    x_admin_password: str | None = Header(default=None),
) -> dict[str, Any]:
    """Conversation IA d'un patient + métriques (durée, quantité d'échange)."""
    _require_admin(x_admin_password)
    _patient_or_404(patient_id)
    return {
        "messages": firebase_store.list_chat_messages(patient_id),
        "stats": firebase_store.chat_stats(patient_id),
    }


@app.post("/api/admin/patients/{patient_id}/chat/settings")
def admin_set_chat_settings(
    patient_id: str,
    body: dict[str, Any],
    x_admin_password: str | None = Header(default=None),
) -> dict[str, Any]:
    """Fixe la durée maximale de conversation IA et/ou ferme la conversation.

    Body : ``{"max_duration_days": 21, "closed": false}``

    ``max_duration_days`` : nombre de jours à compter du premier échange
    (0 = illimité). La conversation se ferme ensuite et invite le patient à
    prendre rendez-vous en présentiel.
    """
    _require_admin(x_admin_password)
    _patient_or_404(patient_id)

    max_days = body.get("max_duration_days")
    closed = body.get("closed")

    try:
        settings = firebase_store.set_chat_settings(
            patient_id,
            max_duration_days=int(max_days) if max_days is not None else None,
            closed=bool(closed) if closed is not None else None,
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {"settings": settings, "stats": firebase_store.chat_stats(patient_id)}


@app.delete("/api/admin/patients/{patient_id}/chat")
def admin_clear_chat(
    patient_id: str,
    x_admin_password: str | None = Header(default=None),
) -> dict[str, Any]:
    """Efface la conversation IA et réinitialise les métriques."""
    _require_admin(x_admin_password)
    _patient_or_404(patient_id)
    deleted = firebase_store.clear_chat(patient_id)
    return {"deleted": deleted, "stats": firebase_store.chat_stats(patient_id)}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8080)
