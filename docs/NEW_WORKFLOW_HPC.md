# Publish the runs of a new workflow from HPC@HU

For FONDA members with a VIVO self-editor account. The first published run of
a workflow creates its page in VIVO; later runs are added to it.

**Read this before you submit the job you want in VIVO.** Only a job started
as in step C1 can be published. Jobs that are already running or finished
cannot be added afterwards.

- Part A: once per person. Part B: once per workflow. Part C: every run.
- All commands run on the HPC@HU login node (`slurm-login`), unless a step
  says otherwise.
- In every new terminal, first run `module load python/3.12.9-gcc14.2.0`.
  The system Python (3.6) is too old.
- Replace every `<...>` with your own value (table below). Never type the
  `<...>` text itself.

## Your values

| Placeholder | Meaning | Example |
| --- | --- | --- |
| `<WORK>` | your folder on Lustre for the publisher | `/lustre/physik/katiyagm/fonda` |
| `<VIVO-EMAIL>` | e-mail address of your VIVO account, exactly as in VIVO | `name@example.org` |
| `<PERSON-URI>` | your person address in VIVO (step A5) | `https://fonda.hu-berlin.de/?page_id=2066#YagmurKati` |
| `<GITHUB-USER>` | your GitHub user name | `YagmurKati` |
| `<GITHUB-EMAIL>` | e-mail address of your GitHub account | |
| `<REPO>` | name of the code repository on GitHub | `harvester-openfoam-verification` |
| `<CODE-DIR>` | the code folder on the cluster (the Git folder) | `/lustre/physik/katiyagm/turbulance/harvester-B-damping-retry/openfoam-verification` |
| `<TITLE>` | title of the workflow in VIVO: what it does | `Energy harvesting from turbulence with a damped 2D body` |
| `<SHORT-NAME>` | the title in small letters, words joined by `-` (`a-z`, `0-9`, `-`) | `turbulence-energy-harvesting-2d-body` |
| `<RESULTS-DIR>` | folder for the results and Slurm output of the VIVO runs | `.../harvester-B-damping-retry/vivo-test` |

## What a run needs

- One Slurm job on **one node**. Array jobs (`--array`) cannot be published.
- The job runs at least about one minute (shorter jobs: see step B4).
- The code is in a Git repository on GitHub (public or private).
- Any program: Python, R, Java, shell scripts, compiled solvers, Snakemake,
  Nextflow. The stages of the run are found from the programs that use the
  CPU; you name them once per workflow (step C4).

## Part A: once per person

### A1. Connect the cluster to GitHub

```bash
git config --global user.name "<YOUR NAME>"
git config --global user.email "<GITHUB-EMAIL>"
ls ~/.ssh/id_ed25519.pub 2>/dev/null || ssh-keygen -t ed25519 -C "<GITHUB-EMAIL>" -f ~/.ssh/id_ed25519
cat ~/.ssh/id_ed25519.pub
```

`ssh-keygen` asks for a passphrase: Enter twice for none.

On github.com: your picture (top right) → Settings → SSH and GPG keys → New
SSH key. Title: `HPC@HU`. Key type: Authentication Key. Key: the line that
`cat` printed (starts with `ssh-ed25519`). Add SSH key.

```bash
ssh -T git@github.com
```

Answer `yes` once. Expected: `Hi <GITHUB-USER>! You've successfully authenticated`.

### A2. Get the publisher

```bash
mkdir -p <WORK> && cd <WORK>
git clone https://github.com/YagmurKati/fonda-vivo-run-publisher.git
cd fonda-vivo-run-publisher
module load python/3.12.9-gcc14.2.0
python3 -m unittest tests.test_slurm_collector tests.test_slurm_stages
```

The last line must be `OK`. `NOTE` and `WARNING` lines before it come from the
test data.

Already cloned: `cd <WORK>/fonda-vivo-run-publisher && git pull`.

### A3. Store your VIVO login

```bash
mkdir -p ~/.fonda-vivo && chmod 700 ~/.fonda-vivo
printf '%s' '<VIVO-EMAIL>' > ~/.fonda-vivo/email
cat ~/.fonda-vivo/email; echo
```

Run the next line on its own. **Type** the password (do not paste) and press
Enter. Nothing is shown while you type.

```bash
read -rs -p "VIVO password for $(cat ~/.fonda-vivo/email): " p && printf '%s' "$p" > ~/.fonda-vivo/password; unset p; echo
chmod 600 ~/.fonda-vivo/*
```

Check: type the password again. It must print `SAME`.

```bash
read -rs -p "Password of the VIVO account $(cat ~/.fonda-vivo/email): " p; echo; [ "$p" = "$(cat ~/.fonda-vivo/password)" ] && echo SAME || echo DIFFERENT; unset p
```

Test the login (sends no data):

```bash
curl -s -w '\nHTTP %{http_code}\n' -X POST https://vivo-fonda.hu-berlin.de/vivo/api/sparqlUpdate \
  --data-urlencode "email@$HOME/.fonda-vivo/email" \
  --data-urlencode "password@$HOME/.fonda-vivo/password"
```

| Answer | Meaning |
| --- | --- |
| `400 No 'update' parameter.` | correct: login accepted |
| `email/password combination is not valid` | wrong password (store it again) or e-mail address not exactly as in VIVO |
| `Account is not authorized` | your account may not publish: e-mail [yagmur.kati@hu-berlin.de](mailto:yagmur.kati@hu-berlin.de) |

Leave the two files in place. They are read by the publisher; `curl` above
takes the values from the files (`email@FILE`), so nothing is to be changed in
that command.

### A4. Electricity Maps token (optional, for carbon values)

```bash
read -rs -p 'Electricity Maps token: ' t && printf '%s' "$t" > ~/.fonda-vivo/electricity-maps-token; unset t; echo
chmod 600 ~/.fonda-vivo/electricity-maps-token
```

Without a token, runs are published without carbon values.

### A5. Find your person address

1. Log in at https://vivo-fonda.hu-berlin.de → account menu → My profile.
2. Copy the browser address; take the part after `uri=`.
3. Replace `%3A` → `:`, `%2F` → `/`, `%3F` → `?`, `%3D` → `=`, `%23` → `#`.

`...individual?uri=https%3A%2F%2Ffonda.hu-berlin.de%2F%3Fpage_id%3D2066%23YagmurKati`
→ `https://fonda.hu-berlin.de/?page_id=2066#YagmurKati`

No "My profile": e-mail [yagmur.kati@hu-berlin.de](mailto:yagmur.kati@hu-berlin.de).
Co-responsible researchers: the same from their profile pages.

## Part B: once per workflow

### B1. Put the code in a Git repository

The run page in VIVO links to the exact version (commit) of the code that ran.

On github.com: New repository → name `<REPO>` → Public or Private → leave
README, .gitignore and license unticked → Create repository.

Private: the run page shows the link, but only people with access can open
it (repository → Settings → Collaborators to add people).

**Code not yet in Git:**

```bash
cd <CODE-DIR>
git status 2>&1 | head -1                # must say "not a git repository"
du -sh * | sort -h | tail
```

Keep environments, results and large files out (GitHub refuses files over
100 MB). Put each such folder from the `du` list into `.gitignore`:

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
git status --short                       # check: no results, data, passwords or tokens
git commit -m "First version"
git remote add origin git@github.com:<GITHUB-USER>/<REPO>.git
git push -u origin main
```

**Code already on GitHub:** clone it to the cluster
(`git clone git@github.com:<GITHUB-USER>/<REPO>.git`) or check the existing
folder with `git remote -v` and `git status`.

The code that runs may be spread over several folders. Everything that
changes between runs (scripts, settings, sources) belongs in the repository.

### B2. Choose the title and the address

- `<TITLE>`: what the workflow does. Not a file or folder name.
- Address: `http://example.org/vivo-import/run-metadata/workflow/<SHORT-NAME>`.

Check that the address is free: open
`https://vivo-fonda.hu-berlin.de/vivo/individual?uri=http%3A%2F%2Fexample.org%2Fvivo-import%2Frun-metadata%2Fworkflow%2F<SHORT-NAME>`.
"Individual not found" = free. A page opens: choose another short name, or,
if it is your own workflow, it is already in VIVO: use that address and leave
`WORKFLOW_LABEL` empty in B3.

### B3. Write the publisher settings of the workflow

One settings file per workflow: `~/.fonda-vivo/<SHORT-NAME>.env`.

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

Keep `<<'EOF'` with the quotes: the `GIT_COMMIT` line must stay as written, so
that it reads the commit of each job when it is published.

| Setting | Value |
| --- | --- |
| `WORKFLOW_LABEL` | `<TITLE>` for the first run only (see C5) |
| `RUN_LABEL` | normally `<TITLE>`; each run is shown as `RUN_LABEL · run <start>–<end>` |
| `RUN_OPERATOR_URI` | you, shown as "run by" |
| `RESPONSIBLE_RESEARCHER_URIS` | everyone responsible for the workflow |
| `LANGUAGE_URIS` | the languages of the code, from the list below |
| `INPUT_DATA_URIS` | input datasets that are already in VIVO; otherwise empty |
| `RUN_VISIBILITY` | empty or `public`: everyone; `logged-in`: logged-in users; `private`: only you |

Several values: addresses separated by commas, no spaces, no names:
`"<ADDRESS-1>,<ADDRESS-2>"`.

Languages: `http://example.org/vivo-import/run-metadata/language/` followed by
one of `c-cpp`, `csharp`, `cuda`, `fortran`, `go`, `groovy`, `haskell`, `java`,
`javascript`, `julia`, `kotlin`, `lua`, `matlab`, `perl`, `python`, `r`,
`rust`, `scala`, `shell`, `sql`, `typescript`. Missing: e-mail
[yagmur.kati@hu-berlin.de](mailto:yagmur.kati@hu-berlin.de).

Workflow engine: none for Python, R, Java or shell scripts started directly by
the job, and Slurm is none either. Only for Nextflow add:

```bash
NEXTFLOW_LAUNCH_DIR="<folder the job runs nextflow in>"
NEXTFLOW_TRACE_GLOB="<path>/results-{JOB_ID}/pipeline_info/execution_trace_*.txt"
```

### B4. Make the job for VIVO

Publish a job that does the real computation, not a build or a check. If the
computation normally runs as an array, a long job or with requeue, make a
single-job version:

- one value of each parameter the array varies, one seed;
- for a test, a shorter end time or fewer steps;
- no `--array`, `--requeue` or `--signal`;
- results in a separate folder (`<RESULTS-DIR>`), keeping any folder names
  the code requires.

Two files, both in the repository. Put every setting of the run (end time,
step count, parameter values, seed, input files) into `vivo-run.sh`, not on
the `sbatch` command line: the commit that VIVO records then also records the
settings, and anyone can open them from the run page.

`<CODE-DIR>/cluster/vivo-run.sh`: what the job does (module loads, settings,
commands):

```bash
#!/bin/bash
set -eo pipefail
module load <MODULES THE CODE NEEDS>
<SETTINGS, for example: tmax=100 seed=31>
<COMMANDS, for example: python3 scripts/run_case.py --end-time "$tmax" ...>
```

`<CODE-DIR>/cluster/vivo-run.sbatch`: the Slurm job:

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

export VIVO_PARAMETER_FILES=""   # configuration files of the run, if any
export VIVO_INPUT_FILES=""       # input files of the run, if any
"$PUBLISHER/collector/slurm/run-with-node-sampler.sh" "$EVIDENCE" -- bash "$CODE/cluster/vivo-run.sh"
```

- `VIVO_PARAMETER_FILES` and `VIVO_INPUT_FILES`: see
  [Settings and input files](#settings-and-input-files).
- Everything the job does runs inside `run-with-node-sampler.sh` (the last
  line). It records the node hardware, CPU, power and the job's programs.
  VIVO refuses a run whose samples cover less than 90% of the job.
- The job stops at once if the code has uncommitted changes, so the published
  commit is always the code that ran.
- `--time`: long enough. A job that hits its limit ends as `TIMEOUT` and is
  published as failed.
- Jobs shorter than about 5 minutes: add `export SAMPLE_INTERVAL=1` before the
  last line (samples every second instead of every 10 seconds).
- Add your other usual `#SBATCH` lines (account, partition, GPUs) as in your
  own job files.

```bash
mkdir -p <RESULTS-DIR>
cd <CODE-DIR>
git add cluster/vivo-run.sh cluster/vivo-run.sbatch
git commit -m "Job for VIVO runs"
git push
```

## Part C: every run

### C1. Commit, push and submit

```bash
cd <CODE-DIR>
git add -A
git commit -m "<what changed>"        # "nothing to commit" is fine
git push
git status --short                     # must print nothing
JOB=$(sbatch --parsable cluster/vivo-run.sbatch); echo "$JOB"
```

Note the job ID. In a new terminal set it again: `JOB=<JOB-ID>`.

### C2. Check the job

```bash
squeue -j "$JOB"                       # only the header line = finished
sacct -j "$JOB" -X --format=JobID,State,Elapsed,NodeList
ls ~/vivo-evidence/$JOB/
```

`State` must be `COMPLETED`. The folder must contain `git-commit.txt`,
`job-info.tsv`, `node-info.tsv`, `node-samples.tsv` and `process-samples.tsv`.
Otherwise read `<RESULTS-DIR>/slurm-$JOB.out`.

### C3. Dry run

```bash
cd <WORK>/fonda-vivo-run-publisher
module load python/3.12.9-gcc14.2.0
export FONDA_SLURM_ENV=~/.fonda-vivo/<SHORT-NAME>.env
examples/hpc-at-hu-slurm/publish-slurm-job.sh "$JOB" --dry-run
```

Nothing is sent to VIVO. The output must end with `TTL validated` and contain
no `ERROR` or `WARNING` line. `NOTE: the job shared its node ...` is normal.

The dry run also lists the stages of the run with proposed names. Decide now
what each stage should be called (see [Stages](#stages)); you type the names
in C4.

Check what will be written:

```bash
grep -E "rdfs:label|gitCommit|codeCommitLink|rm:language|runOperator|responsibleResearcher" \
  "$(ls -d ~/vivo-evidence/$JOB/publication-*/run.ttl | tail -1)"
```

### C4. Publish

```bash
examples/hpc-at-hu-slurm/publish-slurm-job.sh "$JOB"
```

The first run of a workflow asks three things, in this order:

1. the name of each stage (see [Stages](#stages));
2. which settings to show (see [Settings and input files](#settings-and-input-files));
3. what the workflow page says (see [The workflow page](#the-workflow-page)).


Later runs of the workflow use the saved answers and ask only for what is
new.

Expected at the end:

```text
HTTP 200
VIVO page: https://vivo-fonda.hu-berlin.de/vivo/individual?uri=...
```

Publishing the same job again replaces its run in VIVO.
`--no-stages` publishes without stages. `--visibility private` (or
`logged-in`) for one run.

### C5. After the first run only

The workflow page exists now:

```bash
sed -i 's/^WORKFLOW_LABEL=.*/WORKFLOW_LABEL=""/' ~/.fonda-vivo/<SHORT-NAME>.env
```

### C6. Check in VIVO

Open the `VIVO page` link: title, run by, stages, settings, input files,
configuration ID, commit link, link to the workflow. The workflow is listed at https://vivo-fonda.hu-berlin.de/vivo/workflows.

Changes of the title or of values already on the workflow page: e-mail
[yagmur.kati@hu-berlin.de](mailto:yagmur.kati@hu-berlin.de) with the workflow
address.

## Settings and input files

The run page lists the settings the run used (`damping = 0.005`,
`end-time-star = 100`, ...), its input files with their checksums, and a
**configuration ID**. Runs with the same configuration ID ran with the same
settings and inputs; only those runs are comparable in time, CPU time and
energy.

**You do not list the settings for VIVO.** They are taken from where your code
already reads them:

| Your code reads its settings from | What you do |
| --- | --- |
| options on the command line (`--damping 0.005`, `--tmax=100`, `--resume`) | nothing: the options of every program in the job are read automatically |
| a configuration file (JSON, TOML, YAML, INI or `name=value` lines) | name it in the job file: `export VIVO_PARAMETER_FILES="config/run.json"` (several: separated by spaces) |
| a value set inside a script and nowhere else | one line in `vivo-run.sh`: `"$PUBLISHER/collector/slurm/vivo-param" NAME VALUE [UNIT] [MEANING]` |

Nested keys of a configuration file appear as `section.key`. Options with one
dash (`-np 4`) are not read.

**Input files** (data, meshes, coefficient tables, a compiled solver): list
them in the job file, relative to `<CODE-DIR>` or with full paths; patterns
are allowed:

```bash
export VIVO_INPUT_FILES="config/forcing-seed-31/forcingCoeffs data/*.nc /path/to/solver"
```

Their size and SHA-256 checksum are recorded when the job starts. Files over
20 GB get their size only. A file that is missing is reported in the dry run.

**Values that change with every run** (a run ID, an output folder named after
the job ID) are recognised by the job ID in them. They are not shown and not
used to compare runs.

**Which settings are shown is decided once per workflow,** in C4, after the
stage names:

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
  damping = 0.005: unit []: N m s/rad
  damping: meaning []:
```

- Hide settings that do not matter for the result (output folders, number of
  kept checkpoints). Hidden settings still count for the configuration ID.
- The choices are kept in `~/.fonda-vivo/parameters/<SHORT-NAME>.tsv`
  (`name<TAB>show|hide<TAB>unit<TAB>meaning`); edit the file to change them.
  Later runs ask only for settings that are new.
- `--no-parameters` publishes a run without settings and input files.

## The workflow page

With the first published run (while `WORKFLOW_LABEL` is set), the workflow
page gets:

| On the workflow page | From |
| --- | --- |
| Title | `WORKFLOW_LABEL` |
| Responsible researchers | `RESPONSIBLE_RESEARCHER_URIS` |
| Code link, languages | `CODE_REPO_URL`, `LANGUAGE_URIS` |
| Purpose | asked: one or two sentences, what the workflow does and why |
| Subprojects | asked: numbers from the list of FONDA subprojects in VIVO |
| Research field (the "Field" list of the Workflows page) | asked: one number from the list of fields in VIVO |
| Application domain | asked: one number from the list of domains in VIVO |
| Publications | asked: VIVO addresses of publications that use the workflow |
| Compute cluster, runs, stages | automatic |

```text
The workflow page is new. Describe the workflow (Enter = leave empty; can be added later):
  Purpose (one or two sentences: what the workflow does and why): Simulates a ...
  FONDA subprojects:
   1. A1: Query-driven Validation of Distributed DAWs
   ...
  Numbers of the subprojects (for example: 2 5), Enter = none: 7
  Research fields:
   1. Biology
   ...
  Number of the research field, Enter = none (missing: e-mail the administrator): 4
  Application domains:
   1. Bioinformatics
   ...
  Number of the application domain, Enter = none (missing: e-mail the administrator): 2
  Publications in VIVO that use this workflow (...), Enter = none:
```

- The lists are read from VIVO when you publish, so they are always current.
- A publication's address: open its page in VIVO and take the part after
  `uri=` (as for your person address, step A5).
- Your field or domain is not in the list: press Enter and e-mail
  [yagmur.kati@hu-berlin.de](mailto:yagmur.kati@hu-berlin.de) to add it.
- The answers are kept in `~/.fonda-vivo/workflows/<SHORT-NAME>.tsv`. To fill
  in something later, edit that file and publish any run of the workflow with
  `--update-workflow`. To change something already on the page, e-mail
  the administrator: publishing adds values, it does not remove old ones.
- Instead of answering, you can set `WORKFLOW_DESCRIPTION`, `SUBPROJECT_URIS`,
  `RESEARCH_FIELD_URI`, `APPLICATION_DOMAIN_URI` and `PUBLICATION_URIS` in the
  settings file (B3).

## Stages

A stage is a part of the run in which one program did most of the work, for
example case preparation, then the solver, then post-processing. VIVO shows
each stage with its time, CPU time, memory and energy, and the workflow page
compares the stages of all runs.

**You do not need to know the stages in advance.** During the job,
`run-with-node-sampler.sh` records which programs use the CPU. When you run
C3 (dry run), the publisher finds the stages from that record and shows them:

```text
Stages found from the job's processes:
  1. Run case   (proposed)
     3 s, 1% of the CPU time; programs: run_case.py, blockMesh
  2. Harvester pilot run   (proposed)
     67 s, 99% of the CPU time; programs: harvesterPilotRun
```

- The number of lines is the number of stages.
- `programs:` are the programs that used the CPU in that stage, most first.
  Your own scripts appear by file name (`run_case.py`), compiled programs by
  their name (`harvesterPilotRun`).
- The proposed name is made from the main program's name.
- One stage only: the run is published without stages. Parts shorter than two
  sampling intervals or 1% of the run join the stage next to them, except a
  program that already has a stage name in this workflow: it stays a stage
  however short, so all runs of the workflow get the same stages. During the
  first minute of a job its programs are read at 1-second steps, so short
  start-up stages are seen.

**How to choose a name.** For each stage, look at the program after
`programs:` and ask: *what does my workflow do while this program runs?*
Write that as a short name. Examples from different workflows:

| `programs:` shows | What it does there | Name |
| --- | --- | --- |
| `prepare_data.py` | reads raw files, cleans them | `Data preparation` |
| `train.py` | trains the model | `Model training` |
| `evaluate.py` | computes test scores | `Evaluation` |
| `bwa` | aligns sequencing reads to the genome | `Read alignment` |
| `blockMesh` | builds the simulation mesh | `Mesh generation` |
| `simpleFoam` | runs the flow solver | `Flow simulation` |
| `plot_results.R` | makes the figures | `Plotting` |

- Most programs are your own scripts, so you know what they do. For a tool
  you did not write, its name or documentation tells you.
- One stage can contain several programs; name it after its main purpose.
- Not sure: press Enter to keep the proposed name. You can rename later.

**Where you type the names:** in C4. `publish-slurm-job.sh` stops at each
stage:

- Enter: keep the proposed name;
- a name: use it;
- `-`: join this stage to the stage before it (two parts become one stage).
  Typing the same name for two stages next to each other does the same.

The names are saved in `~/.fonda-vivo/stage-names/<SHORT-NAME>.tsv`, one line
per stage (`program<TAB>name`). Every later run of the workflow uses them and
does not ask, so the stages of all runs line up on the workflow page. A run
with a stage that is not in the file asks for that stage only.

**Rename a stage later:** change the name in that file, then publish the
earlier runs again (C4 with their job IDs) so that all runs use the new name.
The old name stays on the workflow page until the administrator removes it:
e-mail [yagmur.kati@hu-berlin.de](mailto:yagmur.kati@hu-berlin.de).

Nextflow runs take their stages from Nextflow's own record (one stage per
process) and are not asked.

## Problems

| Message | Fix |
| --- | --- |
| `ModuleNotFoundError: No module named 'zoneinfo'` | `module load python/3.12.9-gcc14.2.0` |
| `Permission denied (publickey)` at `git push` | A1: key not added to GitHub |
| `ERROR: Repository not found` at `git push` | the repository does not exist on GitHub yet, or the name differs (`git remote -v`) |
| Job ends with `Uncommitted changes` | C1, then submit again |
| `Node samples cover only N% of the job` | something ran outside `run-with-node-sampler.sh`, or the job was very short (B4: `SAMPLE_INTERVAL=1`) |
| `no node-info.tsv` | the job was not started through `run-with-node-sampler.sh` |
| `sacct has no single record for job` | wrong job ID, or an array job |
| `RUN_OPERATOR_URI ... is empty` | set it in the settings file (B3) |
| `no carbon-intensity data matches` | no Electricity Maps token (A4); published without carbon |
| `the settings to show are not confirmed yet` | run `publish-slurm-job.sh` in a terminal to be asked, or add the printed lines to the parameters file |
| `configuration file ... was not found` / `input file ... was missing` | wrong path in `VIVO_PARAMETER_FILES` / `VIVO_INPUT_FILES` (relative to `<CODE-DIR>`) |
| `stage names are not confirmed yet` | run `publish-slurm-job.sh` in a terminal to be asked, or add the printed lines to the stage names file |
| `HTTP 403: email/password combination is not valid` | A3: store the password again, check with `SAME` |
| `HTTP 403: Account is not authorized` | e-mail [yagmur.kati@hu-berlin.de](mailto:yagmur.kati@hu-berlin.de) |
| `State` is `TIMEOUT` | raise `--time` in the job file, commit, submit again |

## Remove a published run

```bash
cd <WORK>/fonda-vivo-run-publisher
module load python/3.12.9-gcc14.2.0
examples/hpc-at-hu-slurm/remove-slurm-job.sh <JOB-ID> --dry-run
examples/hpc-at-hu-slurm/remove-slurm-job.sh <JOB-ID>
```

Removes the run and its stages from VIVO. The workflow page and your files
stay.
