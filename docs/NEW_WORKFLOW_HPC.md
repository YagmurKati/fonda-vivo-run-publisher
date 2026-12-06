# Publish the runs of a new workflow from HPC@HU

For FONDA members with a VIVO self-editor account. The first published run
creates the workflow page in VIVO; later runs are added to it.

- Only jobs submitted as in C1 can be published. Finished jobs cannot be added.
- Part A: once per person. Part B: once per workflow. Part C: every run.
- Run all commands on the HPC@HU login node.
- In every new terminal: `module load python/3.12.9-gcc14.2.0`.
- Replace every `<...>` with your value. Do not type the `<...>` itself.

## Your values

| Placeholder | Meaning | Example |
| --- | --- | --- |
| `<WORK>` | your Lustre folder for the publisher | `/lustre/physik/katiyagm/fonda` |
| `<VIVO-EMAIL>` | e-mail of your VIVO account, exactly as in VIVO | `name@example.org` |
| `<PERSON-URI>` | your person address in VIVO (A5) | `https://fonda.hu-berlin.de/?page_id=2066#YagmurKati` |
| `<GITHUB-USER>` | GitHub user name | `YagmurKati` |
| `<GITHUB-EMAIL>` | e-mail of your GitHub account | |
| `<REPO>` | code repository name on GitHub | `harvester-openfoam-verification` |
| `<CODE-DIR>` | code folder on the cluster | `/lustre/physik/katiyagm/turbulance/harvester-B-damping-retry/openfoam-verification` |
| `<TITLE>` | workflow title: what it does | `Energy harvesting from turbulence with a damped 2D body` |
| `<SHORT-NAME>` | title in small letters, `a-z 0-9 -` only | `turbulence-energy-harvesting-2d-body` |
| `<RESULTS-DIR>` | folder for results and Slurm output | `.../harvester-B-damping-retry/vivo-test` |

## Requirements

- One Slurm job on one node. No array jobs.
- Job runs at least about 1 minute (shorter: B4, `SAMPLE_INTERVAL=1`).
- Code in a GitHub repository (public or private).
- Any language or program. Stages are found automatically; you name them once (C4).

## Part A: once per person

### A1. Connect the cluster to GitHub

```bash
git config --global user.name "<YOUR NAME>"
git config --global user.email "<GITHUB-EMAIL>"
ls ~/.ssh/id_ed25519.pub 2>/dev/null || ssh-keygen -t ed25519 -C "<GITHUB-EMAIL>" -f ~/.ssh/id_ed25519
cat ~/.ssh/id_ed25519.pub
```

Passphrase: Enter twice.

github.com → your picture → Settings → SSH and GPG keys → New SSH key.
Title `HPC@HU`, type Authentication Key, key = the printed line
(`ssh-ed25519 ...`) → Add SSH key.

```bash
ssh -T git@github.com
```

Answer `yes`. Expected: `Hi <GITHUB-USER>! You've successfully authenticated`.

### A2. Get the publisher

```bash
mkdir -p <WORK> && cd <WORK>
git clone https://github.com/YagmurKati/fonda-vivo-run-publisher.git
cd fonda-vivo-run-publisher
module load python/3.12.9-gcc14.2.0
python3 -m unittest tests.test_slurm_collector tests.test_slurm_stages
```

Last line must be `OK`. Already cloned: `cd <WORK>/fonda-vivo-run-publisher && git pull`.

### A3. Store your VIVO login

```bash
mkdir -p ~/.fonda-vivo && chmod 700 ~/.fonda-vivo
printf '%s' '<VIVO-EMAIL>' > ~/.fonda-vivo/email
cat ~/.fonda-vivo/email; echo
```

Run this line alone. Type the password (do not paste), Enter. Nothing is shown.

```bash
read -rs -p "VIVO password for $(cat ~/.fonda-vivo/email): " p && printf '%s' "$p" > ~/.fonda-vivo/password; unset p; echo
chmod 600 ~/.fonda-vivo/*
```

Check. Type the password again; must print `SAME`:

```bash
read -rs -p "Password of the VIVO account $(cat ~/.fonda-vivo/email): " p; echo; [ "$p" = "$(cat ~/.fonda-vivo/password)" ] && echo SAME || echo DIFFERENT; unset p
```

Test the login (sends no data; run as is):

```bash
curl -s -w '\nHTTP %{http_code}\n' -X POST https://vivo-fonda.hu-berlin.de/vivo/api/sparqlUpdate \
  --data-urlencode "email@$HOME/.fonda-vivo/email" \
  --data-urlencode "password@$HOME/.fonda-vivo/password"
```

| Answer | Meaning |
| --- | --- |
| `No 'update' parameter.` `HTTP 400` | OK |
| `email/password combination is not valid` | wrong password or e-mail: repeat A3 |
| `Account is not authorized` | e-mail [yagmur.kati@hu-berlin.de](mailto:yagmur.kati@hu-berlin.de) |

### A4. Electricity Maps token (optional, for carbon values)

```bash
read -rs -p 'Electricity Maps token: ' t && printf '%s' "$t" > ~/.fonda-vivo/electricity-maps-token; unset t; echo
chmod 600 ~/.fonda-vivo/electricity-maps-token
```

Without it, runs have no carbon values.

### A5. Find your person address

1. Log in at https://vivo-fonda.hu-berlin.de → account menu → My profile.
2. Copy the browser address after `uri=`.
3. Replace `%3A`→`:`, `%2F`→`/`, `%3F`→`?`, `%3D`→`=`, `%23`→`#`.

Example: `...uri=https%3A%2F%2Ffonda.hu-berlin.de%2F%3Fpage_id%3D2066%23YagmurKati`
→ `https://fonda.hu-berlin.de/?page_id=2066#YagmurKati`.

Co-responsible researchers: same, from their profile pages. No "My profile":
e-mail [yagmur.kati@hu-berlin.de](mailto:yagmur.kati@hu-berlin.de).

## Part B: once per workflow

### B1. Put the code on GitHub

github.com → New repository → name `<REPO>` → Public or Private → README,
.gitignore, license unticked → Create repository.

Private: only people you add (Settings → Collaborators) can open the code link.

Code not yet in Git:

```bash
cd <CODE-DIR>
git status 2>&1 | head -1          # must say "not a git repository"
du -sh * | sort -h | tail          # find large folders
```

Add environments, results and large data (GitHub refuses files over 100 MB)
to `.gitignore`:

```bash
cat >> .gitignore <<'EOF'
.venv/
__pycache__/
*.pyc
*.out
results/
EOF
git init -b main
git add .
git status --short                 # no results, data, passwords or tokens
git commit -m "First version"
git remote add origin git@github.com:<GITHUB-USER>/<REPO>.git
git push -u origin main
```

Code already on GitHub: `git clone git@github.com:<GITHUB-USER>/<REPO>.git`,
or check the folder with `git remote -v`.

Everything that changes between runs (scripts, settings, sources) must be in
the repository.

### B2. Choose title and address

- `<TITLE>`: what the workflow does, not a file name.
- Address: `http://example.org/vivo-import/run-metadata/workflow/<SHORT-NAME>`

Check it is free: open
`https://vivo-fonda.hu-berlin.de/vivo/individual?uri=http%3A%2F%2Fexample.org%2Fvivo-import%2Frun-metadata%2Fworkflow%2F<SHORT-NAME>`.
"Individual not found" = free. Otherwise choose another short name (or, if it
is your workflow, keep it and leave `WORKFLOW_LABEL` empty in B3).

### B3. Settings file of the workflow

```bash
cat > ~/.fonda-vivo/<SHORT-NAME>.env <<'EOF'
WORKFLOW_URI="http://example.org/vivo-import/run-metadata/workflow/<SHORT-NAME>"
WORKFLOW_LABEL="<TITLE>"
RUN_LABEL="<TITLE>"
RUN_OPERATOR_URI="<PERSON-URI>"
RESPONSIBLE_RESEARCHER_URIS="<PERSON-URI>"
CODE_REPO_URL="https://github.com/<GITHUB-USER>/<REPO>"
GIT_COMMIT="$(cat "$HOME/vivo-evidence/$JOB_ID/git-commit.txt" 2>/dev/null || true)"
LANGUAGE_URIS="http://example.org/vivo-import/run-metadata/language/python"
INPUT_DATA_URIS=""
RUN_VISIBILITY=""
EOF
chmod 600 ~/.fonda-vivo/<SHORT-NAME>.env
cat ~/.fonda-vivo/<SHORT-NAME>.env
```

Keep `<<'EOF'` with quotes and the `GIT_COMMIT` line as written.

| Setting | Value |
| --- | --- |
| `WORKFLOW_LABEL` | `<TITLE>`; empty after the first run (C5) |
| `RUN_LABEL` | usually `<TITLE>` |
| `RUN_OPERATOR_URI` | you |
| `RESPONSIBLE_RESEARCHER_URIS` | everyone responsible |
| `LANGUAGE_URIS` | languages of the code (list below) |
| `INPUT_DATA_URIS` | input datasets already in VIVO, else empty |
| `RUN_VISIBILITY` | empty = everyone; `logged-in`; `private` = only you |

Several values: comma-separated addresses, no spaces: `"<URI-1>,<URI-2>"`.

Languages: `http://example.org/vivo-import/run-metadata/language/` + one of
`c-cpp csharp cuda fortran go groovy haskell java javascript julia kotlin lua
matlab perl python r rust scala shell sql typescript`. Missing: e-mail
[yagmur.kati@hu-berlin.de](mailto:yagmur.kati@hu-berlin.de).

Workflow engine: none for scripts or programs started by the job (Slurm is not
an engine). Nextflow only, add:

```bash
NEXTFLOW_LAUNCH_DIR="<folder the job runs nextflow in>"
NEXTFLOW_TRACE_GLOB="<path>/results-{JOB_ID}/pipeline_info/execution_trace_*.txt"
```

### B4. Job files

Publish the real computation. If it normally runs as an array, a long job or
with requeue, make one single job:

- one value per varied parameter, one seed;
- for a test: shorter end time or fewer steps;
- no `--array`, `--requeue`, `--signal`;
- results in `<RESULTS-DIR>` (keep folder names the code requires).

Put all run settings in `vivo-run.sh`, not on the `sbatch` line, so the
recorded commit contains them.

`<CODE-DIR>/cluster/vivo-run.sh`:

```bash
#!/bin/bash
set -eo pipefail
module load <MODULES>
<SETTINGS, e.g. tmax=100 seed=31>
<COMMANDS, e.g. python3 scripts/run_case.py --end-time "$tmax" ...>
```

`<CODE-DIR>/cluster/vivo-run.sbatch`:

```bash
#!/bin/bash
#SBATCH --job-name=<SHORT-NAME>
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=<CPUS>
#SBATCH --mem=<MEMORY>
#SBATCH --time=<HH:MM:SS>
#SBATCH --output=<RESULTS-DIR>/slurm-%j.out
set -eo pipefail
CODE=<CODE-DIR>
PUBLISHER=<WORK>/fonda-vivo-run-publisher

EVIDENCE="$HOME/vivo-evidence/$SLURM_JOB_ID"
mkdir -p "$EVIDENCE"
cd "$CODE"
git diff --quiet HEAD || { echo "Uncommitted changes: commit and push first" >&2; exit 1; }
git rev-parse HEAD > "$EVIDENCE/git-commit.txt"

export VIVO_PARAMETER_FILES=""   # configuration files, if any
export VIVO_INPUT_FILES=""       # input files, if any
"$PUBLISHER/collector/slurm/run-with-node-sampler.sh" "$EVIDENCE" -- bash "$CODE/cluster/vivo-run.sh"
```

- Fill `VIVO_PARAMETER_FILES` and `VIVO_INPUT_FILES`: see [Settings and input files](#settings-and-input-files).
- Everything runs inside `run-with-node-sampler.sh`. VIVO refuses a run whose
  samples cover less than 90% of the job.
- `--time`: from an earlier run (`sacct -j <OLD-JOB-ID> -X --format=Elapsed`),
  scaled to the new length, times 2. A `TIMEOUT` job is published as failed.
- Jobs under about 5 minutes: add `export SAMPLE_INTERVAL=1` before the last line.
- Add your usual `#SBATCH` lines (account, partition, GPUs).

```bash
mkdir -p <RESULTS-DIR>
cd <CODE-DIR>
git add cluster/vivo-run.sh cluster/vivo-run.sbatch
git commit -m "Job for VIVO runs"
git push
```

## Part C: every run

### C1. Commit, push, submit

```bash
cd <CODE-DIR>
git add -A
git commit -m "<what changed>"     # "nothing to commit" is fine
git push
git status --short                 # must print nothing
JOB=$(sbatch --parsable cluster/vivo-run.sbatch); echo "$JOB"
```

Note the job ID. New terminal: `JOB=<JOB-ID>`.

### C2. Check the job

```bash
squeue -j "$JOB"                   # header only = finished
sacct -j "$JOB" -X --format=JobID,State,Elapsed,NodeList
ls ~/vivo-evidence/$JOB/
```

`State` = `COMPLETED`. Folder contains `git-commit.txt job-info.tsv
node-info.tsv node-samples.tsv process-samples.tsv`. Otherwise read
`<RESULTS-DIR>/slurm-$JOB.out`.

### C3. Dry run

```bash
cd <WORK>/fonda-vivo-run-publisher
module load python/3.12.9-gcc14.2.0
export FONDA_SLURM_ENV=~/.fonda-vivo/<SHORT-NAME>.env
examples/hpc-at-hu-slurm/publish-slurm-job.sh "$JOB" --dry-run
```

Sends nothing. Must end with `TTL validated`, no `ERROR` or `WARNING`
(`NOTE: the job shared its node` is normal). It lists the stages: decide their
names now ([Stages](#stages)).

Check what will be written:

```bash
grep -E "rdfs:label|gitCommit|codeCommitLink|rm:language|runOperator|responsibleResearcher" \
  "$(ls -d ~/vivo-evidence/$JOB/publication-*/run.ttl | tail -1)"
```

### C4. Publish

```bash
examples/hpc-at-hu-slurm/publish-slurm-job.sh "$JOB"
```

First run asks, in order:

1. stage names ([Stages](#stages));
2. settings to hide, units, meanings ([Settings and input files](#settings-and-input-files));
3. workflow page details ([The workflow page](#the-workflow-page)).

Later runs reuse the answers and ask only for new items. Expected end:

```text
HTTP 200
VIVO page: https://vivo-fonda.hu-berlin.de/vivo/individual?uri=...
```

Publishing the same job again replaces it. Options: `--no-stages`,
`--visibility private|logged-in`.

### C5. After the first run only

```bash
sed -i 's/^WORKFLOW_LABEL=.*/WORKFLOW_LABEL=""/' ~/.fonda-vivo/<SHORT-NAME>.env
```

### C6. Check in VIVO

Open the `VIVO page` link. Check: title, run by, stages, settings, input
files, configuration ID, commit link, workflow link. Workflow list:
https://vivo-fonda.hu-berlin.de/vivo/workflows.

To change the title or values already on the workflow page: e-mail
[yagmur.kati@hu-berlin.de](mailto:yagmur.kati@hu-berlin.de) with the workflow address.

## Settings and input files

The run page shows the run's settings, input files (with SHA-256) and a
**configuration ID**. Same ID = same settings and inputs = comparable runs.

The workflow page averages all runs. To compare one configuration only,
untick the other runs in "values per run".

Where settings come from:

| Your code reads settings from | You do |
| --- | --- |
| command-line options (`--damping 0.005`, `--tmax=100`) | nothing, read automatically |
| a config file (JSON, TOML, YAML, INI, `name=value`) | `export VIVO_PARAMETER_FILES="config/run.json"` in the job file (several: space-separated) |
| a value set only inside a script | in `vivo-run.sh`: `"$PUBLISHER/collector/slurm/vivo-param" NAME VALUE [UNIT] [MEANING]` |

Nested keys appear as `section.key`. Single-dash options (`-np 4`) are not read.

Input files (data, meshes, tables, solver binary): in the job file, relative
to `<CODE-DIR>` or full paths, patterns allowed:

```bash
export VIVO_INPUT_FILES="config/forcing-seed-31/forcingCoeffs data/*.nc /path/to/solver"
```

Files over 20 GB: size only. Missing files are reported in the dry run.

Values containing the job ID (run ID, output folder) change every run: not
shown, not compared.

In C4 (first run, and when new settings appear):

```text
Settings of the run (from command lines, configuration files and vivo-param):
   1. end-time-star = 100   [run_case.py; new]
   2. damping = 0.005   [run_case.py; new]
   3. run-id = vivo-test-1697672   [run_case.py; changes every run: not shown, not compared]
   4. keep-checkpoints = 3   [run_case.py; new]
New settings: 1, 2, 4.
Numbers of the new settings NOT to show on the run page (for example: 3 7-9), Enter = show all: 4
Add units and meanings for the shown settings now? y = yes, Enter = no: y
  end-time-star = 100: unit []:
  end-time-star: meaning []: end time, nondimensional
```

- Hide settings that do not affect the result (output folders, checkpoints).
  Hidden settings still count for the configuration ID.
- Saved in `~/.fonda-vivo/parameters/<SHORT-NAME>.tsv`
  (`name<TAB>show|hide<TAB>unit<TAB>meaning`). Many settings: answer Enter,
  then fill units and meanings in this file.
- `--no-parameters`: publish without settings and input files.

## The workflow page

Filled by the first run (while `WORKFLOW_LABEL` is set):

| Field | Source |
| --- | --- |
| Title | `WORKFLOW_LABEL` |
| Responsible researchers | `RESPONSIBLE_RESEARCHER_URIS` |
| Code link, languages | `CODE_REPO_URL`, `LANGUAGE_URIS` |
| Purpose | asked: 1–2 sentences, what and why |
| Subprojects | asked: numbers from the FONDA subproject list |
| Research field | asked: one number |
| Application domain | asked: one number |
| Publications | asked: VIVO addresses of publications using the workflow |
| Cluster, runs, stages | automatic |

```text
The workflow page is new. Describe the workflow (Enter = leave empty; can be added later):
  Purpose (one or two sentences: what the workflow does and why): Simulates a ...
  Numbers of the subprojects (for example: 2 5), Enter = none: 7
  Number of the research field, Enter = none (missing: e-mail the administrator): 4
  Number of the application domain, Enter = none (missing: e-mail the administrator): 2
  Publications in VIVO that use this workflow (...), Enter = none:
```

- Lists come from VIVO at publish time.
- Publication address: its VIVO page, part after `uri=` (decode as in A5).
- Field or domain missing: Enter, then e-mail [yagmur.kati@hu-berlin.de](mailto:yagmur.kati@hu-berlin.de).
- Saved in `~/.fonda-vivo/workflows/<SHORT-NAME>.tsv`. Add later: edit the
  file, publish any run with `--update-workflow`. Publishing adds values, it
  does not remove them; to change one, e-mail the administrator.
- Instead of answering: set `WORKFLOW_DESCRIPTION`, `SUBPROJECT_URIS`,
  `RESEARCH_FIELD_URI`, `APPLICATION_DOMAIN_URI`, `PUBLICATION_URIS` in B3.

## Stages

A stage is a part of the run where one program does most of the work
(preparation, solver, post-processing). VIVO shows time, CPU, memory and
energy per stage.

You do not need to know the stages in advance. The sampler records which
programs use the CPU; the dry run (C3) shows the stages found:

```text
Stages found from the job's processes:
  1. Run case   (proposed)
     3 s, 1% of the CPU time; programs: run_case.py, blockMesh
  2. Harvester pilot run   (proposed)
     67 s, 99% of the CPU time; programs: harvesterPilotRun
```

- Number of lines = number of stages.
- `programs:` = programs using the CPU in that stage, main one first.
- One stage only: published without stages.
- Parts under 1% of the run or two sampling intervals join a neighbour, unless
  their program already has a name in this workflow.

**Naming:** for each stage, ask what your workflow does while the listed
program runs. Write that as a short name.

| `programs:` | Does | Name |
| --- | --- | --- |
| `prepare_data.py` | cleans raw files | `Data preparation` |
| `train.py` | trains the model | `Model training` |
| `bwa` | aligns reads to the genome | `Read alignment` |
| `blockMesh` | builds the mesh | `Mesh generation` |
| `simpleFoam` | runs the flow solver | `Flow simulation` |
| `plot_results.R` | makes figures | `Plotting` |

Several programs in one stage: name the main purpose. Unsure: keep the
proposed name.

**In C4**, at each stage: Enter = keep proposed name; type a name; `-` = join
with the stage before.

Saved in `~/.fonda-vivo/stage-names/<SHORT-NAME>.tsv` (`program<TAB>name`).
Later runs use it without asking, so all runs have the same stages.

Rename later: edit the file, publish earlier runs again (C4). Old names stay
on the workflow page until the administrator removes them.

Nextflow: stages come from Nextflow (one per process), not asked.

## Problems

| Message | Fix |
| --- | --- |
| `No module named 'zoneinfo'` | `module load python/3.12.9-gcc14.2.0` |
| `Permission denied (publickey)` at `git push` | A1: key not on GitHub |
| `Repository not found` at `git push` | repository not created, or name differs (`git remote -v`) |
| Job ends with `Uncommitted changes` | C1, submit again |
| `Node samples cover only N% of the job` | something ran outside the sampler, or job too short (`SAMPLE_INTERVAL=1`) |
| `no node-info.tsv` | job not started through `run-with-node-sampler.sh` |
| `sacct has no single record for job` | wrong job ID or array job |
| `RUN_OPERATOR_URI ... is empty` | set it in B3 |
| `no carbon-intensity data matches` | no token (A4); published without carbon |
| `settings to show are not confirmed yet` / `stage names are not confirmed yet` | run `publish-slurm-job.sh` in a terminal, or add the printed lines to the file |
| `configuration file ... was not found` / `input file ... was missing` | wrong path (relative to `<CODE-DIR>`) |
| `HTTP 403: email/password combination is not valid` | repeat A3, check `SAME` |
| `HTTP 403: Account is not authorized` | e-mail [yagmur.kati@hu-berlin.de](mailto:yagmur.kati@hu-berlin.de) |
| `State` is `TIMEOUT` | raise `--time`, commit, submit again |

## Remove a published run

```bash
cd <WORK>/fonda-vivo-run-publisher
module load python/3.12.9-gcc14.2.0
examples/hpc-at-hu-slurm/remove-slurm-job.sh <JOB-ID> --dry-run
examples/hpc-at-hu-slurm/remove-slurm-job.sh <JOB-ID>
```

Removes the run and its stages. Workflow page and your files stay.
