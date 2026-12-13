"""Tests unitaires du stockage Firestore (server/firebase_store.py).

Le SDK Admin est remplacé par un faux Firestore en mémoire : on teste la
logique métier (patients, rendez-vous, rattachement de compte) sans avoir
besoin d'un projet Firebase ni de l'émulateur.

```bash
cd server
python3 test_firebase_store.py
```
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import firebase_store as fs  # noqa: E402


# ---------------------------------------------------------------------------
# Faux Firestore en mémoire
# ---------------------------------------------------------------------------
class FakeSnapshot:
    def __init__(self, data):
        self._data = data

    @property
    def exists(self):
        return self._data is not None

    def to_dict(self):
        return dict(self._data) if self._data else {}


class FakeDocument:
    def __init__(self, db, path):
        self._db = db
        self._path = path

    @property
    def id(self):
        return self._path.rsplit("/", 1)[-1]

    def get(self):
        return FakeSnapshot(self._db.docs.get(self._path))

    def to_dict(self):
        data = self._db.docs.get(self._path)
        return dict(data) if data else {}

    def delete(self):
        self._db.docs.pop(self._path, None)

    @property
    def reference(self):
        return self

    def set(self, data, merge=False):
        current = self._db.docs.get(self._path, {})
        if merge and current:
            merged = dict(current)
            merged.update(data)
            current = merged
        else:
            current = dict(data)
        self._db.docs[self._path] = current

    def collection(self, name):
        return FakeCollection(self._db, f"{self._path}/{name}")


class FakeCollection:
    def __init__(self, db, path):
        self._db = db
        self._path = path

    def document(self, doc_id):
        return FakeDocument(self._db, f"{self._path}/{doc_id}")

    def stream(self):
        prefix = f"{self._path}/"
        for path, data in list(self._db.docs.items()):
            if path.startswith(prefix) and "/" not in path[len(prefix) :]:
                yield FakeDocument(self._db, path)


class FakeDb:
    def __init__(self):
        self.docs = {}

    def collection(self, name):
        return FakeCollection(self, name)


def make_store():
    """Retourne un FirebaseStore branché sur le faux Firestore."""
    store = fs.FirebaseStore()
    fake = FakeDb()
    store._db = fake  # noqa: SLF001 (test)
    return store, fake


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------
def test_normalize_email():
    assert fs.normalize_email("  Jean.Dupont@Example.COM ") == "jean.dupont@example.com"
    assert fs.is_valid_email("jean.dupont@example.com")
    assert not fs.is_valid_email("pas-un-email")
    print("OK normalize_email")


def test_patient_doc_id_is_stable_and_not_readable():
    doc_id = fs.patient_doc_id("Jean.Dupont@Example.com")
    assert doc_id == fs.patient_doc_id("jean.dupont@example.com")
    assert "jean" not in doc_id
    assert len(doc_id) == 24
    print("OK patient_doc_id")


def test_parse_description():
    description = (
        "Type de séance: Thérapie de couple\n"
        "Lieu: En visioconference\n"
        "Email: jean.dupont@example.com\n"
        "Téléphone: 06 12 34 56 78\n"
        "Message: bonjour\n"
        "Prenom: Jean\n"
        "Nom: Dupont\n"
        "Durée: 60min"
    )
    parsed = fs.parse_description(description)
    assert parsed["email"] == "jean.dupont@example.com"
    assert parsed["firstName"] == "Jean"
    assert parsed["lastName"] == "Dupont"
    assert parsed["duration"] == "60min"
    assert parsed["lieu"] == "En visioconference"
    assert fs.parse_duration_minutes("60min") == 60
    assert fs.parse_duration_minutes("1h30") == 90
    print("OK parse_description")


def test_upsert_patient_is_idempotent():
    store, _ = make_store()
    first = store.upsert_patient("jean.dupont@example.com", "Jean", "Dupont", "0600000000")
    second = store.upsert_patient("jean.dupont@example.com")
    assert first["id"] == second["id"]
    assert second["email"] == "jean.dupont@example.com"
    assert second["firstName"] == "Jean"
    assert second["firebaseUid"] is None
    print("OK upsert_patient")


def test_save_appointment_and_list():
    store, _ = make_store()
    store.save_appointment(
        "jean.dupont@example.com",
        appointment_id="evt123",
        title="RDV: Jean Dupont",
        start="2026-06-01T10:00:00+02:00",
        end="2026-06-01T11:00:00+02:00",
        type="Thérapie individuelle",
        medium="distant",
        description="Email: jean.dupont@example.com\nPrenom: Jean\nNom: Dupont\nDurée: 60min",
    )
    patient = store.claim_patient("jean.dupont@example.com", "uid-1")
    appointments = store.list_appointments(patient["id"])
    assert len(appointments) == 1
    assert appointments[0]["id"] == "evt123"
    assert appointments[0]["status"] == fs.STATUS_PENDING
    assert appointments[0]["duration"] == 60
    assert appointments[0]["start"] == "2026-06-01T08:00:00+00:00"
    print("OK save_appointment / list_appointments")


def test_status_update():
    store, _ = make_store()
    store.save_appointment(
        "jean.dupont@example.com",
        appointment_id="evt123",
        title="RDV",
        start="2026-06-01T10:00:00+02:00",
        end="2026-06-01T11:00:00+02:00",
    )
    assert store.set_appointment_status("jean.dupont@example.com", "evt123", fs.STATUS_CONFIRMED)
    patient = store.claim_patient("jean.dupont@example.com", "uid-1")
    appointments = store.list_appointments(patient["id"])
    assert appointments[0]["status"] == fs.STATUS_CONFIRMED
    assert not store.set_appointment_status("jean.dupont@example.com", "inconnu", fs.STATUS_CONFIRMED)
    print("OK set_appointment_status")


def test_claim_and_conflict():
    store, _ = make_store()
    store.upsert_patient("jean.dupont@example.com", "Jean", "Dupont")
    patient = store.claim_patient("jean.dupont@example.com", "uid-1")
    assert patient["firebaseUid"] == "uid-1"

    # Même compte : OK
    store.claim_patient("jean.dupont@example.com", "uid-1")

    # Autre compte sur la même adresse : refus
    try:
        store.claim_patient("jean.dupont@example.com", "uid-2")
    except fs.PatientAlreadyLinked:
        print("OK claim_patient / PatientAlreadyLinked")
    else:
        raise AssertionError("Un second compte ne doit pas pouvoir s'approprier la fiche")

    # Inscription avant tout rendez-vous : la fiche est créée
    fresh = store.claim_patient("nouveau@example.com", "uid-3")
    assert fresh["email"] == "nouveau@example.com"
    print("OK claim_patient (création)")


def test_find_patient_by_uid():
    store, _ = make_store()
    store.upsert_patient("jean.dupont@example.com", "Jean", "Dupont")
    store.claim_patient("jean.dupont@example.com", "uid-1")
    found = store.find_patient_by_uid("uid-1")
    assert found is not None and found["email"] == "jean.dupont@example.com"
    assert store.find_patient_by_uid("uid-inconnu") is None
    print("OK find_patient_by_uid")


def test_patient_space():
    store, _ = make_store()
    store.save_appointment(
        "jean.dupont@example.com",
        appointment_id="evt1",
        title="RDV 1",
        start="2026-06-01T10:00:00+02:00",
        end="2026-06-01T11:00:00+02:00",
        description="Email: jean.dupont@example.com\nPrenom: Jean\nNom: Dupont",
    )
    patient = store.claim_patient("jean.dupont@example.com", "uid-1")
    space = store.patient_space(patient)
    assert space["patient"]["firstName"] == "Jean"
    assert len(space["appointments"]) == 1
    print("OK patient_space")


def test_notes():
    store, _ = make_store()
    patient = store.claim_patient("jean.dupont@example.com", "uid-1")
    pid = patient["id"]

    note = store.add_note(pid, "Travail sur le lien à la mère.")
    assert note["content"] == "Travail sur le lien à la mère."
    assert len(store.list_notes(pid)) == 1

    try:
        store.add_note(pid, "   ")
    except ValueError:
        pass
    else:
        raise AssertionError("Une note vide doit être refusée")

    assert store.delete_note(pid, note["id"])
    assert len(store.list_notes(pid)) == 0
    assert not store.delete_note(pid, note["id"])
    print("OK notes")


def test_recommendations():
    store, _ = make_store()
    patient = store.claim_patient("jean.dupont@example.com", "uid-1")
    pid = patient["id"]

    reco = store.add_recommendation(
        pid, "Parler de son histoire", "example.com/livre", "Un livre sur le lien"
    )
    # L'URL est complétée si le protocole manque
    assert reco["url"] == "https://example.com/livre"
    assert reco["visibility"] == "patient"
    assert len(store.list_recommendations(pid)) == 1

    try:
        store.add_recommendation(pid, "", "https://example.com")
    except ValueError:
        pass
    else:
        raise AssertionError("Une recommandation sans titre doit être refusée")

    assert store.delete_recommendation(pid, reco["id"])
    print("OK recommandations")


def test_prompts():
    store, _ = make_store()
    patient = store.claim_patient("jean.dupont@example.com", "uid-1")
    pid = patient["id"]

    prompt = store.add_prompt(pid, "Préparation de séance", "Relancer sur le travail de.CASCADE.")
    assert prompt["title"] == "Préparation de séance"
    assert len(store.list_prompts(pid)) == 1

    try:
        store.add_prompt(pid, "Titre", "")
    except ValueError:
        pass
    else:
        raise AssertionError("Un prompt vide doit être refusé")

    assert store.delete_prompt(pid, prompt["id"])
    print("OK prompts")


def test_patient_detail_aggregates():
    store, _ = make_store()
    patient = store.claim_patient("jean.dupont@example.com", "uid-1")
    pid = patient["id"]
    store.add_note(pid, "Note 1")
    store.add_recommendation(pid, "Livre", "https://example.com")
    store.add_prompt(pid, "Prompt", "Contenu")

    detail = store.patient_detail(pid)
    assert detail["patient"]["email"] == "jean.dupont@example.com"
    assert len(detail["notes"]) == 1
    assert len(detail["recommendations"]) == 1
    assert len(detail["prompts"]) == 1

    # Les notes et prompts ne doivent jamais fuiter dans l'espace patient
    space = store.patient_space(patient)
    assert "notes" not in space
    assert "prompts" not in space
    assert len(space["recommendations"]) == 1
    print("OK patient_detail / cloisonnement")


def test_chat_messages_and_stats():
    store, _ = make_store()
    patient = store.claim_patient("jean.dupont@example.com", "uid-1")
    pid = patient["id"]

    store.save_chat_message(pid, "user", "Bonjour, je me sens seul.")
    store.save_chat_message(pid, "assistant", "Bonjour Jean...", duration_ms=1500)

    messages = store.list_chat_messages(pid)
    assert len(messages) == 2
    assert messages[0]["role"] == "user"
    assert messages[1]["durationMs"] == 1500

    stats = store.chat_stats(pid)
    assert stats["messageCount"] == 2
    assert stats["userMessageCount"] == 1
    assert stats["assistantMessageCount"] == 1
    assert stats["exchangeCount"] == 1
    assert stats["firstMessageAt"]
    assert stats["lastMessageAt"]
    assert stats["averageResponseMs"] == 1500
    print("OK chat : messages + statistiques")


def test_chat_duration_limit():
    store, _ = make_store()
    patient = store.claim_patient("jean.dupont@example.com", "uid-1")
    pid = patient["id"]

    # Conversation ouverte par défaut
    assert store.is_chat_open(pid)["open"] is True

    # Limite de 30 jours : la conversation reste ouverte juste après
    store.set_chat_settings(pid, max_duration_days=30)
    settings = store.chat_settings(pid)
    assert settings["maxDurationDays"] == 30
    assert settings["deadlineAt"]
    assert store.is_chat_open(pid)["open"] is True

    # Fermeture manuelle
    store.set_chat_settings(pid, closed=True)
    status = store.is_chat_open(pid)
    assert status["open"] is False
    assert status["reason"] == "closed"

    # Réouverture
    store.set_chat_settings(pid, closed=False)
    assert store.is_chat_open(pid)["open"] is True
    print("OK chat : durée maximale et fermeture")


def test_chat_clear():
    store, _ = make_store()
    patient = store.claim_patient("jean.dupont@example.com", "uid-1")
    pid = patient["id"]
    store.save_chat_message(pid, "user", "Coucou")
    store.save_chat_message(pid, "assistant", "Coucou")

    deleted = store.clear_chat(pid)
    assert deleted == 2
    assert len(store.list_chat_messages(pid)) == 0
    stats = store.chat_stats(pid)
    assert stats["messageCount"] == 0
    print("OK chat : effacement")


if __name__ == "__main__":
    test_normalize_email()
    test_patient_doc_id_is_stable_and_not_readable()
    test_parse_description()
    test_upsert_patient_is_idempotent()
    test_save_appointment_and_list()
    test_status_update()
    test_claim_and_conflict()
    test_find_patient_by_uid()
    test_patient_space()
    test_notes()
    test_recommendations()
    test_prompts()
    test_patient_detail_aggregates()
    test_chat_messages_and_stats()
    test_chat_duration_limit()
    test_chat_clear()
    print("\nTous les tests firebase_store sont passés.")
