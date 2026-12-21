#!/usr/bin/env bash
set -Eeuo pipefail

PITR_OPERATION_ID="${PITR_OPERATION_ID:-}"
DRILL_ROOT="${DRILL_ROOT:-}"
EXPECTED_DRILL_ROOT="/var/lib/mvn-postgres-pitr/logical-restore-drills"

log() {
  printf '[restore-drill] %s\n' "$*"
}

(( EUID == 0 )) || { echo "logical restore cleanup requires root" >&2; exit 2; }
[[ "${PITR_OPERATION_ID}" =~ ^[0-9a-f]{32}$ ]] || {
  echo "PITR_OPERATION_ID must be a guarded operation ID" >&2
  exit 2
}
[[ "${DRILL_ROOT}" == "${EXPECTED_DRILL_ROOT}" ]] || {
  echo "DRILL_ROOT is not the reviewed logical restore state root" >&2
  exit 2
}

RUN_ID="${PITR_OPERATION_ID}"
CONTAINER="mvn-logical-restore-${RUN_ID}"
DRILL_DIR="${DRILL_ROOT}/${RUN_ID}"

inspect_object() {
  local name="$1"
  local output=""
  local output_lower=""

  output="$(docker inspect "${name}" 2>&1)" && return 0
  output_lower="$(printf '%s' "${output}" | LC_ALL=C tr '[:upper:]' '[:lower:]')"
  case "${output_lower}" in
    *"no such object"* | *"no such container"*) return 1 ;;
    *) log "cleanup_error=container_inspect_failed name=${name}"; return 2 ;;
  esac
}

labels_match() {
  local name="$1"
  local labels=""

  labels="$(docker inspect --format '{{ index .Config.Labels "com.mvn.purpose" }}|{{ index .Config.Labels "com.mvn.pitr.operation" }}' "${name}" 2>/dev/null)" || return 1
  [[ "${labels}" == "api-restore-drill|${RUN_ID}" ]]
}

cleanup_failed=false
if inspect_object "${CONTAINER}"; then
  if ! labels_match "${CONTAINER}"; then
    log "cleanup_error=container_label_mismatch container=${CONTAINER}"
    cleanup_failed=true
  elif ! docker rm -fv "${CONTAINER}" >/dev/null 2>&1; then
    log "cleanup_error=container_remove_failed container=${CONTAINER}"
    cleanup_failed=true
  fi
elif [[ "$?" -eq 2 ]]; then
  cleanup_failed=true
fi

if inspect_object "${CONTAINER}"; then
  log "cleanup_error=container_still_exists container=${CONTAINER}"
  cleanup_failed=true
elif [[ "$?" -eq 2 ]]; then
  cleanup_failed=true
fi
[[ "${cleanup_failed}" == "false" ]] || exit 1
if [[ -e "${DRILL_DIR}" || -L "${DRILL_DIR}" ]]; then
  exec /usr/bin/python3 -I /usr/local/sbin/mvn_postgres_pitr_operation_cleanup.py remove-files "${RUN_ID}"
fi
