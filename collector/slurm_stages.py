"""Stages of a Slurm job that is not run by Nextflow (HPC@HU).

run-with-node-sampler.sh writes process-samples.tsv: at every sample, one
line per distinct command line in the job's process tree with its CPU time
so far and its memory. From these lines:

1. Each sampling interval is given to the program that used the most CPU in
   it (idle intervals join the stage before them).
2. Consecutive intervals of the same program form a segment. Segments that
   are shorter than two sampling intervals or 1% of the job join a
   neighbour: the one with the same program on both sides, otherwise the
   shorter one. So a short helper program (a mesh generator during case
   preparation, a blip during a long solver run) joins the stage around it,
   while a short preparation before a long simulation stays a stage.
3. Each remaining segment is a stage, with its start, end, CPU time, peak
   memory and a share of the job's energy.

Stage names are chosen by the user. A name is proposed for every stage; the
user confirms or changes it when publishing, and the names are kept per
workflow (a stage names file), so later runs of the same workflow use the
same names without asking again. A stage named "-" joins the stage before
it; stages given the same name next to each other become one stage.
"""
import os
from pathlib import Path
import re
import statistics
import sys

MIN_STAGE_FRACTION = 0.01  # a stage is at least 1% of the sampled time ...
MIN_STAGE_INTERVALS = 2  # ... and at least two sampling intervals long
MAX_STAGES = 12
IDLE_CPU_FRACTION = 0.05  # interval with less than 5% of one CPU in use = idle

PYTHON = re.compile(r"^python[0-9.]*$")
SHELLS = {"bash", "sh", "dash", "zsh", "ksh"}
SCRIPT_RUNNERS = {"Rscript", "perl", "ruby", "node", "julia", "octave", "octave-cli"}

# Programs whose purpose is known: proposed name = purpose (program).
KNOWN_PROGRAMS = {
    "blockMesh": "Mesh generation", "snappyHexMesh": "Mesh refinement", "extrudeMesh": "Mesh extrusion",
    "checkMesh": "Mesh check", "decomposePar": "Domain decomposition", "reconstructPar": "Result reconstruction",
    "setFields": "Initial fields", "mapFields": "Field mapping", "foamToVTK": "Conversion to VTK",
    "wmake": "Build", "make": "Build", "cmake": "Build configuration", "ninja": "Build",
    "gcc": "Compilation", "g++": "Compilation", "cc1": "Compilation", "cc1plus": "Compilation",
    "gfortran": "Compilation", "f951": "Compilation", "nvcc": "Compilation", "ld": "Linking",
    "tar": "Archive", "gzip": "Compression", "pigz": "Compression", "zstd": "Compression", "xz": "Compression",
    "bzip2": "Compression", "rsync": "Data copy", "cp": "Data copy", "rclone": "Data transfer",
    "wget": "Download", "curl": "Download", "pip": "Package installation", "pip3": "Package installation",
}


def read_process_samples(path):
    """{epoch: {(comm, command_line): (process_count, cpu_seconds, rss_kb)}}, sorted by time."""
    samples = {}
    for line in Path(path).read_text(errors="replace").splitlines():
        fields = line.split("\t")
        if len(fields) < 6:
            continue
        try:
            stamp, count, cpu, rss = float(fields[0]), int(fields[1]), float(fields[2]), int(fields[3])
        except ValueError:
            continue
        group = (fields[4], "\t".join(fields[5:]))
        samples.setdefault(stamp, {})[group] = (count, cpu, rss)
    return dict(sorted(samples.items()))


def _after_options(tokens, takes_value=()):
    """First token after the options (skipping the values of options in takes_value)."""
    i = 1
    while i < len(tokens):
        token = tokens[i]
        if token in takes_value:
            i += 2
        elif token.startswith("-"):
            i += 1
        else:
            return token
    return None


def command_key(comm, command_line):
    """The program a process runs: script or module for interpreters, else the executable."""
    tokens = command_line.split()
    if not tokens:
        return comm or "unknown"
    exe = os.path.basename(tokens[0])
    if PYTHON.match(exe):
        for i, token in enumerate(tokens[1:], 1):
            if token == "-m" and i + 1 < len(tokens):
                return tokens[i + 1]
            if token == "-c":
                return "python -c"
        script = _after_options(tokens, ("-W", "-X", "-Q"))
        return os.path.basename(script) if script else "python"
    if exe in SHELLS:
        if "-c" in tokens[1:]:
            return exe + " -c"
        script = _after_options(tokens, ("-o", "-O"))
        return os.path.basename(script) if script else exe
    if exe == "java":
        if "-jar" in tokens:
            i = tokens.index("-jar")
            if i + 1 < len(tokens):
                return os.path.basename(tokens[i + 1])
        main = _after_options(tokens, ("-cp", "-classpath", "--class-path", "-p", "--module-path"))
        return main.split(".")[-1] if main else "java"
    if exe in SCRIPT_RUNNERS:
        script = _after_options(tokens, ("-e", "-I"))
        return os.path.basename(script) if script else exe
    return exe or comm or "unknown"


def propose_name(key):
    """Readable name for a program: 'harvesterPilotRun' -> 'Harvester pilot run'."""
    if key in KNOWN_PROGRAMS:
        return f"{KNOWN_PROGRAMS[key]} ({key})"
    if key == "python -c":
        return "Python inline code"
    if key.endswith(" -c"):
        return "Shell commands"
    text = re.sub(r"\.(py|sh|bash|R|r|jl|pl|rb|js|jar|m)$", "", key)
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text)
    text = re.sub(r"[._\-/]+", " ", text).strip()
    words = text.split()
    if not words:
        return key
    words = [words[0][:1].upper() + words[0][1:]] + [w if w.isupper() else w.lower() for w in words[1:]]
    return " ".join(words)


def _intervals(samples):
    """CPU used by each program in each sampling interval."""
    times = list(samples)
    intervals = []
    for t0, t1 in zip(times, times[1:]):
        before, after = samples[t0], samples[t1]
        by_key = {}
        for group, (_, cpu, _) in after.items():
            previous = before.get(group)
            delta = cpu - previous[1] if previous else cpu
            if delta > 0:
                key = command_key(*group)
                by_key[key] = by_key.get(key, 0.0) + delta
        total = sum(by_key.values())
        busy = total >= IDLE_CPU_FRACTION * (t1 - t0)
        intervals.append(dict(start=t0, end=t1, cpu=total, by_key=by_key,
                              key=max(by_key, key=by_key.get) if busy else None,
                              rss_kb=sum(rss for _, _, rss in after.values())))
    return intervals


def _merge_runs(segments):
    merged = []
    for seg in segments:
        if merged and merged[-1]["key"] == seg["key"]:
            merged[-1]["intervals"] += seg["intervals"]
        else:
            merged.append(dict(key=seg["key"], intervals=list(seg["intervals"])))
    return merged


def _length(seg):
    return seg["intervals"][-1]["end"] - seg["intervals"][0]["start"]


def _smooth(segments, min_length, keep=()):
    """Join segments shorter than min_length to a neighbour, shortest first.

    Segments of a program in keep (already a named stage of the workflow)
    stay, however short.
    """
    segments = _merge_runs(segments)
    while len(segments) > 1:
        short = [i for i, seg in enumerate(segments) if _length(seg) < min_length and seg["key"] not in keep]
        if not short:
            break
        i = min(short, key=lambda j: _length(segments[j]))
        prev = segments[i - 1] if i > 0 else None
        nxt = segments[i + 1] if i + 1 < len(segments) else None
        if prev and nxt and prev["key"] == nxt["key"]:
            target = prev
        elif prev and nxt:
            target = prev if _length(prev) <= _length(nxt) else nxt
        else:
            target = prev or nxt
        segments[i] = dict(key=target["key"], intervals=segments[i]["intervals"])
        segments = _merge_runs(segments)
    return segments


def detect_stages(samples, min_fraction=MIN_STAGE_FRACTION, max_stages=MAX_STAGES, keep=()):
    """Stages found in process samples; [] if there are fewer than two.

    keep: programs that are already named stages of the workflow; their parts
    stay stages even when shorter than the minimum, so that the runs of one
    workflow get the same stages whatever their length.
    """
    intervals = _intervals(samples)
    if not intervals:
        return []
    # Idle intervals join the stage before them (at the start: the stage after them).
    first_key = next((iv["key"] for iv in intervals if iv["key"]), None)
    if first_key is None:
        return []
    current = first_key
    for iv in intervals:
        current = iv["key"] or current
        iv["stage_key"] = current
    window = intervals[-1]["end"] - intervals[0]["start"]
    step = statistics.median(iv["end"] - iv["start"] for iv in intervals)
    min_length = max(MIN_STAGE_INTERVALS * step, min_fraction * window)
    segments = [dict(key=iv["stage_key"], intervals=[iv]) for iv in intervals]
    keep = set(keep)
    segments = _smooth(segments, min_length, keep)
    while len(segments) > max_stages:
        min_length *= 1.5
        segments = _smooth(segments, min_length, keep if len(keep) < max_stages else ())
    if len(segments) < 2:
        return []
    seen = {}
    stages = []
    for seg in segments:
        seen[seg["key"]] = seen.get(seg["key"], 0) + 1
        ivs = seg["intervals"]
        stages.append(dict(
            key=seg["key"] if seen[seg["key"]] == 1 else f"{seg['key']}#{seen[seg['key']]}",
            program=seg["key"], start=ivs[0]["start"], end=ivs[-1]["end"],
            observed_cpu=sum(iv["cpu"] for iv in ivs),
            rss_kb_peak=max(iv["rss_kb"] for iv in ivs),
            programs=_top_programs(ivs)))
    return stages


def _top_programs(intervals):
    totals = {}
    for iv in intervals:
        for key, cpu in iv["by_key"].items():
            totals[key] = totals.get(key, 0.0) + cpu
    return [k for k, _ in sorted(totals.items(), key=lambda kv: -kv[1])[:3]]


def proposal(stage):
    name = propose_name(stage["program"])
    part = stage["key"].rpartition("#")[2] if "#" in stage["key"] else ""
    return f"{name}, part {part}" if part else name


# ---- stage names file --------------------------------------------------------

def default_names_file(workflow_uri, root=None):
    slug = re.sub(r"[^a-z0-9]+", "-", re.split(r"[/#]", workflow_uri.rstrip("/#"))[-1].lower()).strip("-")
    root = Path(root) if root else Path.home() / ".fonda-vivo" / "stage-names"
    return root / f"{slug or 'workflow'}.tsv"


def named_programs(path):
    """Programs that have a stage name (not '-') in the stage names file."""
    return {key.split("#")[0] for key, name in read_names(path).items() if name != "-"}


def read_names(path):
    names = {}
    path = Path(path)
    if path.exists():
        for line in path.read_text().splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            key, _, name = line.partition("\t")
            if key.strip() and name.strip():
                names[key.strip()] = name.strip()
    return names


def write_names(path, workflow_uri, names):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"# Stage names of the workflow {workflow_uri}",
             "# One line per stage: program<TAB>name. Name '-' joins the stage before it.",
             "# The same name for neighbouring stages makes them one stage. Edit freely."]
    lines += [f"{key}\t{name}" for key, name in names.items()]
    path.write_text("\n".join(lines) + "\n")


def _fmt(seconds):
    seconds = round(seconds)
    if seconds < 120:
        return f"{seconds} s"
    if seconds < 7200:
        return f"{seconds / 60:.0f} min"
    return f"{seconds / 3600:.1f} h"


def _table(stages, names, proposals, stream):
    total = sum(st["observed_cpu"] for st in stages) or 1.0
    print("Stages found from the job's processes:", file=stream)
    for i, st in enumerate(stages, 1):
        name = names.get(st["key"])
        shown = name if name else proposals[st["key"]] + "   (proposed)"
        share = 100 * st["observed_cpu"] / total
        share = "<1" if 0 < share < 0.5 else f"{share:.0f}"
        print(f"  {i}. {shown}\n     {_fmt(st['end'] - st['start'])}, {share}% of the "
              f"CPU time; programs: {', '.join(st['programs']) or st['program']}", file=stream)


def resolve_names(stages, names_file, workflow_uri, mode, stdin=None, stream=None):
    """Give every stage a name: from the names file, from the user (mode 'ask') or a proposal ('propose').

    Returns the stages with 'name' set, after joining stages named '-' and
    neighbours with the same name. Raises ValueError when names are missing
    and nobody can be asked.
    """
    stdin = stdin or sys.stdin
    stream = stream or sys.stderr
    names = read_names(names_file)
    proposals = {st["key"]: proposal(st) for st in stages}
    missing = [st for st in stages if st["key"] not in names]
    _table(stages, names, proposals, stream)
    if missing and mode == "ask":
        if not stdin.isatty():
            lines = "\n".join(f"{st['key']}\t{proposals[st['key']]}" for st in missing)
            raise ValueError(
                f"stage names are not confirmed yet. Run the command in a terminal to be asked, "
                f"or add these lines to {names_file} (program<TAB>name), then publish again:\n{lines}")
        print("Confirm the stage names. Press Enter to accept the proposal, type another name, "
              "or '-' to join the stage before it.", file=stream)
        for st in missing:
            i = stages.index(st) + 1
            stream.write(f"  Stage {i} [{proposals[st['key']]}]: ")
            stream.flush()
            answer = stdin.readline()
            if not answer:
                raise ValueError("no answer; stage names were not saved")
            answer = answer.strip()
            if answer == "-" and i == 1:
                print("    The first stage cannot join a stage before it; the proposal is used.", file=stream)
                answer = ""
            names[st["key"]] = answer or proposals[st["key"]]
        write_names(names_file, workflow_uri, names)
        print(f"Stage names saved in {names_file}; later runs of this workflow use them without asking.",
              file=stream)
    elif missing:
        print(f"Stage names are proposals. When you publish you will be asked to confirm them "
              f"(they are then kept in {names_file}).", file=stream)
    for st in stages:
        st["name"] = names.get(st["key"], proposals[st["key"]])
        st["confirmed"] = st["key"] in names
    return _combine(stages)


def _combine(stages):
    combined = []
    for st in stages:
        if combined and (st["name"] == "-" or st["name"] == combined[-1]["name"]):
            last = combined[-1]
            last["end"] = st["end"]
            last["observed_cpu"] += st["observed_cpu"]
            last["rss_kb_peak"] = max(last["rss_kb_peak"], st["rss_kb_peak"])
            last["programs"] = list(dict.fromkeys(last["programs"] + st["programs"]))[:3]
        else:
            combined.append(dict(st))
    names = [st["name"] for st in combined]
    if len(set(names)) != len(names):
        raise ValueError("two stages that are not next to each other have the same name: "
                         + ", ".join(sorted({n for n in names if names.count(n) > 1}))
                         + ". Give them different names (for example 'part 1', 'part 2').")
    return combined if len(combined) >= 2 else []


def measure(stages, job_cpu_seconds, energy_joules, fraction=None):
    """CPU time, energy and memory of each stage, scaled to the job's totals.

    CPU: the sampled CPU time of the stage, scaled so that the stages add up
    to Slurm's TotalCPU of the job. Energy: for a job with the whole node the
    stage's share of the node power over time (fraction), otherwise its share
    of the job's CPU time.
    """
    observed = sum(st["observed_cpu"] for st in stages)
    for st in stages:
        cpu_share = st["observed_cpu"] / observed if observed > 0 else (st["end"] - st["start"]) / (
            stages[-1]["end"] - stages[0]["start"])
        st["cpu_seconds"] = job_cpu_seconds * cpu_share
        st["cpu_share"] = cpu_share
    if fraction is not None:
        shares = [max(fraction(st["start"], st["end"]), 0.0) for st in stages]
        total = sum(shares)
        shares = [s / total for s in shares] if total > 0 else [st["cpu_share"] for st in stages]
    else:
        shares = [st["cpu_share"] for st in stages]
    for st, share in zip(stages, shares):
        st["energy_share"] = share
        st["energy_joules"] = energy_joules * share
        st["memory_peak_gb"] = st["rss_kb_peak"] * 1024 / 1e9
    return stages
