#!/usr/bin/env bash
# Déploiement du proxy FastAPI (Espace patient + psybot + MCP) sur Cloud Run.
#
# Usage :
#   ./deploy.sh <gcp-project-id> [region] [--test]
#
#   --test   déploie une instance de TEST :
#              * service   : emilieproxy-test
#              * secrets   : firebase-service-account-test / deepseek-api-key
#              * SITE_URL  : https://test.emiliepommier.fr
#              * agenda Google : google_account_test.json s'il existe
#
# Pré-requis :
#   - gcloud authentifié (`gcloud auth login`) et `gcloud config set project <id>`
#   - google_account.json (identifiants Google Calendar) à la racine de server/
#   - les secrets déjà créés dans Secret Manager
set -euo pipefail

PROJECT="${1:-}"
REGION="${2:-europe-west1}"
ENVIRONMENT="prod"

if [[ "${3:-}" == "--test" ]]; then
  ENVIRONMENT="test"
fi

if [[ -z "${PROJECT}" ]]; then
  echo "Usage: $0 <gcp-project-id> [region] [--test]" >&2
  exit 1
fi

if [[ "${ENVIRONMENT}" == "test" ]]; then
  SERVICE="emilieproxy-test"
  SITE_URL="${SITE_URL:-https://test.emiliepommier.fr}"
  FIREBASE_SECRET="firebase-service-account-test"
  DEEPSEEK_SECRET="deepseek-api-key"
  CALENDAR_ACCOUNT_FILE="google_account_test.json"
  [[ -f "${CALENDAR_ACCOUNT_FILE}" ]] || CALENDAR_ACCOUNT_FILE="google_account.json"
else
  SERVICE="emilieproxy"
  SITE_URL="${SITE_URL:-https://emiliepommier.fr}"
  FIREBASE_SECRET="firebase-service-account"
  DEEPSEEK_SECRET="deepseek-api-key"
  CALENDAR_ACCOUNT_FILE="google_account.json"
fi

IMAGE="gcr.io/${PROJECT}/${SERVICE}"

cd "$(dirname "$0")"

if [[ ! -f "${CALENDAR_ACCOUNT_FILE}" ]]; then
  echo "Fichier introuvable : ${CALENDAR_ACCOUNT_FILE}" >&2
  exit 1
fi

echo "==> Environnement : ${ENVIRONMENT} (service ${SERVICE}, ${REGION})"
echo "==> Site : ${SITE_URL}"

echo
echo "==> Diagnostic local"
FIREBASE_SERVICE_ACCOUNT="${FIREBASE_SERVICE_ACCOUNT:-$(cat ../firebase-service-account.json 2>/dev/null || true)}" \
  python3 firebase_doctor.py || true

echo
echo "==> Construction de l'image ${IMAGE}"
gcloud builds submit --tag "${IMAGE}"

echo
echo "==> Déploiement sur Cloud Run (${REGION})"
gcloud run deploy "${SERVICE}" \
  --image "${IMAGE}" \
  --region "${REGION}" \
  --set-env-vars "GOOGLE_ACCOUNT=$(cat "${CALENDAR_ACCOUNT_FILE}")" \
  --set-env-vars "SITE_URL=${SITE_URL}" \
  --set-env-vars "ADMIN_PASSWORD=${ADMIN_PASSWORD:?ADMIN_PASSWORD est requis}" \
  --set-secrets "FIREBASE_SERVICE_ACCOUNT=projects/${PROJECT}/secrets/${FIREBASE_SECRET}:latest" \
  --set-secrets "DEEPSEEK_API_KEY=projects/${PROJECT}/secrets/${DEEPSEEK_SECRET}:latest" \
  --allow-unauthenticated

URL="$(gcloud run services describe "${SERVICE}" --region "${REGION}" --format='value(status.url)')"
echo
echo "==> Service déployé : ${URL}"
echo "    Health          : ${URL}/api/health"
echo "    Espace patient  : ${URL}/api/patient/health"
