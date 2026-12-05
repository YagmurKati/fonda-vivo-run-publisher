#!/usr/bin/env bash
# Run a command inside a Slurm job while sampling the node's CPU use and power.
#
# Usage (inside an sbatch script):
#   collector/slurm/run-with-node-sampler.sh EVIDENCE_DIR -- COMMAND [ARGS...]
#
# Every SAMPLE_INTERVAL seconds (default 10) one line is appended to
# EVIDENCE_DIR/node-samples.tsv:
#   epoch_seconds  node_busy_cpu_seconds  node_cpu_count  node_power_watts
# read from the node's Prometheus exporters (node_exporter :9100 and
# ipmi_exporter :9290). The collector later uses these samples to give the job
# its CPU-time share of the node's IPMI energy.
#
# At the same moments the command's own processes are read from /proc and
# appended to EVIDENCE_DIR/process-samples.tsv, one line per distinct command:
#   epoch_seconds  process_count  cpu_seconds  rss_kb  comm  command_line
# (cpu_seconds: user + system CPU time of those processes so far). During the
# first START_SECONDS (default 60) the processes alone (not the exporters) are
# also read at 1-second steps, so that short start-up phases such as a case
# preparation are seen. The collector
# uses these lines to find the stages of the run (which program used the CPU
# when). The file stays in the evidence directory; only the stage names that
# the user confirms, with their times and totals, are published.
#
# Settings and inputs of the run (optional, set in the job file before this
# script is called):
#   VIVO_PARAMETER_FILES  configuration files the program reads its settings
#                         from (JSON, TOML, YAML, INI or name=value lines),
#                         separated by spaces. They are copied to
#                         EVIDENCE_DIR/parameter-files/ before the command
#                         starts; the collector publishes their values.
#   VIVO_INPUT_FILES      input files (data, meshes, binaries), separated by
#                         spaces; shell patterns are allowed. Their size and
#                         SHA-256 are recorded while the command runs.
# Both are listed in EVIDENCE_DIR/input-files.tsv:
#   role  path  bytes  sha256  copy
# Paths are taken relative to the current directory. Files larger than
# VIVO_HASH_MAX_BYTES (default 20 GB) get their size only.
# The command sees VIVO_EVIDENCE=EVIDENCE_DIR; collector/slurm/vivo-param
# NAME VALUE [UNIT] [MEANING] adds a setting that appears nowhere else.
#
# The command runs as a child of this script. TERM, INT, HUP, USR1 and USR2
# sent to this script (for example Slurm's --signal=B:USR1@...) are passed on
# to it. The command's exit status is returned unchanged.
set -uo pipefail

if [[ $# -lt 3 || "$2" != "--" ]]; then
  printf 'Usage: %s EVIDENCE_DIR -- COMMAND [ARGS...]\n' "$0" >&2
  exit 2
fi
EVIDENCE_DIR="$1"
shift 2

NODE_EXPORTER_URL="${NODE_EXPORTER_URL:-http://localhost:9100/metrics}"
IPMI_EXPORTER_URL="${IPMI_EXPORTER_URL:-http://localhost:9290/metrics}"
SAMPLE_INTERVAL="${SAMPLE_INTERVAL:-10}"
START_SECONDS="${START_SECONDS:-60}"
if ! [[ "$START_SECONDS" =~ ^[0-9]+([.][0-9]+)?$ ]]; then
  printf 'ERROR: START_SECONDS must be a number of seconds (0 = no faster start).\n' >&2
  exit 2
fi
if ! [[ "$SAMPLE_INTERVAL" =~ ^[0-9]+([.][0-9]+)?$ ]] || ! awk -v i="$SAMPLE_INTERVAL" 'BEGIN { exit !(i > 0) }'; then
  printf 'ERROR: SAMPLE_INTERVAL must be a positive number of seconds.\n' >&2
  exit 2
fi

mkdir -p "$EVIDENCE_DIR"
SAMPLES="$EVIDENCE_DIR/node-samples.tsv"
if [[ -e "$SAMPLES" ]]; then
  printf 'ERROR: %s already exists; use a new evidence directory per run.\n' "$SAMPLES" >&2
  exit 2
fi

SAMPLER_TMP="$(mktemp -d)"
PROCESS_SAMPLES="$EVIDENCE_DIR/process-samples.tsv"
CLK_TCK="$(getconf CLK_TCK 2>/dev/null || echo 100)"
PAGE_KB=$(( $(getconf PAGESIZE 2>/dev/null || echo 4096) / 1024 ))
CMD_PID=""

# One line per distinct command line among the command's process tree.
processes() {
  [[ -n "$CMD_PID" ]] || return 0
  ps -e -o pid= -o ppid= -o args= 2>/dev/null | awk -v root="$CMD_PID" -v now="$1" \
      -v tck="$CLK_TCK" -v pkb="$PAGE_KB" '
    { pid = $1; ppid = $2; $1 = ""; $2 = ""; sub(/^ +/, ""); cmd[pid] = $0; kids[ppid] = kids[ppid] " " pid }
    END {
      n = 0; queue[n++] = root; seen[root] = 1
      for (i = 0; i < n; i++) {
        m = split(kids[queue[i]], c, " ")
        for (k = 1; k <= m; k++) if (!(c[k] in seen)) { seen[c[k]] = 1; queue[n++] = c[k] }
      }
      for (i = 0; i < n; i++) {
        p = queue[i]; f = "/proc/" p "/stat"; line = ""
        if ((getline line < f) <= 0) continue
        close(f)
        j = 0
        for (x = length(line); x > 0; x--) if (substr(line, x, 1) == ")") { j = x; break }
        o = index(line, "(")
        if (!j || !o) continue
        comm = substr(line, o + 1, j - o - 1)
        split(substr(line, j + 2), s, " ")
        # fields 14 and 15 (utime, stime) and 24 (rss) of /proc/PID/stat
        cpu = (s[12] + s[13]) / tck
        a = cmd[p]; gsub(/\t/, " ", a); gsub(/\t/, " ", comm)
        if (length(a) > 4000) a = substr(a, 1, 4000)
        key = comm "\t" a
        count[key]++; cpus[key] += cpu; rss[key] += s[22] * pkb
      }
      for (key in count) printf "%s\t%d\t%.2f\t%d\t%s\n", now, count[key], cpus[key], rss[key], key
    }' >> "$PROCESS_SAMPLES" 2>/dev/null
}

sample() {
  local now cpu power ipmi_file ipmi_pid
  now="$(date +%s.%N)"
  processes "$now"
  # Both exporters are read at the same time, so one sample takes as long as
  # the slower of the two (the IPMI query).
  ipmi_file="$SAMPLER_TMP/ipmi.$BASHPID"
  curl -s -m 5 "$IPMI_EXPORTER_URL" > "$ipmi_file" 2>/dev/null &
  ipmi_pid=$!
  cpu="$(curl -s -m 5 "$NODE_EXPORTER_URL" | awk '
    /^node_cpu_seconds_total\{/ {
      mode = $0; sub(/.*mode="/, "", mode); sub(/".*/, "", mode)
      cpu = $0; sub(/.*cpu="/, "", cpu); sub(/".*/, "", cpu)
      cpus[cpu] = 1
      if (mode != "idle" && mode != "iowait") busy += $NF
    }
    END { n = 0; for (c in cpus) n++; if (n) printf "%.3f\t%d", busy, n; else printf "NA\tNA" }')"
  wait "$ipmi_pid" 2>/dev/null
  power="$(awk '
    /^ipmi_dcmi_power_consumption_watts / { dcmi = $NF }
    /^ipmi_power_watts\{/ { sensor = $NF }
    END { if (dcmi != "") print dcmi; else if (sensor != "") print sensor; else print "NA" }' "$ipmi_file" 2>/dev/null)"
  [[ -n "$cpu" ]] || cpu=$'NA\tNA'
  [[ -n "$power" ]] || power="NA"
  printf '%s\t%s\t%s\n' "$now" "$cpu" "$power" >> "$SAMPLES"
}

{
  printf 'slurm_job_id\t%s\n' "${SLURM_JOB_ID:-}"
  printf 'hostname\t%s\n' "$(hostname -s)"
  printf 'sample_interval_seconds\t%s\n' "$SAMPLE_INTERVAL"
  printf 'process_start_interval\t1 s for the first %s s\n' "$START_SECONDS"
  printf 'command_start_epoch\t%s\n' "$(date +%s.%N)"
} > "$EVIDENCE_DIR/job-info.tsv"
"$(dirname "$0")/node-info.sh" > "$EVIDENCE_DIR/node-info.tsv" 2>/dev/null || true

INPUTS="$EVIDENCE_DIR/input-files.tsv"
HASH_MAX="${VIVO_HASH_MAX_BYTES:-20000000000}"
file_line() {  # role path [copy]
  local bytes sum="-"
  bytes="$(stat -L -c %s "$2" 2>/dev/null)" || { printf '%s\t%s\tmissing\t-\t-\n' "$1" "$2"; return; }
  if (( bytes <= HASH_MAX )); then sum="$(sha256sum < "$2" 2>/dev/null | cut -d' ' -f1)"; fi
  printf '%s\t%s\t%s\t%s\t%s\n' "$1" "$2" "$bytes" "${sum:--}" "${3:--}"
}
: > "$INPUTS"
# Configuration files: copied now, before the command can change them.
if [[ -n "${VIVO_PARAMETER_FILES:-}" ]]; then
  mkdir -p "$EVIDENCE_DIR/parameter-files"
  n=0
  set -f; parameter_files=( $VIVO_PARAMETER_FILES ); set +f
  for f in "${parameter_files[@]}"; do
    n=$((n + 1))
    copy="parameter-files/$n-$(basename "$f")"
    if [[ -f "$f" ]] && (( $(stat -L -c %s "$f") <= 10000000 )); then
      cp -p "$f" "$EVIDENCE_DIR/$copy" 2>/dev/null || copy="-"
    else
      copy="-"
    fi
    file_line parameters "$f" "$copy" >> "$INPUTS"
  done
fi
export VIVO_EVIDENCE="$EVIDENCE_DIR"

# The command keeps this script's standard input (a command started with &
# would otherwise read from /dev/null).
"$@" <&0 &
CMD_PID=$!
# Input files are hashed while the command runs (large files take a while).
HASH_PID=""
if [[ -n "${VIVO_INPUT_FILES:-}" ]]; then
  (
    trap - TERM INT HUP USR1 USR2
    set -f; patterns=( $VIVO_INPUT_FILES ); set +f
    shopt -s nullglob
    for pattern in "${patterns[@]}"; do
      matches=( $pattern )
      if (( ${#matches[@]} == 0 )); then printf 'input\t%s\tmissing\t-\t-\n' "$pattern"; fi
      for f in "${matches[@]}"; do [[ -f "$f" ]] && file_line input "$f"; done
    done
  ) >> "$INPUTS" &
  HASH_PID=$!
fi
for signal in TERM INT HUP USR1 USR2; do
  trap "kill -s $signal \"\$CMD_PID\" 2>/dev/null" "$signal"
done

# Fixed rhythm: each sample starts SAMPLE_INTERVAL after the previous one
# started. If a sample takes longer than the interval, the next one follows
# immediately.
first_sample_start="$(date +%s.%N)"
sample
(
  trap - TERM INT HUP USR1 USR2
  next="$first_sample_start"
  while :; do
    read -r next pause < <(awk -v n="$next" -v i="$SAMPLE_INTERVAL" -v t="$(date +%s.%N)" \
      'BEGIN { n += i; if (n < t) n = t; printf "%.6f %.6f\n", n, n - t }')
    sleep "$pause"
    sample
  done
) &
SAMPLER_PID=$!
# The job's processes alone, at 1-second steps during the first START_SECONDS
# (skipped where a regular sample falls).
START_PID=""
if awk -v f="$START_SECONDS" -v i="$SAMPLE_INTERVAL" 'BEGIN { exit !(f > 0 && i > 1) }'; then
  (
    trap - TERM INT HUP USR1 USR2
    k=1
    while awk -v k="$k" -v f="$START_SECONDS" 'BEGIN { exit !(k < f) }'; do
      read -r pause < <(awk -v s="$first_sample_start" -v k="$k" -v t="$(date +%s.%N)" \
        'BEGIN { p = s + k - t; printf "%.6f\n", (p > 0 ? p : 0) }')
      sleep "$pause"
      if awk -v k="$k" -v i="$SAMPLE_INTERVAL" 'BEGIN { r = k % i; exit !(r > 0.3 && r < i - 0.3) }'; then
        processes "$(date +%s.%N)"
      fi
      k=$((k + 1))
    done
  ) &
  START_PID=$!
fi

# wait returns early when a signal arrives; wait again until the command ends.
while :; do
  wait "$CMD_PID"
  STATUS=$?
  kill -0 "$CMD_PID" 2>/dev/null || break
done

kill "$SAMPLER_PID" ${START_PID:+"$START_PID"} 2>/dev/null
wait "$SAMPLER_PID" ${START_PID:+"$START_PID"} 2>/dev/null
sample
[[ -n "$HASH_PID" ]] && wait "$HASH_PID" 2>/dev/null
rm -rf "$SAMPLER_TMP"
{
  printf 'command_end_epoch\t%s\n' "$(date +%s.%N)"
  printf 'command_exit_status\t%s\n' "$STATUS"
} >> "$EVIDENCE_DIR/job-info.tsv"
exit "$STATUS"
