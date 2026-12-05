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
# (cpu_seconds: user + system CPU time of those processes so far). The collector
# uses these lines to find the stages of the run (which program used the CPU
# when). The file stays in the evidence directory; only the stage names that
# the user confirms, with their times and totals, are published.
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
        if (length(a) > 300) a = substr(a, 1, 300)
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
  printf 'command_start_epoch\t%s\n' "$(date +%s.%N)"
} > "$EVIDENCE_DIR/job-info.tsv"
"$(dirname "$0")/node-info.sh" > "$EVIDENCE_DIR/node-info.tsv" 2>/dev/null || true

# The command keeps this script's standard input (a command started with &
# would otherwise read from /dev/null).
"$@" <&0 &
CMD_PID=$!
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

# wait returns early when a signal arrives; wait again until the command ends.
while :; do
  wait "$CMD_PID"
  STATUS=$?
  kill -0 "$CMD_PID" 2>/dev/null || break
done

kill "$SAMPLER_PID" 2>/dev/null
wait "$SAMPLER_PID" 2>/dev/null
sample
rm -rf "$SAMPLER_TMP"
{
  printf 'command_end_epoch\t%s\n' "$(date +%s.%N)"
  printf 'command_exit_status\t%s\n' "$STATUS"
} >> "$EVIDENCE_DIR/job-info.tsv"
exit "$STATUS"
