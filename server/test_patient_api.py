"""Tests des endpoints « espace patient » (server/unified_proxy.py).

Firebase et l'envoi d'emails sont simulés : on teste le contrat HTTP
(authentification, code retour, cloisonnement des données).

```bash
cd server
python3 test_patient_api.py
```
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fastapi.testclient import TestClient  # noqa: E402

import firebase_store as fs  # noqa: E402
import unified_proxy as proxy  # noqa: E402

client = TestClient(proxy.app)

SENT_EMAILS: list[dict] = []


def fake_send_email(to_email, subject, body, is_html=True):
    SENT_EMAILS.append(
        {"to": to_email, "subject": subject, "body": body, "is_html": is_html}
    )
    return {"status": "sent", "to": to_email, "subject": subject}


def fake_verify_id_token(token: str):
    if token == "bon-jeton":
        return {
            "uid": "uid-1",
            "email": "jean.dupont@example.com",
            "email_verified": True,
        }
    if token == "jeton-non-verifie":
        return {
            "uid": "uid-2",
            "email": "marie@example.com",
            "email_verified": False,
        }
    raise fs.InvalidToken("jeton invalide")


class FakeStore:
    """Remplace la partie Firestore du store."""

    def __init__(self):
        self.patients = {
            "uid-1": {
                "id": "doc1",
                "email": "jean.dupont@example.com",
                "firstName": "Jean",
                "lastName": "Dupont",
            }
        }
        self.chat_messages_list = []
        self.chat_max_days = None
        self.chat_closed = False

    def verify_id_token(self, token):
        return fake_verify_id_token(token)

    def find_patient_by_uid(self, uid):
        return self.patients.get(uid)

    def claim_patient(self, email, uid):
        if uid == "uid-2":
            raise fs.PatientAlreadyLinked(
                "Cette adresse est déjà rattachée à un autre compte."
            )
        patient = {"id": "doc1", "email": email, "firebaseUid": uid}
        self.patients[uid] = patient
        return patient

    def patient_space(self, patient):
        return {
            "patient": {
                "id": patient.get("id"),
                "email": patient.get("email"),
                "firstName": patient.get("firstName", ""),
                "lastName": patient.get("lastName", ""),
                "phone": patient.get("phone", ""),
            },
            "appointments": [
                {
                    "id": "evt1",
                    "title": "RDV: Jean Dupont",
                    "start": "2026-06-01T08:00:00+00:00",
                    "end": "2026-06-01T09:00:00+00:00",
                    "type": "Individuel",
                    "medium": "distant",
                    "lieu": "En visioconference",
                    "duration": 60,
                    "status": "confirmed",
                }
            ],
            "recommendations": [
                {
                    "id": "reco1",
                    "title": "Un livre",
                    "url": "https://example.com/livre",
                    "description": "Sur le lien",
                }
            ],
        }

    def list_appointments(self, patient_id):
        return self.patient_space({"id": patient_id})["appointments"]
    def set_appointment_status(self, email, event_id, status):
        return True

    def has_user_access(self, email):
        return email == "jean.dupont@example.com"

    def ensure_user_access(self, email, password=None, display_name=None):
        return {"email": email, "password": password or "MotDePasse123", "created": True}

    def mark_access_sent(self, email):
        return None

    def list_patients(self):
        return [
            {
                "id": "doc1",
                "email": "jean.dupont@example.com",
                "firstName": "Jean",
                "lastName": "Dupont",
                "phone": "",
                "accessCreatedAt": None,
                "accessSentAt": None,
                "appointmentCount": 1,
                "upcomingCount": 1,
                "notesCount": 1,
                "recommendationsCount": 1,
                "promptsCount": 1,
                "lastAppointment": {"start": "2026-06-01T08:00:00+00:00"},
            }
        ]

    # -- notes / recommandations / prompts --
    def patient_detail(self, patient_id):
        if patient_id != "doc1":
            return {"patient": {}}
        return {
            "patient": {
                "id": patient_id,
                "email": "jean.dupont@example.com",
                "firstName": "Jean",
                "lastName": "Dupont",
                "phone": "",
            },
            "appointments": self.list_appointments(patient_id),
            "notes": [{"id": "note1", "content": "Note interne", "createdAt": "2026-01-01T10:00:00+00:00"}],
            "recommendations": [
                {
                    "id": "reco1",
                    "title": "Un livre",
                    "url": "https://example.com/livre",
                    "description": "Sur le lien",
                    "createdAt": "2026-01-01T10:00:00+00:00",
                }
            ],
            "prompts": [
                {
                    "id": "prompt1",
                    "title": "Préparation",
                    "content": "Relancer sur le travail deitochondrie.",
                    "createdAt": "2026-01-01T10:00:00+00:00",
                }
            ],
            "chat": {
                "messages": [],
                "stats": self.chat_stats(patient_id),
            },
        }

    def list_prompts(self, patient_id):
        return [
            {
                "id": "prompt1",
                "title": "Préparation",
                "content": "Relancer sur le travail deGrace.",
            }
        ]

    def list_notes(self, patient_id):
        return []

    def list_recommendations(self, patient_id):
        return []

    def add_note(self, patient_id, content):
        if not (content or "").strip():
            raise ValueError("Le contenu de la note est vide")
        return {"id": "note2", "content": content}

    def delete_note(self, patient_id, note_id):
        return note_id == "note1"

    def add_recommendation(self, patient_id, title, url, description=""):
        if not title.strip() or not url.strip():
            raise ValueError("Titre et lien obligatoires")
        return {"id": "reco2", "title": title, "url": url, "description": description}

    def delete_recommendation(self, patient_id, item_id):
        return item_id == "reco1"

    def add_prompt(self, patient_id, title, content):
        if not title.strip() or not content.strip():
            raise ValueError("Titre et contenu obligatoires")
        return {"id": "prompt2", "title": title, "content": content}

    def delete_prompt(self, patient_id, prompt_id):
        return prompt_id == "prompt1"

    # -- chat IA --
    def chat_settings(self, patient_id):
        return {
            "maxDurationDays": self.chat_max_days,
            "deadlineAt": None,
            "closed": self.chat_closed,
            "startedAt": "2026-06-01T08:00:00+00:00",
            "closedAt": None,
        }

    def set_chat_settings(self, patient_id, max_duration_days=None, closed=None):
        if max_duration_days is not None:
            self.chat_max_days = max_duration_days
        if closed is not None:
            self.chat_closed = bool(closed)
        return self.chat_settings(patient_id)

    def is_chat_open(self, patient_id):
        return {
            "open": not self.chat_closed,
            "reason": "closed" if self.chat_closed else None,
            "settings": self.chat_settings(patient_id),
        }

    def save_chat_message(
        self, patient_id, role, content, duration_ms=0, session_id=""
    ):
        message = {
            "id": f"msg{len(self.chat_messages_list) + 1}",
            "role": role,
            "content": content,
            "createdAt": f"2026-06-01T08:0{len(self.chat_messages_list)}:00+00:00",
            "durationMs": duration_ms,
            "sessionId": session_id,
        }
        self.chat_messages_list.append(message)
        return message

    def list_chat_messages(self, patient_id, limit=200):
        return list(self.chat_messages_list)

    def clear_chat(self, patient_id):
        count = len(self.chat_messages_list)
        self.chat_messages_list = []
        return count

    def chat_stats(self, patient_id):
        return {
            "messageCount": len(self.chat_messages_list),
            "userMessageCount": sum(
                1 for m in self.chat_messages_list if m["role"] == "user"
            ),
            "assistantMessageCount": sum(
                1 for m in self.chat_messages_list if m["role"] == "assistant"
            ),
            "exchangeCount": sum(
                1 for m in self.chat_messages_list if m["role"] == "user"
            ),
            "firstMessageAt": "2026-06-01T08:00:00+00:00",
            "lastMessageAt": "2026-06-01T08:05:00+00:00",
            "spanMs": 300000,
            "activeMs": 300000,
            "averageResponseMs": 1200,
            "settings": self.chat_settings(patient_id),
        }


class FakeCalendarService:
    """Faux service Google Calendar (annulation d'un rendez-vous)."""

    def __init__(self):
        self.deleted = []

    def events(self):
        return self

    def get(self, calendarId=None, eventId=None):
        return self

    def execute(self):
        return {
            "id": "evt1",
            "summary": "RDV: Jean Dupont",
            "description": "Email: jean.dupont@example.com\nPrenom: Jean\nNom: Dupont",
        }

    def delete(self, calendarId=None, eventId=None):
        self.deleted.append(eventId)
        return self


def setup():
    proxy.firebase_store = FakeStore()
    proxy.send_email_smtp = fake_send_email
    SENT_EMAILS.clear()


def test_me_requires_token():
    response = client.get("/api/patient/me")
    assert response.status_code == 401, response.text
    print("OK /api/patient/me sans jeton -> 401")


def test_me_rejects_invalid_token():
    response = client.get(
        "/api/patient/me", headers={"Authorization": "Bearer mauvais-jeton"}
    )
    assert response.status_code == 401, response.text
    print("OK /api/patient/me jeton invalide -> 401")


def test_me_requires_verified_email():
    response = client.get(
        "/api/patient/me", headers={"Authorization": "Bearer jeton-non-verifie"}
    )
    assert response.status_code == 403, response.text
    print("OK /api/patient/me email non vérifié -> 403")


def test_me_returns_patient_space():
    response = client.get(
        "/api/patient/me", headers={"Authorization": "Bearer bon-jeton"}
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["patient"]["email"] == "jean.dupont@example.com"
    assert len(payload["appointments"]) == 1
    assert payload["appointments"][0]["status"] == "confirmed"
    print("OK /api/patient/me -> profil + rendez-vous")


def test_claim_links_patient():
    response = client.post(
        "/api/patient/claim", headers={"Authorization": "Bearer bon-jeton"}
    )
    assert response.status_code == 200, response.text
    assert "appointments" in response.json()
    print("OK /api/patient/claim")


def test_admin_patients_requires_admin_password():
    response = client.get("/api/admin/patients")
    assert response.status_code == 401, response.text
    response = client.get(
        "/api/admin/patients", headers={"X-Admin-Password": "mauvais"}
    )
    assert response.status_code == 401, response.text
    print("OK /api/admin/patients protégé")


def test_admin_patients_list():
    response = client.get(
        "/api/admin/patients", headers={"X-Admin-Password": proxy.ADMIN_PASSWORD}
    )
    assert response.status_code == 200, response.text
    patients = response.json()["patients"]
    assert len(patients) == 1
    assert patients[0]["email"] == "jean.dupont@example.com"
    print("OK /api/admin/patients -> liste")


def test_patient_access_requires_admin_password():
    response = client.post(
        "/api/patient/access", json={"email": "jean.dupont@example.com"}
    )
    assert response.status_code == 401, response.text
    print("OK /api/patient/access protégé")


def test_patient_access_sends_email():
    response = client.post(
        "/api/patient/access",
        json={"email": "nouveau@example.com", "first_name": "Nouveau"},
        headers={"X-Admin-Password": proxy.ADMIN_PASSWORD},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["status"] == "sent"
    assert payload["password"]
    assert len(SENT_EMAILS) == 1
    email = SENT_EMAILS[0]
    assert email["to"] == "nouveau@example.com"
    assert payload["password"] in email["body"]
    assert "espace-patient" in email["body"]
    print("OK /api/patient/access -> email envoyé")


def test_patient_access_already_exists():
    response = client.post(
        "/api/patient/access",
        json={"email": "jean.dupont@example.com"},
        headers={"X-Admin-Password": proxy.ADMIN_PASSWORD},
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "already_exists"
    print("OK /api/patient/access -> compte existant")


def test_patient_access_invalid_email():
    response = client.post(
        "/api/patient/access",
        json={"email": "pas-un-email"},
        headers={"X-Admin-Password": proxy.ADMIN_PASSWORD},
    )
    assert response.status_code == 400, response.text
    print("OK /api/patient/access email invalide -> 400")


def test_patient_cancel_appointment():
    response = client.post(
        "/api/patient/appointments/evt1/cancel",
        headers={"Authorization": "Bearer bon-jeton"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["appointmentId"] == "evt1"
    print("OK /api/patient/appointments/{id}/cancel")


# ---------------------------------------------------------------------------
# Espace admin : fiche patient
# ---------------------------------------------------------------------------
ADMIN = {"X-Admin-Password": proxy.ADMIN_PASSWORD}


def test_admin_get_patient_detail():
    response = client.get("/api/admin/patients/doc1", headers=ADMIN)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["patient"]["email"] == "jean.dupont@example.com"
    assert len(payload["appointments"]) == 1
    assert len(payload["notes"]) == 1
    assert len(payload["recommendations"]) == 1
    assert len(payload["prompts"]) == 1
    print("OK GET /api/admin/patients/{id}")


def test_admin_get_unknown_patient():
    response = client.get("/api/admin/patients/inconnu", headers=ADMIN)
    assert response.status_code == 404, response.text
    print("OK patient inconnu -> 404")


def test_admin_notes_crud():
    response = client.post(
        "/api/admin/patients/doc1/notes",
        json={"content": "Nouvelle note"},
        headers=ADMIN,
    )
    assert response.status_code == 200, response.text
    assert response.json()["note"]["content"] == "Nouvelle note"

    response = client.post(
        "/api/admin/patients/doc1/notes", json={"content": "  "}, headers=ADMIN
    )
    assert response.status_code == 400, response.text

    response = client.delete("/api/admin/patients/doc1/notes/note1", headers=ADMIN)
    assert response.status_code == 200, response.text

    response = client.delete("/api/admin/patients/doc1/notes/inconnu", headers=ADMIN)
    assert response.status_code == 404, response.text
    print("OK notes (création / suppression)")


def test_admin_recommendations_crud():
    response = client.post(
        "/api/admin/patients/doc1/recommendations",
        json={"title": "Un livre", "url": "https://example.com/livre"},
        headers=ADMIN,
    )
    assert response.status_code == 200, response.text

    response = client.post(
        "/api/admin/patients/doc1/recommendations",
        json={"title": "", "url": "https://example.com"},
        headers=ADMIN,
    )
    assert response.status_code == 400, response.text

    response = client.delete(
        "/api/admin/patients/doc1/recommendations/reco1", headers=ADMIN
    )
    assert response.status_code == 200, response.text
    print("OK recommandations (création / suppression)")


def test_admin_prompts_crud():
    response = client.post(
        "/api/admin/patients/doc1/prompts",
        json={"title": "Préparation", "content": "Relancer sur le travail deGrace."},
        headers=ADMIN,
    )
    assert response.status_code == 200, response.text

    response = client.post(
        "/api/admin/patients/doc1/prompts",
        json={"title": "Titre", "content": ""},
        headers=ADMIN,
    )
    assert response.status_code == 400, response.text

    response = client.delete("/api/admin/patients/doc1/prompts/prompt1", headers=ADMIN)
    assert response.status_code == 200, response.text
    print("OK prompts (création / suppression)")


def test_admin_send_message():
    SENT_EMAILS.clear()
    response = client.post(
        "/api/admin/patients/doc1/message",
        json={"subject": "Bonjour", "body": "Comment allez-vous ?"},
        headers=ADMIN,
    )
    assert response.status_code == 200, response.text
    assert response.json()["to"] == "jean.dupont@example.com"
    assert len(SENT_EMAILS) == 1
    assert SENT_EMAILS[0]["to"] == "jean.dupont@example.com"
    assert "Comment allez-vous ?" in SENT_EMAILS[0]["body"]
    assert "Emilie Pommier" in SENT_EMAILS[0]["body"]
    print("OK envoi d'un message au patient")


def test_admin_send_message_validation():
    response = client.post(
        "/api/admin/patients/doc1/message",
        json={"subject": "", "body": "texte"},
        headers=ADMIN,
    )
    assert response.status_code == 400, response.text

    response = client.post(
        "/api/admin/patients/doc1/message",
        json={"subject": "sujet", "body": ""},
        headers=ADMIN,
    )
    assert response.status_code == 400, response.text
    print("OK message invalide -> 400")


def test_admin_endpoints_require_admin_password():
    for method, path, kwargs in [
        ("get", "/api/admin/patients/doc1", {}),
        ("post", "/api/admin/patients/doc1/notes", {"json": {"content": "x"}}),
        ("post", "/api/admin/patients/doc1/prompts", {"json": {"title": "t", "content": "c"}}),
        ("post", "/api/admin/patients/doc1/message", {"json": {"subject": "s", "body": "b"}}),
    ]:
        response = getattr(client, method)(path, **kwargs)
        assert response.status_code == 401, f"{path} -> {response.status_code}"
    print("OK endpoints admin protégés")


def test_patient_space_exposes_recommendations_only():
    response = client.get(
        "/api/patient/me", headers={"Authorization": "Bearer bon-jeton"}
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert len(payload["recommendations"]) == 1
    # Les notes et les prompts ne doivent jamais être exposés au patient
    assert "notes" not in payload
    assert "prompts" not in payload
    print("OK espace patient : recommandations visibles, notes/prompts masqués")


def test_admin_cancel_appointment():
    SENT_EMAILS.clear()
    fake_calendar = FakeCalendarService()
    proxy.get_calendar_service = lambda: fake_calendar
    cancelled = {}

    def fake_set_status(email, event_id, status):
        cancelled["email"] = email
        cancelled["event_id"] = event_id
        cancelled["status"] = status
        return True

    proxy.firebase_store.set_appointment_status = fake_set_status

    response = client.post(
        "/api/admin/patients/doc1/appointments/evt1/cancel",
        json={"reason": "Emploi du temps", "send_email": True},
        headers=ADMIN,
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "cancelled"
    assert fake_calendar.deleted == ["evt1"]
    assert cancelled["status"] == "cancelled"
    assert cancelled["email"] == "jean.dupont@example.com"
    assert len(SENT_EMAILS) == 1
    assert "annulé" in SENT_EMAILS[0]["body"]
    print("OK annulation d'un rendez-vous (Calendar + Firestore + email)")


def test_admin_cancel_unknown_appointment():
    response = client.post(
        "/api/admin/patients/doc1/appointments/inconnu/cancel",
        json={},
        headers=ADMIN,
    )
    assert response.status_code == 404, response.text
    print("OK annulation d'un rendez-vous inexistant -> 404")


# ---------------------------------------------------------------------------
# Chat IA (DeepSeek)
# ---------------------------------------------------------------------------
def fake_ai_complete(system_prompt, messages, max_tokens=900, temperature=0.5):
    """Fausse réponse de l'IA (aucun appel réseau)."""
    captured.setdefault("system_prompts", []).append(system_prompt)
    return {
        "content": "Bonjour, je vous écoute. Souhaitez-vous en parler davantage ?",
        "duration_ms": 1200,
        "model": "deepseek-chat",
        "prompt_tokens": 100,
        "completion_tokens": 20,
    }


captured = {}


def test_patient_chat_requires_token():
    response = client.post("/api/patient/chat", json={"message": "Bonjour"})
    assert response.status_code == 401, response.text
    print("OK /api/patient/chat sans jeton -> 401")


def test_patient_chat_stores_exchange():
    setup()
    captured.clear()
    proxy.patient_ai.complete = fake_ai_complete

    response = client.post(
        "/api/patient/chat",
        json={"message": "Je me sens un peu seul en ce moment."},
        headers={"Authorization": "Bearer bon-jeton"},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["closed"] is False
    assert payload["reply"]
    assert len(payload["messages"]) == 2
    assert payload["messages"][0]["role"] == "user"
    assert payload["messages"][1]["role"] == "assistant"
    assert payload["stats"]["exchangeCount"] == 1
    print("OK /api/patient/chat -> échange enregistré")


def test_patient_chat_injects_therapist_prompt():
    setup()
    captured.clear()
    proxy.patient_ai.complete = fake_ai_complete

    response = client.post(
        "/api/patient/chat",
        json={"message": "Encore un message"},
        headers={"Authorization": "Bearer bon-jeton"},
    )
    assert response.status_code == 200, response.text
    system_prompt = captured["system_prompts"][-1]
    # Le prompt du thérapeute est injecté au début de la conversation
    assert "Relancer sur le travail deGrace." in system_prompt
    assert "CONTEXTE" in system_prompt
    print("OK prompt du thérapeute injecté dans le message système")


def test_patient_chat_empty_message():
    setup()
    proxy.patient_ai.complete = fake_ai_complete
    response = client.post(
        "/api/patient/chat",
        json={"message": "   "},
        headers={"Authorization": "Bearer bon-jeton"},
    )
    assert response.status_code == 400, response.text
    print("OK message vide -> 400")


def test_patient_chat_emergency_overrides_closed():
    """Un message de détresse reçoit le message d'urgence même si la
    conversation est fermée (sécurité prioritaire)."""
    setup()
    called = {"count": 0}

    def ai_never_called(*args, **kwargs):
        called["count"] += 1
        raise AssertionError("l'IA ne doit pas être appelée")

    proxy.patient_ai.complete = ai_never_called
    proxy.firebase_store.chat_closed = True

    response = client.post(
        "/api/patient/chat",
        json={"message": "Je pense au suicide"},
        headers={"Authorization": "Bearer bon-jeton"},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert called["count"] == 0
    assert "3114" in payload["reply"]
    print("OK message d'urgence prioritaire (conversation fermée)")


def test_patient_chat_closed():
    setup()
    proxy.patient_ai.complete = fake_ai_complete
    proxy.firebase_store.chat_closed = True

    response = client.post(
        "/api/patient/chat",
        json={"message": "Bonjour"},
        headers={"Authorization": "Bearer bon-jeton"},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["closed"] is True
    assert "terminée" in payload["reply"]
    print("OK conversation fermée -> invitation à prendre rendez-vous")


def test_patient_chat_history():
    setup()
    proxy.patient_ai.complete = fake_ai_complete
    client.post(
        "/api/patient/chat",
        json={"message": "Bonjour"},
        headers={"Authorization": "Bearer bon-jeton"},
    )
    response = client.get(
        "/api/patient/chat/history", headers={"Authorization": "Bearer bon-jeton"}
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert len(payload["messages"]) == 2
    assert payload["open"] is True
    assert "stats" in payload
    print("OK /api/patient/chat/history")


def test_admin_chat_settings_and_metrics():
    setup()
    response = client.post(
        "/api/admin/patients/doc1/chat/settings",
        json={"max_duration_days": 21},
        headers=ADMIN,
    )
    assert response.status_code == 200, response.text
    assert response.json()["settings"]["maxDurationDays"] == 21

    response = client.post(
        "/api/admin/patients/doc1/chat/settings",
        json={"closed": True},
        headers=ADMIN,
    )
    assert response.status_code == 200, response.text
    assert response.json()["settings"]["closed"] is True

    response = client.get("/api/admin/patients/doc1/chat", headers=ADMIN)
    assert response.status_code == 200, response.text
    assert "stats" in response.json()

    response = client.delete("/api/admin/patients/doc1/chat", headers=ADMIN)
    assert response.status_code == 200, response.text
    print("OK réglages admin du chat IA")


def test_admin_chat_requires_admin_password():
    setup()
    response = client.get("/api/admin/patients/doc1/chat")
    assert response.status_code == 401, response.text
    response = client.post(
        "/api/admin/patients/doc1/chat/settings", json={"max_duration_days": 10}
    )
    assert response.status_code == 401, response.text
    print("OK endpoints chat admin protégés")


if __name__ == "__main__":
    setup()
    test_me_requires_token()
    test_me_rejects_invalid_token()
    test_me_requires_verified_email()
    test_me_returns_patient_space()
    test_claim_links_patient()
    test_admin_patients_requires_admin_password()
    test_admin_patients_list()
    test_patient_access_requires_admin_password()
    test_patient_access_sends_email()
    test_patient_access_already_exists()
    test_patient_access_invalid_email()
    test_patient_cancel_appointment()
    test_admin_get_patient_detail()
    test_admin_get_unknown_patient()
    test_admin_notes_crud()
    test_admin_recommendations_crud()
    test_admin_prompts_crud()
    test_admin_send_message()
    test_admin_send_message_validation()
    test_admin_endpoints_require_admin_password()
    test_patient_space_exposes_recommendations_only()
    test_admin_cancel_appointment()
    test_admin_cancel_unknown_appointment()
    test_patient_chat_requires_token()
    test_patient_chat_stores_exchange()
    test_patient_chat_injects_therapist_prompt()
    test_patient_chat_empty_message()
    test_patient_chat_emergency_overrides_closed()
    test_patient_chat_closed()
    test_patient_chat_history()
    test_admin_chat_settings_and_metrics()
    test_admin_chat_requires_admin_password()
    print("\nTous les tests de l'API patient sont passés.")
