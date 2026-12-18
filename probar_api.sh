#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 1 || $# -gt 2 ]]; then
  echo "Uso: $0 <API_INVOKE_URL> [IMAGE_ID]"
  echo "Ejemplo: $0 https://abc123def.execute-api.us-east-1.amazonaws.com/prod 1"
  exit 1
fi

BASE_URL="${1%/}"
IMAGE_ID="${2:-img_test_01}"
ENDPOINT="${BASE_URL}/clasificaciones"

echo "============================================================"
echo "Prueba 1: Solicitud válida (POST ${ENDPOINT})"
echo "Cuerpo: {\"image_id\": \"${IMAGE_ID}\"}"
echo "============================================================"

RESP_1_FULL="$(curl -i -sS -w "\nHTTP_STATUS:%{http_code}" \
  -X POST "${ENDPOINT}" \
  -H "Content-Type: application/json" \
  -d "{\"image_id\": \"${IMAGE_ID}\"}")"

HTTP_CODE_1="$(printf '%s\n' "${RESP_1_FULL}" | awk -F: '/^HTTP_STATUS:/{print $2}')"
RESP_1_DISPLAY="$(printf '%s\n' "${RESP_1_FULL}" | sed '/^HTTP_STATUS:/d')"
RESP_1_BODY="$(printf '%s\n' "${RESP_1_DISPLAY}" | awk 'found{print} /^\r?$/{found=1}')"

printf '%s\n\n' "${RESP_1_DISPLAY}"

if [[ "${HTTP_CODE_1}" == "202" ]]; then
  echo "[OK] Código HTTP recibido: ${HTTP_CODE_1} (esperado 202)"
  TASK_ID="$(python3 -c 'import json,sys; d=json.loads(sys.stdin.read()); print(d.get("task_id",""))' <<< "${RESP_1_BODY}" 2>/dev/null || true)"
  if [[ -n "${TASK_ID}" ]]; then
    echo "[INFO] task_id obtenido: ${TASK_ID}"
    echo "[INFO] Filtro exacto para CloudWatch Logs / Logs Insights:"
    echo "       \"${TASK_ID}\""
  fi
else
  echo "[ERROR] Código HTTP recibido: ${HTTP_CODE_1} (se esperaba 202)"
fi

echo ""
echo "============================================================"
echo "Prueba 2: Solicitud sin image_id (POST ${ENDPOINT})"
echo "Cuerpo: {}"
echo "============================================================"

RESP_2_FULL="$(curl -i -sS -w "\nHTTP_STATUS:%{http_code}" \
  -X POST "${ENDPOINT}" \
  -H "Content-Type: application/json" \
  -d "{}")"

HTTP_CODE_2="$(printf '%s\n' "${RESP_2_FULL}" | awk -F: '/^HTTP_STATUS:/{print $2}')"
RESP_2_DISPLAY="$(printf '%s\n' "${RESP_2_FULL}" | sed '/^HTTP_STATUS:/d')"

printf '%s\n\n' "${RESP_2_DISPLAY}"

if [[ "${HTTP_CODE_2}" == "400" ]]; then
  echo "[OK] Código HTTP recibido: ${HTTP_CODE_2} (esperado 400)"
else
  echo "[ERROR] Código HTTP recibido: ${HTTP_CODE_2} (se esperaba 400)"
fi
