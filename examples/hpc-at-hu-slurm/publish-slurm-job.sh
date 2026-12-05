#!/usr/bin/env bash
# Collect and publish one finished HPC@HU Slurm job. Run on the login node.
# Usage: publish-slurm-job.sh JOB_ID [--dry-run] [--visibility public|logged-in|private] [--no-stages] [--no-parameters] [--update-workflow]
# Settings come from ~/.fonda-vivo/slurm.env (see README.md).
# --visibility: who may see the run page in VIVO; default RUN_VISIBILITY of slurm.env.
# --no-stages: publish without stages. Otherwise the stages found in the job's
#   processes are shown; a dry run proposes their names, publishing asks you to
#   confirm names that are not yet in the stage names file of the workflow
#   (STAGE_NAMES_FILE, default ~/.fonda-vivo/stage-names/<workflow>.tsv).
# --update-workflow: write the workflow page details again (purpose,
#   subprojects, research field, application domain, publications, code link,
#   languages). They are written with the first run (WORKFLOW_LABEL set) and
#   asked for then, unless WORKFLOW_DESCRIPTION, SUBPROJECT_URIS,
#   RESEARCH_FIELD_URI, APPLICATION_DOMAIN_URI and PUBLICATION_URIS are set; answers are kept in WORKFLOW_INFO_FILE (default
#   ~/.fonda-vivo/workflows/<workflow>.tsv).
# --no-parameters: publish without the run's settings and input files. Otherwise
#   the settings found (command-line options, VIVO_PARAMETER_FILES, vivo-param)
#   are listed; publishing asks once per workflow which of them to show
#   (PARAMETERS_FILE, default ~/.fonda-vivo/parameters/<workflow>.tsv).
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
CONFIG="${FONDA_SLURM_ENV:-$HOME/.fonda-vivo/slurm.env}"
usage() {
  printf 'Usage: %s JOB_ID [--dry-run] [--visibility public|logged-in|private] [--no-stages] [--no-parameters] [--update-workflow]\n' "$0" >&2
  exit 2
}
[[ $# -ge 1 ]] || usage
JOB_ID="$1"
shift
DRY_RUN=0
NO_STAGES=0
NO_PARAMETERS=0
UPDATE_WORKFLOW=0
VISIBILITY_ARG=""
while (($#)); do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    --no-stages) NO_STAGES=1 ;;
    --no-parameters) NO_PARAMETERS=1 ;;
    --update-workflow) UPDATE_WORKFLOW=1 ;;
    --visibility) (($# >= 2)) || usage; VISIBILITY_ARG="$2"; shift ;;
    *) usage ;;
  esac
  shift
done
# shellcheck disable=SC1090
source "$CONFIG"
VISIBILITY="${VISIBILITY_ARG:-${RUN_VISIBILITY:-}}"
case "$VISIBILITY" in
  ""|public|logged-in|private) ;;
  *) printf 'ERROR: visibility must be public, logged-in or private (got: %s)\n' "$VISIBILITY" >&2; exit 2 ;;
esac
: "${WORKFLOW_URI:?set WORKFLOW_URI in $CONFIG}"
EVIDENCE_DIR="${EVIDENCE_ROOT:-$HOME/vivo-evidence}/$JOB_ID"
OUT_DIR="$EVIDENCE_DIR/publication-$(date -u +%Y%m%dT%H%M%SZ)"

collector_args=(--job-id "$JOB_ID" --evidence-dir "$EVIDENCE_DIR" --output-dir "$OUT_DIR"
                --workflow-uri "$WORKFLOW_URI" --run-operator-uri "${RUN_OPERATOR_URI:-}")
[[ -n "${WORKFLOW_LABEL:-}" ]] && collector_args+=(--workflow-label "$WORKFLOW_LABEL")
if [[ "$NO_STAGES" == "1" ]]; then collector_args+=(--no-stages); fi
if [[ "$NO_PARAMETERS" == "1" ]]; then collector_args+=(--no-parameters); fi
if [[ "$UPDATE_WORKFLOW" == "1" ]]; then collector_args+=(--update-workflow); fi
[[ -n "${WORKFLOW_DESCRIPTION:-}" ]] && collector_args+=(--workflow-description "$WORKFLOW_DESCRIPTION")
IFS=',' read -r -a subprojects <<< "${SUBPROJECT_URIS:-}"
for s in "${subprojects[@]}"; do [[ -n "$s" ]] && collector_args+=(--subproject-uri "$s"); done
[[ -n "${APPLICATION_DOMAIN_URI:-}" ]] && collector_args+=(--application-domain-uri "$APPLICATION_DOMAIN_URI")
[[ -n "${RESEARCH_FIELD_URI:-}" ]] && collector_args+=(--research-field-uri "$RESEARCH_FIELD_URI")
IFS=',' read -r -a publications <<< "${PUBLICATION_URIS:-}"
for p in "${publications[@]}"; do [[ -n "$p" ]] && collector_args+=(--publication-uri "$p"); done
[[ -n "${WORKFLOW_INFO_FILE:-}" ]] && collector_args+=(--workflow-info-file "$WORKFLOW_INFO_FILE")
[[ -n "${STAGE_NAMES_FILE:-}" ]] && collector_args+=(--stage-names "$STAGE_NAMES_FILE")
[[ -n "${PARAMETERS_FILE:-}" ]] && collector_args+=(--parameters-file "$PARAMETERS_FILE")
if [[ "$DRY_RUN" == "1" ]]; then collector_args+=(--confirm-stages propose); else collector_args+=(--confirm-stages ask); fi
[[ -n "${RUN_LABEL:-}" ]] && collector_args+=(--run-label "$RUN_LABEL")
[[ -n "${CODE_REPO_URL:-}" ]] && collector_args+=(--code-repo-url "$CODE_REPO_URL")
[[ -n "${GIT_COMMIT:-}" ]] && collector_args+=(--git-commit "$GIT_COMMIT")
IFS=',' read -r -a languages <<< "${LANGUAGE_URIS:-}"
for l in "${languages[@]}"; do [[ -n "$l" ]] && collector_args+=(--language-uri "$l"); done
IFS=',' read -r -a datasets <<< "${INPUT_DATA_URIS:-}"
for d in "${datasets[@]}"; do [[ -n "$d" ]] && collector_args+=(--input-data-uri "$d"); done
IFS=',' read -r -a researchers <<< "${RESPONSIBLE_RESEARCHER_URIS:-}"
for r in "${researchers[@]}"; do [[ -n "$r" ]] && collector_args+=(--responsible-researcher-uri "$r"); done
# Trace archive link saved by archive-slurm-job.sh, if any.
if [[ -s "$EVIDENCE_DIR/trace-archive-url.txt" ]]; then
  collector_args+=(--trace-archive "$(tr -d '\r\n' < "$EVIDENCE_DIR/trace-archive-url.txt")")
fi
# Nextflow runs: candidate logs and traces; the collector uses the ones written during this job.
shopt -s nullglob
if [[ -n "${NEXTFLOW_LAUNCH_DIR:-}" ]]; then
  for f in "$NEXTFLOW_LAUNCH_DIR"/.nextflow.log*; do collector_args+=(--nextflow-log "$f"); done
fi
if [[ -n "${NEXTFLOW_TRACE_GLOB:-}" ]]; then
  for f in ${NEXTFLOW_TRACE_GLOB//\{JOB_ID\}/$JOB_ID}; do collector_args+=(--nextflow-trace "$f"); done
fi
shopt -u nullglob
TOKEN_FILE="$HOME/.fonda-vivo/electricity-maps-token"
if [[ -z "${ELECTRICITY_MAPS_API_TOKEN:-}" && -s "$TOKEN_FILE" ]]; then
  ELECTRICITY_MAPS_API_TOKEN="$(cat "$TOKEN_FILE")"
  export ELECTRICITY_MAPS_API_TOKEN
fi
python3 "$ROOT_DIR/collector/collect_slurm_job_metadata.py" "${collector_args[@]}"

publish_args=("$OUT_DIR/run.ttl" --receipt-file "$OUT_DIR/run.published.json"
              --visibility "$VISIBILITY")
if [[ "$DRY_RUN" == "1" ]]; then
  publish_args+=(--dry-run)
else
  publish_args+=(--email-file "$HOME/.fonda-vivo/email" --password-file "$HOME/.fonda-vivo/password")
fi
python3 "$ROOT_DIR/publisher/publish_vivo.py" "${publish_args[@]}"
if [[ "$DRY_RUN" != "1" ]]; then
  python3 -c 'import json, sys, urllib.parse
run = json.load(open(sys.argv[1]))["run_uri"]
print("VIVO page: https://vivo-fonda.hu-berlin.de/vivo/individual?uri=" + urllib.parse.quote(run, safe=""))' "$OUT_DIR/summary.json"
fi
