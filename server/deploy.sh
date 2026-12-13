#!/usr/bin/env bash
# Déploiement du proxy FastAPI (Espace patient + psybot + MCP) sur Cloud Run.
#
# Usage :
#   ./deploy.sh <gcp-project-id> [region]
#
# Pré-requis :
#   - gcloud authentifié (`gcloud auth login`) et `gcloud config set project <id>`
#   - google_account.json (identifiants Google Calendar) à la racine de server/
#   - les secrets déjà créés dans Secret Manager :
#       firebase-service-account, deepseek-api-key
set -euo pipefail

PROJECT="${1:-}"
REGION="${2:-europe-west1}"
SERVICE="emilieproxy"
IMAGE="gcr.io/${PROJECT}/${SERVICE}"

if [[ -z "${PROJECT}" ]]; then
  echo "Usage: $0 <gcp-project-id> [region]" >&2
  exit 1
fi

cd "$(dirname "$0")"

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
  --set-env-vars "GOOGLE_ACCOUNT=$(cat google_account.json)" \
  --set-env-vars "SITE_URL=${SITE_URL:-https://emiliepommier.fr}" \
  --set-env-vars "ADMIN_PASSWORD=${ADMIN_PASSWORD:?ADMIN_PASSWORD est requis}" \
  --set-secrets "FIREBASE_SERVICE_ACCOUNT=projects/${PROJECT}/secrets/firebase-service-account:latest" \
  --set-secrets "DEEPSEEK_API_KEY=projects/${PROJECT}/secrets/deepseek-api-key:latest" \
  --allow-unauthenticated

URL="$(gcloud run services describe "${SERVICE}" --region "${REGION}" --format='value(status.url)')"
echo
echo "==> Service déployé : ${URL}"
echo "    Health : ${URL}/api/health"
echo "    Espace patient : ${URL}/api/patient/health"
