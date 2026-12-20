#!/usr/bin/env bash
# shellcheck shell=bash
# ============================================================================
#  qemu-smoke-resolve.sh - find the AngelOS! ISO artifact to boot in QEMU
#
#  Inputs (environment):
#    GH_TOKEN                 GitHub token with actions:read (GITHUB_TOKEN)
#    REPO                     owner/repo
#    EVENT_NAME               github.event_name
#    INPUT_RUN_ID             workflow_dispatch input run_id (optional)
#    INPUT_ARTIFACT           workflow_dispatch input iso_artifact (default angelos-x-iso)
#    INPUT_URL                workflow_dispatch input iso_url (optional)
#    INPUT_ARTIFACT_ID        workflow_dispatch input artifact_id (optional; downloads that artifact via the GitHub API)
#    WORKFLOW_RUN_ID          github.event.workflow_run.id (workflow_run only)
#    WORKFLOW_RUN_CONCLUSION  github.event.workflow_run.conclusion
#    OUT_DIR                  output directory (default qemu-smoke-out)
#    SUMMARY_TITLE            heading prefix for the SKIP summary (default "QEMU smoke test")
#    SKIP_LABEL               prefix for the serial.log skip line (default "SKIP boot")
#
#  Also used by .github/workflows/screenshots.yml (tools/screenshots.py).
#
#  Outputs (GITHUB_OUTPUT and stdout):
#    skip=true|false, mode=artifact|artifact-id|url, run_id, artifact, artifact_id, iso_url, reason
#  When no ISO is available the script writes a SKIP summary and exits 0.
# ============================================================================
set -uo pipefail

OUT_DIR=${OUT_DIR:-qemu-smoke-out}
ARTIFACT=${INPUT_ARTIFACT:-angelos-x-iso}
REPO=${REPO:-}
SUMMARY_TITLE=${SUMMARY_TITLE:-QEMU smoke test}
SKIP_LABEL=${SKIP_LABEL:-SKIP boot}
API=https://api.github.com

mkdir -p "$OUT_DIR"

emit() {
  local key=$1 value=$2
  echo "$key=$value"
  if [[ -n ${GITHUB_OUTPUT:-} ]]; then
    printf '%s=%s\n' "$key" "$value" >> "$GITHUB_OUTPUT"
  fi
}

write_skip() {
  local reason=$1
  echo "SKIP: $reason"
  echo "$SKIP_LABEL: $reason" > "$OUT_DIR/serial.log"
  {
    echo "## $SUMMARY_TITLE - SKIP"
    echo ""
    echo "**Result:** SKIP - no ISO artifact is available to boot."
    echo ""
    echo "- Reason: $reason"
    echo "- Wanted artifact: \`$ARTIFACT\`"
    echo "- Next step: build the ISO first (ISO build workflow / branch \`feat/iso-ci\`, artifact \`angelos-x-iso\`)."
    echo "  Then re-run this workflow with \`run_id\` set to the ISO build run, or with an empty \`run_id\`"
    echo "  to use the latest non-expired \`$ARTIFACT\` artifact, or pass a direct \`iso_url\`."
  } > "$OUT_DIR/skip-summary.md"
  emit skip true
  emit mode skip
  emit run_id ""
  emit artifact "$ARTIFACT"
  emit artifact_id ""
  emit iso_url ""
  emit reason "$reason"
  exit 0
}

api() {
  curl -fsS --max-time 30 \
    -H "Authorization: Bearer ${GH_TOKEN:-}" \
    -H "Accept: application/vnd.github+json" \
    -H "X-GitHub-Api-Version: 2022-11-28" \
    "${API}$1"
}

# --- direct URL input ---------------------------------------------------------
if [[ -n ${INPUT_URL:-} ]]; then
  echo "Using ISO from direct URL input."
  emit skip false
  emit mode url
  emit run_id ""
  emit artifact ""
  emit artifact_id ""
  emit iso_url "$INPUT_URL"
  emit reason "direct iso_url input"
  exit 0
fi

if [[ -z $REPO ]]; then
  write_skip "REPO is not set; cannot look up the ISO artifact."
fi

# --- direct artifact ID input -------------------------------------------------
if [[ -n ${INPUT_ARTIFACT_ID:-} ]]; then
  echo "Using ISO artifact ID $INPUT_ARTIFACT_ID from the GitHub API."
  if ! resp=$(api "/repos/$REPO/actions/artifacts/$INPUT_ARTIFACT_ID"); then
    write_skip "Could not query artifact ID $INPUT_ARTIFACT_ID in $REPO (API error)."
  fi
  aid_name=$(jq -r '.name // empty' <<<"$resp")
  aid_expired=$(jq -r '.expired // false' <<<"$resp")
  aid_run=$(jq -r '.workflow_run.id // empty' <<<"$resp")
  aid_size=$(jq -r '.size_in_bytes // 0' <<<"$resp")
  if [[ -z $aid_name || $aid_expired == true ]]; then
    write_skip "Artifact ID $INPUT_ARTIFACT_ID is not available in $REPO (name: ${aid_name:-none}, expired: ${aid_expired})."
  fi
  echo "Found artifact '$aid_name' (ID $INPUT_ARTIFACT_ID, run ${aid_run:-unknown}, ${aid_size} bytes)."
  emit skip false
  emit mode artifact-id
  emit run_id "$aid_run"
  emit artifact "$aid_name"
  emit artifact_id "$INPUT_ARTIFACT_ID"
  emit iso_url ""
  emit reason "artifact $aid_name (ID $INPUT_ARTIFACT_ID) from run ${aid_run:-unknown}"
  exit 0
fi

# --- determine the source run -------------------------------------------------
RUN_ID=""
if [[ ${EVENT_NAME:-} == workflow_run ]]; then
  if [[ ${WORKFLOW_RUN_CONCLUSION:-} != success ]]; then
    write_skip "workflow_run ${WORKFLOW_RUN_ID:-?} of iso-build concluded '${WORKFLOW_RUN_CONCLUSION:-unknown}' (not success)."
  fi
  RUN_ID=${WORKFLOW_RUN_ID:-}
  if [[ -z $RUN_ID ]]; then
    write_skip "workflow_run event without run id."
  fi
elif [[ -n ${INPUT_RUN_ID:-} ]]; then
  RUN_ID=$INPUT_RUN_ID
else
  echo "No run_id given; looking up the latest artifact named '$ARTIFACT' in $REPO."
  if ! resp=$(api "/repos/$REPO/actions/artifacts?name=$ARTIFACT&per_page=50"); then
    write_skip "Could not query GitHub artifacts for $REPO (API error)."
  fi
  if ! jq -e '(.artifacts // []) | length > 0' <<<"$resp" >/dev/null 2>&1; then
    write_skip "No artifact named '$ARTIFACT' exists in $REPO yet (the ISO build has not published one)."
  fi
  pick=$(jq -r '[.artifacts[] | select(.expired == false)]
        | sort_by(.created_at) | reverse | .[0]
        | if . == null then "" else "\(.workflow_run.id)\t\(.name)" end' <<<"$resp")
  if [[ -z $pick ]]; then
    write_skip "Artifact '$ARTIFACT' exists in $REPO but all copies are expired."
  fi
  RUN_ID=${pick%%$'\t'*}
  ARTIFACT=${pick#*$'\t'}
fi

# --- verify the artifact in that run ------------------------------------------
echo "Checking artifacts of run $RUN_ID for '$ARTIFACT'."
if ! resp=$(api "/repos/$REPO/actions/runs/$RUN_ID/artifacts?per_page=100"); then
  write_skip "Could not list artifacts of run $RUN_ID (API error)."
fi
name=$(jq -r --arg a "$ARTIFACT" \
  '[.artifacts[] | select(.name == $a and .expired == false)][0].name // empty' <<<"$resp")
if [[ -z $name ]]; then
  other=$(jq -r '[.artifacts[] | select(.expired == false) | .name] | join(", ")' <<<"$resp")
  write_skip "Run $RUN_ID has no unexpired artifact named '$ARTIFACT' (found: ${other:-none}). The ISO build may still be running or failed."
fi

echo "Found artifact '$name' in run $RUN_ID."
emit skip false
emit mode artifact
emit run_id "$RUN_ID"
emit artifact "$name"
emit artifact_id ""
emit iso_url ""
emit reason "artifact $name from run $RUN_ID"
