"""What the workflow page says about a new workflow (HPC@HU).

Written on the workflow page with the first published run (when
WORKFLOW_LABEL is set), or again with --update-workflow:

  purpose             rm:purpose and dcterms:description (one or two sentences)
  subprojects         rm:subproject           (FONDA subprojects, from VIVO)
  research field      rm:researchField        (one field, from VIVO: the "Field" list of the Workflows page)
  application domain  rm:applicationDomain    (one domain, from VIVO)
  publications        rm:usedInPublication and rm:describesSoftwareExecution
  code link           rm:workflowCodeLink     (CODE_REPO_URL)
  languages           rm:language             (LANGUAGE_URIS)

Purpose, subprojects, field, domain and publications come from the settings
file (WORKFLOW_DESCRIPTION, SUBPROJECT_URIS, RESEARCH_FIELD_URI,
APPLICATION_DOMAIN_URI, PUBLICATION_URIS) or are asked when publishing; the answers are kept in
~/.fonda-vivo/workflows/<workflow>.tsv. The lists of subprojects and domains
are read from VIVO's public list service, so new entries appear without a
change here.
"""
import json
from pathlib import Path
import re
import sys
import urllib.parse
import urllib.request

import slurm_stages

VIVO = "https://vivo-fonda.hu-berlin.de/vivo"
SUBPROJECT_CLASS = "https://fonda.hu-berlin.de/vocab#Subproject"
DOMAIN_CLASS = "http://example.org/ontology/run-metadata#ApplicationDomain"
FIELD_CLASS = "http://example.org/ontology/run-metadata#ResearchField"
KEYS = ("purpose", "subprojects", "research_field", "application_domain", "publications")


def default_file(workflow_uri, root=None):
    root = Path(root) if root else Path.home() / ".fonda-vivo" / "workflows"
    return slurm_stages.default_names_file(workflow_uri, root)


def read(path):
    info = {}
    path = Path(path)
    if path.exists():
        for line in path.read_text().splitlines():
            if line.startswith("#") or "\t" not in line:
                continue
            key, _, value = line.partition("\t")
            if key in KEYS:
                info[key] = value.strip()
    return info


def write(path, workflow_uri, info):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"# Workflow page of {workflow_uri}",
             "# purpose<TAB>text; subprojects / publications<TAB>addresses separated by commas;",
             "# research_field, application_domain<TAB>one address. An empty value means none. Edit freely."]
    lines += [f"{key}\t{info.get(key, '')}" for key in KEYS]
    path.write_text("\n".join(lines) + "\n")


def vivo_list(class_uri, base=VIVO, opener=urllib.request.urlopen):
    """[(uri, label)] of all individuals of a class, from VIVO's public list service; None if unreachable."""
    found, page = [], 1
    while True:
        query = urllib.parse.urlencode({"getRenderedSearchIndividualsByVClass": "1", "vclassId": class_uri,
                                        "page": str(page)})
        try:
            with opener(f"{base}/dataservice?{query}", timeout=30) as response:
                data = json.loads(response.read().decode("utf-8"))
        except (OSError, ValueError):
            return None
        items = data.get("individuals") or []
        found += [(i["URI"], i.get("label") or i.get("name") or i["URI"]) for i in items if i.get("URI")]
        total = int(data.get("totalCount") or 0)
        if not items or len(found) >= total:
            break
        page += 1
    unique = dict(found)
    return sorted(unique.items(), key=lambda item: item[1].lower())


def _choose(stdin, stream, prompt, options, many):
    """Numbers from a list; returns the chosen addresses. Enter = none; an address can be typed too."""
    for i, (_, label) in enumerate(options, 1):
        print(f"  {i:2}. {label}", file=stream)
    while True:
        stream.write(prompt)
        stream.flush()
        answer = stdin.readline()
        if not answer:
            raise ValueError("no answer; the workflow page details were not saved")
        answer = answer.strip()
        if not answer:
            return []
        chosen, wrong = [], []
        for part in re.split(r"[,\s]+", answer):
            if part.isdigit() and 1 <= int(part) <= len(options):
                chosen.append(options[int(part) - 1][0])
            elif part.startswith(("http://", "https://")):
                chosen.append(part)
            else:
                wrong.append(part)
        if wrong or (len(chosen) > 1 and not many):
            print(f"    Give {'numbers' if many else 'one number'} from the list"
                  f"{' or VIVO addresses' if many else ''}; try again.", file=stream)
            continue
        return list(dict.fromkeys(chosen))


def resolve(info_file, workflow_uri, preset, mode, new_workflow, stdin=None, stream=None, lists=None):
    """The workflow page details: preset settings, then the saved file, then questions (mode 'ask')."""
    stdin = stdin or sys.stdin
    stream = stream or sys.stderr
    info = read(info_file)
    for key in KEYS:
        if preset.get(key):
            info[key] = preset[key]
    if not new_workflow:
        return info
    missing = [key for key in KEYS if key not in info]
    if not missing:
        return info
    if mode != "ask":
        print("The workflow page is new: when you publish you will be asked for its purpose, subprojects, "
              "research field, application domain and publications (or set WORKFLOW_DESCRIPTION, "
              "SUBPROJECT_URIS, RESEARCH_FIELD_URI, APPLICATION_DOMAIN_URI, PUBLICATION_URIS).", file=stream)
        return info
    if not stdin.isatty():
        print(f"NOTE: the workflow page is published without {', '.join(missing)}: no terminal to ask. "
              f"Fill in {info_file} and publish with --update-workflow.", file=stream)
        return info
    lists = lists or {}
    print("The workflow page is new. Describe the workflow (Enter = leave empty; can be added later):",
          file=stream)
    if "purpose" in missing:
        stream.write("  Purpose (one or two sentences: what the workflow does and why): ")
        stream.flush()
        line = stdin.readline()
        if not line:
            raise ValueError("no answer; the workflow page details were not saved")
        info["purpose"] = line.strip()
    for key, class_uri, label, many in (("subprojects", SUBPROJECT_CLASS, "FONDA subprojects", True),
                                        ("research_field", FIELD_CLASS, "Research fields", False),
                                        ("application_domain", DOMAIN_CLASS, "Application domains", False)):
        if key not in missing:
            continue
        options = lists.get(key)
        if options is None:
            options = vivo_list(class_uri)
        if not options:
            print(f"  {label}: the list could not be read from VIVO. Type VIVO addresses or press Enter.",
                  file=stream)
            options = []
        else:
            print(f"  {label}:", file=stream)
        what = "research field" if key == "research_field" else "application domain"
        prompt = ("  Numbers of the subprojects (for example: 2 5), Enter = none: " if many else
                  f"  Number of the {what}, Enter = none (missing: e-mail the administrator): ")
        info[key] = ",".join(_choose(stdin, stream, prompt, options, many))
    if "publications" in missing:
        while True:
            stream.write("  Publications in VIVO that use this workflow (address after 'uri=' on the "
                         "publication page; several separated by commas), Enter = none: ")
            stream.flush()
            line = stdin.readline()
            if not line:
                raise ValueError("no answer; the workflow page details were not saved")
            parts = [urllib.parse.unquote(p.strip()) for p in line.split(",") if p.strip()]
            if all(p.startswith(("http://", "https://")) for p in parts):
                info["publications"] = ",".join(parts)
                break
            print("    Addresses start with http:// or https://; try again.", file=stream)
    write(info_file, workflow_uri, info)
    print(f"Saved in {info_file}.", file=stream)
    return info


def split(value):
    return [v.strip() for v in (value or "").split(",") if v.strip()]
