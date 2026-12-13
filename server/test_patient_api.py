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
                "lastAppointment": {"start": "2026-06-01T08:00:00+00:00"},
            }
        ]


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
    print("\nTous les tests de l'API patient sont passés.")
