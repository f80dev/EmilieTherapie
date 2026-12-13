"""Import des rendez-vous existants (Google Calendar) dans Firestore.

Les patients qui ont déjà pris rendez-vous avant la mise en place de
l'espace patient n'ont aucune trace Firestore. Ce script parcourt l'agenda
Google Calendar et crée les fiches patients / rendez-vous correspondants,
afin qu'ils retrouvent leur historique dès leur première connexion.

Usage
-----
```bash
cd server
export FIREBASE_SERVICE_ACCOUNT="$(cat firebase-service-account.json)"
export google_account="$(cat google_account.json)"   # déjà utilisé par le proxy
python3 backfill_firestore.py                       # par défaut : 3 dernières années
python3 backfill_firestore.py --months 24 --dry-run
```

Options
-------
* ``--months N``   : nombre de mois d'historique à importer (défaut : 36).
* ``--dry-run``    : n'écrit rien dans Firestore, affiche ce qui serait écrit.
* ``--include-future`` : importe aussi les rendez-vous à venir.
"""

from __future__ import annotations

import argparse
import datetime
import logging
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from firebase_store import (  # noqa: E402
    STATUS_CONFIRMED,
    STATUS_PENDING,
    parse_description,
    store,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("backfill")

CALENDAR_EMAIL = os.environ.get("CALENDAR_EMAIL", "pommier.therapeute@gmail.com")
EMAIL_RE = re.compile(r"^Email:\s*([^\n]+)", re.MULTILINE)


def get_calendar_service():
    """Service Google Calendar (mêmes identifiants que le proxy)."""
    import json

    from google.oauth2 import service_account
    from googleapiclient.discovery import build

    scopes = ["https://www.googleapis.com/auth/calendar"]
    secret = os.getenv("google_account")
    if secret:
        creds = service_account.Credentials.from_service_account_info(
            info=json.loads(secret), scopes=scopes
        )
    else:
        creds = service_account.Credentials.from_service_account_file(
            "google_account.json", scopes=scopes
        )
    return build("calendar", "v3", credentials=creds)


def event_to_appointment(event: dict) -> dict | None:
    """Convertit un évènement Google Calendar en données de rendez-vous."""
    description = event.get("description", "") or ""
    match = EMAIL_RE.search(description)
    if not match:
        return None

    email = match.group(1).strip()
    if "@" not in email:
        return None

    details = parse_description(description)
    start = (event.get("start") or {}).get("dateTime")
    end = (event.get("end") or {}).get("dateTime")
    if not start:
        return None

    summary = event.get("summary", "") or ""
    status = event.get("status", "confirmed")
    rdv_status = STATUS_CONFIRMED
    if status == "cancelled":
        rdv_status = "cancelled"
    elif summary.startswith("À CONFIRMER"):
        rdv_status = STATUS_PENDING

    return {
        "email": email,
        "appointment_id": event.get("id"),
        "title": summary.replace("À CONFIRMER - ", "").replace("À CONFIRMER ", ""),
        "start": start,
        "end": end,
        "type": details.get("type", ""),
        "medium": details.get("medium", ""),
        "lieu": details.get("lieu", ""),
        "duration": details.get("duration", ""),
        "status": rdv_status,
        "description": description,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--months", type=int, default=36)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--include-future", action="store_true")
    args = parser.parse_args()

    service = get_calendar_service()

    now = datetime.datetime.now(datetime.timezone.utc)
    time_min = (now - datetime.timedelta(days=30 * args.months)).isoformat()
    time_max = (
        now + datetime.timedelta(days=365)
        if args.include_future
        else now.isoformat()
    )

    events = []
    page_token = None
    while True:
        response = (
            service.events()
            .list(
                calendarId=CALENDAR_EMAIL,
                timeMin=time_min,
                timeMax=time_max,
                singleEvents=True,
                orderBy="startTime",
                maxResults=250,
                pageToken=page_token,
            )
            .execute()
        )
        events.extend(response.get("items", []))
        page_token = response.get("nextPageToken")
        if not page_token:
            break

    logger.info("%s évènements analysés sur la période", len(events))

    imported = 0
    skipped = 0
    for event in events:
        appointment = event_to_appointment(event)
        if not appointment:
            skipped += 1
            continue

        if args.dry_run:
            logger.info(
                "[dry-run] %s | %s | %s | %s",
                appointment["start"],
                appointment["email"],
                appointment["status"],
                appointment["title"],
            )
            imported += 1
            continue

        try:
            store.save_appointment(
                appointment["email"],
                appointment_id=appointment["appointment_id"],
                title=appointment["title"],
                start=appointment["start"],
                end=appointment["end"],
                type=appointment["type"],
                medium=appointment["medium"],
                lieu=appointment["lieu"],
                duration=appointment["duration"],
                status=appointment["status"],
                description=appointment["description"],
            )
            imported += 1
        except Exception as exc:  # pragma: no cover
            logger.error(
                "Import impossible pour %s: %s", appointment.get("title"), exc
            )

    logger.info("Terminé : %s rendez-vous importés, %s évènements ignorés", imported, skipped)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
