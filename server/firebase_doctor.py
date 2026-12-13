"""Diagnostic de l'installation Firebase / IA / SMTP du serveur.

Vérifie que tout est prêt pour faire tourner l'espace patient en production :

```bash
cd server
export FIREBASE_SERVICE_ACCOUNT="$(cat ~/firebase-service-account.json)"
python3 firebase_doctor.py
```

Code de sortie : 0 = tout est OK, 1 = au moins un problème bloquant.
"""

from __future__ import annotations

import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

OK = "\033[32m✓\033[0m"
KO = "\033[31m✗\033[0m"
WARN = "\033[33m!\033[0m"

failures = 0
warnings = 0


def check(label: str, ok: bool, detail: str = "", blocking: bool = True) -> None:
    global failures, warnings
    if ok:
        print(f"  {OK} {label}" + (f" — {detail}" if detail else ""))
    elif blocking:
        failures += 1
        print(f"  {KO} {label}" + (f" — {detail}" if detail else ""))
    else:
        warnings += 1
        print(f"  {WARN} {label}" + (f" — {detail}" if detail else ""))


def section(title: str) -> None:
    print(f"\n\033[1m{title}\033[0m")


def main() -> int:
    print("\033[1mDiagnostic de l'espace patient (EmilieTherapie)\033[0m")

    # ------------------------------------------------------------ variables
    section("1. Variables d'environnement")
    sa = os.environ.get("FIREBASE_SERVICE_ACCOUNT", "").strip()
    adc = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
    check(
        "Compte de service Firebase (FIREBASE_SERVICE_ACCOUNT / ADC)",
        bool(sa or adc),
        "variable définie" if sa else (adc or "MANQUANT"),
    )
    check(
        "Clé API DeepSeek (DEEPSEEK_API_KEY)",
        bool(os.environ.get("DEEPSEEK_API_KEY", "").strip()),
        "chat IA activé" if os.environ.get("DEEPSEEK_API_KEY", "").strip() else "chat IA indisponible",
        blocking=False,
    )
    check(
        "Email SMTP (SMTP_USER / SMTP_PASSWORD)",
        bool(os.environ.get("SMTP_USER", "").strip() and os.environ.get("SMTP_PASSWORD", "").strip()),
        "envoi d'emails activé"
        if os.environ.get("SMTP_PASSWORD", "").strip()
        else "emails d'accès / annulation non envoyé",
        blocking=False,
    )
    admin_password = os.environ.get("ADMIN_PASSWORD", "lapin123")
    check(
        "Mot de passe admin (ADMIN_PASSWORD)",
        admin_password != "lapin123",
        "valeur par défaut (à changer !)" if admin_password == "lapin123" else "personnalisé",
        blocking=False,
    )
    site_url = os.environ.get("SITE_URL", "https://emiliepommier.fr")
    check("URL publique du site (SITE_URL)", bool(site_url), site_url, blocking=False)

    # -------------------------------------------------------------- firebase
    section("2. Firebase")
    try:
        import firebase_store as fs

        store = fs.FirebaseStore()
        db = store.db()
        check("Initialisation du SDK Admin", True, f"projet {db.project}")

        # Base Firestore utilisée
        database_id = os.environ.get("FIREBASE_DATABASE_ID", "").strip()
        check(
            "Base Firestore",
            True,
            database_id or "(default)",
        )

        # Localisation de la base (via l'API Firestore)
        location = ""
        try:
            raw = os.environ.get("FIREBASE_SERVICE_ACCOUNT", "").strip()
            if raw:
                import urllib.request

                from google.auth.transport.requests import Request
                from google.oauth2 import service_account

                creds_obj = service_account.Credentials.from_service_account_info(
                    json.loads(raw),
                    scopes=["https://www.googleapis.com/auth/cloud-platform"],
                )
                creds_obj.refresh(Request())
                request = urllib.request.Request(
                    f"https://firestore.googleapis.com/v1/projects/{db.project}/databases",
                    headers={"Authorization": f"Bearer {creds_obj.token}"},
                )
                with urllib.request.urlopen(request, timeout=20) as response:
                    payload = json.loads(response.read().decode())
                locations = [
                    database.get("locationId")
                    for database in payload.get("databases", [])
                    if database.get("locationId")
                ]
                location = ", ".join(sorted(set(locations))) or "inconnue"
        except Exception:
            location = "inconnue"
        check("Localisation de la base", bool(location), location, blocking=False)

        # Écriture / lecture / suppression
        try:
            test_email = "doctorat@example.com"
            doc_id = store.upsert_patient(test_email, "Doctorat", "Test", "0600000000")
            store.save_appointment(
                test_email,
                appointment_id="doctorat-test",
                title="TEST doctorat",
                start="2026-01-01T10:00:00+01:00",
                end="2026-01-01T11:00:00+01:00",
                description=f"Email: {test_email}\nPrenom: Doctorat\nDurée: 60min",
            )
            patient = store.claim_patient(test_email, "uid-doctorat")
            space = store.patient_space(patient)
            ok = len(space["appointments"]) == 1
            for doc in store.db().collection("patients").stream():
                if doc.to_dict().get("email") == test_email:
                    doc.reference.delete()
            check("Écriture / lecture Firestore", ok, "patient + rendez-vous")
        except Exception as exc:
            check("Écriture / lecture Firestore", False, str(exc))

        # Auth : le compte de service peut-il gérer les utilisateurs ?
        try:
            import firebase_admin

            user = firebase_admin.auth.create_user(
                email="doctorat@example.com", password="Doctorat123!", email_verified=True
            )
            firebase_admin.auth.get_user_by_email("doctorat@example.com")
            firebase_admin.auth.delete_user(user.uid)
            check("Gestion des comptes Firebase Auth", True, "création / lecture / suppression")
        except Exception as exc:
            check("Gestion des comptes Firebase Auth", False, str(exc))

    except Exception as exc:
        check("Initialisation du SDK Admin", False, str(exc))

    # ------------------------------------------------------------ auth web
    section("3. Application Web (client Angular)")
    for path in (
        os.path.join(os.path.dirname(__file__), "..", "src", "environments", "environment.prod.ts"),
        os.path.join(os.path.dirname(__file__), "..", "src", "environments", "environment.ts"),
    ):
        label = os.path.basename(path)
        try:
            with open(path, encoding="utf-8") as handle:
                content = handle.read()
            configured = "VOTRE_API_KEY" not in content
            check(
                f"Configuration Firebase côté client ({label})",
                configured,
                "clé API renseignée" if configured else "apiKey / appId à coller depuis la console",
                blocking=False,
            )
        except OSError:
            check(f"Configuration Firebase côté client ({label})", False, "fichier introuvable", blocking=False)

    rules_path = os.path.join(os.path.dirname(__file__), "..", "firestore.rules")
    try:
        with open(rules_path, encoding="utf-8") as handle:
            rules = handle.read()
        check(
            "Règles Firestore livrées (firestore.rules)",
            "allow read, write: if false" in rules,
            "accès client interdit",
            blocking=False,
        )
    except OSError:
        check("Règles Firestore livrées (firestore.rules)", False, "fichier introuvable", blocking=False)

    # --------------------------------------------------------------- bilan
    section("Bilan")
    if failures:
        print(f"  {KO} {failures} problème(s) bloquant(s) à corriger.")
    else:
        print(f"  {OK} Aucun problème bloquant.")
    if warnings:
        print(f"  {WARN} {warnings} point(s) à vérifier (non bloquant).")
    print(
        "\nRappel : les secrets (compte de service, DEEPSEEK_API_KEY) ne doivent "
        "jamais être commités —\nils vivent dans Secret Manager / les variables "
        "d'environnement de Cloud Run.\n"
    )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
