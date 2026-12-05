"""Settings (parameters) and input files of a Slurm job (HPC@HU).

Where the values come from, without the user listing them a second time:

1. Command lines: the options (--name value, --name=value, --flag) of every
   program the job ran, read from process-samples.tsv (written by
   run-with-node-sampler.sh).
2. Configuration files named in VIVO_PARAMETER_FILES: copied to the evidence
   folder when the job started; JSON, TOML, YAML, INI or name=value lines.
   Nested keys become dotted names (solver.tmax).
3. collector/slurm/vivo-param NAME VALUE [UNIT] [MEANING], called by the job,
   for values that appear nowhere else.

A value that contains the Slurm job ID or the evidence folder changes with
every run (a run ID, an output folder). It is not shown and not used to
compare runs.

Which settings the run page shows, with unit and meaning, is decided once per
workflow by the user and kept in a parameters file of the workflow, like the
stage names. Hidden settings still count when runs are compared: the run's
configuration ID is a checksum of all its settings and input files.
"""
import configparser
import hashlib
import json
import os
from pathlib import Path
import re
import sys

import slurm_stages

try:
    import tomllib
except ImportError:  # Python < 3.11
    tomllib = None

MAX_SHOWN_VALUE = 200
# Command-line lengths at which run-with-node-sampler.sh cuts a line (older versions: 300).
TRUNCATED_LENGTHS = (300, 4000)


# ---- command lines -------------------------------------------------------------

def _start_index(tokens, program):
    for i, token in enumerate(tokens):
        if i and (token == program or os.path.basename(token) == program):
            return i + 1
    return 1


def _is_number(text):
    return re.fullmatch(r"-?[0-9.]+(e-?[0-9]+)?", text, re.I) is not None


def command_options(comm, command_line):
    """(program, [(name, value)]) of the long options of one command line."""
    program = slurm_stages.command_key(comm, command_line)
    if program.endswith(" -c"):
        return program, []
    tokens = command_line.split()
    if len(command_line) in TRUNCATED_LENGTHS:
        tokens = tokens[:-1]  # the sampler cut the line: the last word may be incomplete
    options = []
    i = _start_index(tokens, program)
    while i < len(tokens):
        token = tokens[i]
        if token.startswith("--") and len(token) > 2:
            name = token[2:]
            if "=" in name:
                name, value = name.split("=", 1)
            elif i + 1 < len(tokens) and (not tokens[i + 1].startswith("-") or _is_number(tokens[i + 1])):
                value = tokens[i + 1]
                i += 1
            else:
                value = "on"
            options.append((name, value))
        i += 1
    return program, options


def from_command_lines(samples):
    """Settings from the options of every program in process samples."""
    seen = set()
    found = []
    for row in samples.values():
        for comm, command_line in row:
            if (comm, command_line) in seen:
                continue
            seen.add((comm, command_line))
            program, options = command_options(comm, command_line)
            for name, value in options:
                found.append(dict(name=name, value=value, source=program))
    return found


# ---- configuration files ------------------------------------------------------

def _flatten(value, prefix=""):
    if isinstance(value, dict):
        items = []
        for key, item in value.items():
            items += _flatten(item, f"{prefix}.{key}" if prefix else str(key))
        return items
    if isinstance(value, list):
        if all(not isinstance(v, (dict, list)) for v in value):
            return [(prefix, ", ".join(_scalar(v) for v in value))]
        return [(prefix, json.dumps(value, sort_keys=True, separators=(",", ":")))]
    return [(prefix, _scalar(value))]


def _scalar(value):
    if value is True:
        return "true"
    if value is False:
        return "false"
    if value is None:
        return "null"
    return str(value)


def _simple_yaml(text):
    """Nested 'key: value' mappings (no lists, no anchors) for systems without PyYAML."""
    result, stack = [], []
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#") or ":" not in line:
            continue
        indent = len(line) - len(line.lstrip())
        key, _, value = line.strip().partition(":")
        value = value.split(" #")[0].strip().strip("'\"")
        while stack and stack[-1][0] >= indent:
            stack.pop()
        name = ".".join([k for _, k in stack] + [key.strip()])
        if value:
            result.append((name, value))
        else:
            stack.append((indent, key.strip()))
    return result


def read_parameter_file(path):
    """[(name, value)] of a configuration file."""
    path = Path(path)
    text = path.read_text(errors="replace")
    suffix = path.suffix.lower()
    if suffix == ".json":
        return _flatten(json.loads(text))
    if suffix == ".toml" and tomllib:
        return _flatten(tomllib.loads(text))
    if suffix in (".yaml", ".yml"):
        try:
            import yaml
            return _flatten(yaml.safe_load(text) or {})
        except ImportError:
            return _simple_yaml(text)
    if suffix in (".ini", ".cfg", ".conf"):
        parser = configparser.ConfigParser(interpolation=None)
        parser.optionxform = str
        parser.read_string(text if text.lstrip().startswith("[") else "[DEFAULT]\n" + text)
        items = [(k, v) for k, v in parser.defaults().items()]
        for section in parser.sections():
            items += [(f"{section}.{k}", v) for k, v in parser.items(section, raw=True)
                      if k not in parser.defaults()]
        return items
    items = []
    for line in text.splitlines():
        line = re.sub(r"^\s*export\s+", "", line).strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        value = value.split(" #")[0].strip().strip("'\"")
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", name.strip()):
            items.append((name.strip(), value))
    return items


def read_input_files(evidence):
    """Rows of input-files.tsv: role, path, bytes (None = missing), sha256 (None = not hashed), copy."""
    path = Path(evidence) / "input-files.tsv"
    rows = []
    if path.exists():
        for line in path.read_text(errors="replace").splitlines():
            fields = line.split("\t")
            if len(fields) != 5:
                continue
            role, name, size, digest, copy = fields
            rows.append(dict(role=role, path=name, bytes=int(size) if size.isdigit() else None,
                             sha256=digest if re.fullmatch(r"[0-9a-f]{64}", digest) else None,
                             copy=None if copy == "-" else copy))
    return rows


def from_parameter_files(evidence, inputs):
    found = []
    for row in inputs:
        if row["role"] != "parameters":
            continue
        if not row["copy"]:
            print(f"WARNING: configuration file {row['path']} was not found or too large when the job started; "
                  "its settings are left out.", file=sys.stderr)
            continue
        try:
            items = read_parameter_file(Path(evidence) / row["copy"])
        except (ValueError, OSError, configparser.Error) as exc:
            print(f"WARNING: configuration file {row['path']} could not be read ({exc}); its settings are left out.",
                  file=sys.stderr)
            continue
        found += [dict(name=n, value=v, source=os.path.basename(row["path"])) for n, v in items if n]
    return found


def from_vivo_param(evidence):
    path = Path(evidence) / "parameters.tsv"
    found = []
    if path.exists():
        for line in path.read_text(errors="replace").splitlines():
            fields = (line.split("\t") + ["", "", ""])[:4]
            if fields[0].strip():
                found.append(dict(name=fields[0].strip(), value=fields[1].strip(), source="vivo-param",
                                  unit=fields[2].strip(), meaning=fields[3].strip()))
    return found


# ---- all settings of a run ------------------------------------------------------

def collect(evidence, job_id, samples=None):
    """All settings of the run: list of dicts (name, value, source, run_specific)."""
    evidence = Path(evidence)
    if samples is None:
        process_file = evidence / "process-samples.tsv"
        samples = slurm_stages.read_process_samples(process_file) if process_file.exists() else {}
    inputs = read_input_files(evidence)
    raw = from_command_lines(samples) + from_parameter_files(evidence, inputs) + from_vivo_param(evidence)
    merged = {}
    for item in raw:
        name = item["name"]
        if name in merged and merged[name]["value"] != item["value"]:
            if merged[name]["source"] == item["source"]:
                values = merged[name]["value"].split(" | ")
                if item["value"] not in values:
                    merged[name]["value"] = " | ".join(values + [item["value"]])
                continue
            name = f"{name} ({item['source']})"
        merged.setdefault(name, dict(item, name=name))
    marker = re.compile(rf"(?<![0-9]){re.escape(str(job_id))}(?![0-9])") if job_id else None
    for item in merged.values():
        value = item["value"]
        item["run_specific"] = bool((marker and marker.search(value)) or str(evidence) in value
                                    or "vivo-evidence" in value)
    return list(merged.values()), inputs


def configuration_id(parameters, inputs):
    """Checksum of all settings (except run-specific ones) and input file contents."""
    lines = sorted(f"{p['name']}={p['value']}" for p in parameters if not p["run_specific"])
    lines += sorted(f"file:{os.path.basename(r['path'])}={r['sha256']}" for r in inputs if r["sha256"])
    if not lines:
        return None
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16]


# ---- which settings are shown (per workflow) ---------------------------------------

def default_settings_file(workflow_uri, root=None):
    root = Path(root) if root else Path.home() / ".fonda-vivo" / "parameters"
    return slurm_stages.default_names_file(workflow_uri, root)


def read_settings(path):
    """{name: dict(show, unit, meaning)} from the workflow's parameters file."""
    settings = {}
    path = Path(path)
    if path.exists():
        for line in path.read_text().splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            fields = (line.split("\t") + ["", "", ""])[:4]
            if fields[0].strip() and fields[1].strip() in ("show", "hide"):
                settings[fields[0].strip()] = dict(show=fields[1].strip() == "show", unit=fields[2].strip(),
                                                   meaning=fields[3].strip())
    return settings


def write_settings(path, workflow_uri, settings):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"# Settings of the workflow {workflow_uri} shown on its run pages",
             "# One line per setting: name<TAB>show|hide<TAB>unit<TAB>meaning. Edit freely.",
             "# Hidden settings are not shown but still count when runs are compared."]
    lines += [f"{name}\t{'show' if s['show'] else 'hide'}\t{s['unit']}\t{s['meaning']}" for name, s in settings.items()]
    path.write_text("\n".join(lines) + "\n")


def _short(value):
    return value if len(value) <= 60 else value[:57] + "..."


def _numbers(text, count):
    chosen = set()
    for part in text.replace(",", " ").split():
        if re.fullmatch(r"\d+-\d+", part):
            a, b = (int(x) for x in part.split("-"))
            chosen.update(range(min(a, b), max(a, b) + 1))
        elif part.isdigit():
            chosen.add(int(part))
        else:
            raise ValueError(f"'{part}' is not a number")
    if any(n < 1 or n > count for n in chosen):
        raise ValueError(f"numbers must be between 1 and {count}")
    return chosen


def resolve(parameters, settings_file, workflow_uri, mode, stdin=None, stream=None):
    """Set 'show', 'unit' and 'meaning' of every setting; ask for new ones in mode 'ask'."""
    stdin = stdin or sys.stdin
    stream = stream or sys.stderr
    settings = read_settings(settings_file)
    regular = [p for p in parameters if not p["run_specific"]]
    new = [p for p in regular if p["name"] not in settings]
    print("Settings of the run (from command lines, configuration files and vivo-param):", file=stream)
    for i, p in enumerate(parameters, 1):
        if p["run_specific"]:
            state = "changes every run: not shown, not compared"
        elif p["name"] in settings:
            state = "shown" if settings[p["name"]]["show"] else "hidden"
        else:
            state = "new"
        print(f"  {i:2}. {p['name']} = {_short(p['value'])}   [{p['source']}; {state}]", file=stream)
    if new and mode == "ask":
        if not stdin.isatty():
            lines = "\n".join(f"{p['name']}\tshow\t\t" for p in new)
            raise ValueError(
                "the settings to show are not confirmed yet. Run the command in a terminal to be asked, or add "
                f"these lines to {settings_file} (name<TAB>show|hide<TAB>unit<TAB>meaning), then publish again:\n"
                + lines)
        numbered = {parameters.index(p) + 1: p for p in new}
        while True:
            stream.write("New settings: " + ", ".join(str(n) for n in numbered) + ".\n"
                         "Numbers of the new settings NOT to show on the run page (for example: 3 7-9), "
                         "Enter = show all: ")
            stream.flush()
            answer = stdin.readline()
            if not answer:
                raise ValueError("no answer; settings were not saved")
            try:
                hidden = _numbers(answer, len(parameters))
                break
            except ValueError as exc:
                print(f"    {exc}; try again.", file=stream)
        stream.write(f"Add units and meanings for the shown settings now? y = yes, Enter = no "
                     f"(you can also add them later in {settings_file}): ")
        stream.flush()
        details = stdin.readline().strip().lower() in ("y", "yes", "j", "ja")
        for number, p in numbered.items():
            entry = dict(show=number not in hidden, unit=p.get("unit", ""), meaning=p.get("meaning", ""))
            if details and entry["show"]:
                stream.write(f"  {p['name']} = {_short(p['value'])}: unit [{entry['unit']}]: ")
                stream.flush()
                entry["unit"] = stdin.readline().strip() or entry["unit"]
                stream.write(f"  {p['name']}: meaning [{entry['meaning']}]: ")
                stream.flush()
                entry["meaning"] = stdin.readline().strip() or entry["meaning"]
            settings[p["name"]] = entry
        write_settings(settings_file, workflow_uri, settings)
        print(f"Saved in {settings_file}; later runs of this workflow ask only for new settings.", file=stream)
    elif new:
        print(f"New settings are shown by default. When you publish you will be asked which to hide "
              f"(kept in {settings_file}).", file=stream)
    for p in parameters:
        entry = settings.get(p["name"], dict(show=True, unit=p.get("unit", ""), meaning=p.get("meaning", "")))
        p["show"] = entry["show"] and not p["run_specific"]
        p["unit"] = entry["unit"] or p.get("unit", "")
        p["meaning"] = entry["meaning"] or p.get("meaning", "")
    return parameters


def parameter_text(p):
    value = p["value"] if len(p["value"]) <= MAX_SHOWN_VALUE else p["value"][:MAX_SHOWN_VALUE - 3] + "..."
    text = f"{p['name']} = {value}"
    if p.get("unit"):
        text += f" {p['unit']}"
    if p.get("meaning"):
        text += f" ({p['meaning']})"
    return text


def _size(n):
    for unit in ("B", "kB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1000


def input_file_text(row):
    if row["bytes"] is None:
        return f"{row['path']} (missing when the job started)"
    kind = "configuration file, " if row["role"] == "parameters" else ""
    digest = f"SHA-256 {row['sha256']}" if row["sha256"] else "too large to checksum"
    return f"{row['path']} ({kind}{_size(row['bytes'])}, {digest})"
