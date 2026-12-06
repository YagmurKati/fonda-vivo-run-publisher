# HPC@HU (Slurm)

Publishes a finished single-node Slurm job from HPC@HU as a run in
[FONDA VIVO](https://vivo-fonda.hu-berlin.de/vivo/runs). This is separate from
the Kubernetes profiles: it reads Slurm accounting instead of Kubernetes and
Prometheus.

## Guides

New workflow, first time: follow
[Publish the runs of a new workflow from HPC@HU](../../docs/NEW_WORKFLOW_HPC.md)
from start to end. It covers everything below.

1. [Connect HPC@HU to VIVO](CONNECT_HPC_TO_VIVO.md): one-time setup.
2. [Collect and publish a run](COLLECT_AND_PUBLISH.md): for every run.
3. [Archive a run's traces in HU-Box](ARCHIVE_TRACES.md): optional, for selected runs.

This collector is built for HPC@HU only. Another cluster gets its own:
see [Connect another cluster to FONDA VIVO](../other-cluster/README.md).

Published example (nf-core/rangeland 1.0.0, test profile, with trace archive):
[run 2026-10-02 11:32](https://vivo-fonda.hu-berlin.de/vivo/individual?uri=http%3A%2F%2Fexample.org%2Fvivo-import%2Frun-metadata%2Frun%2Fhpc-at-hu-slurm-1597982-20261002t093223).

## What is recorded

| VIVO field | Source |
|---|---|
| Start, end, duration, status | `sacct` Start, End, ElapsedRaw, State |
| CPU time | `sacct` TotalCPU |
| Peak memory | largest `sacct` MaxRSS of any job step |
| GPU requested | `sacct` AllocTRES |
| Energy | IPMI power of the node, read while the job runs, see below |
| Energy measurement coverage | the job's share of its node, see below |
| Carbon emission and intensity | German grid intensity in 15-minute steps (hourly if the token has no 15-minute data), matched to the run time |
| Execution host, CPU model, CPUs, memory, OS, kernel | recorded on the node at job start |
| Compute cluster, backend | HPC@HU cluster and Slurm records in VIVO |
| Run by, language, input data, code link | `~/.fonda-vivo/slurm.env` |
| Workflow engine, Nextflow version, code version, commit | `.nextflow.log` (Nextflow jobs) |
| Container images | Apptainer images named in `.nextflow.log` (Nextflow jobs) |
| Task count, workflow stages | Nextflow execution trace (Nextflow jobs) |
| Workflow stages of other jobs | the job's processes, read while the job runs; names confirmed by you, see below |
| Settings, input files, configuration ID | command-line options of the job's programs, `VIVO_PARAMETER_FILES`, `vivo-param`, `VIVO_INPUT_FILES` (size and SHA-256); see [Settings and input files](../../docs/NEW_WORKFLOW_HPC.md#settings-and-input-files) |
| Trace archive | public HU-Box link, added by `archive-slurm-job.sh` (optional) |

Not recorded: average memory. Slurm does not record memory use over time.

## Stages of jobs without Nextflow

A Nextflow run gets its stages from the Nextflow trace. For any other job,
Python, R, Java, shell scripts, Snakemake or a compiled solver, the sampler
also reads the job's own processes from `/proc` at every sample
(`process-samples.tsv` in the evidence folder: CPU time, memory and command
line of each program). From that file the collector finds the stages:

- every sampling interval belongs to the program that used the most CPU in it;
- consecutive intervals of the same program form a stage;
- a stage shorter than two sampling intervals or 1% of the job joins a
  neighbouring stage (the same program on both sides, otherwise the shorter
  neighbour), so a short helper such as a mesh generator joins the case
  preparation around it, while a short preparation before a long simulation
  stays a stage; a program that already has a stage name in the workflow
  stays a stage however short, so long and short runs of a workflow get the
  same stages; at most 12 stages;
- during the first minute (`START_SECONDS`, default 60) the job's own programs
  are read at 1-second steps, so a short start-up stage is seen; node power
  and CPU are read every `SAMPLE_INTERVAL` seconds as before;
- each stage gets its start, end, CPU time (scaled to the job's `TotalCPU`),
  peak memory and its share of the job's energy and carbon.

The collector proposes a name for each stage from the program, for example
`Harvester pilot run` for `harvesterPilotRun` or `Mesh generation (blockMesh)`.
The dry run shows the proposals. Publishing asks you to confirm or change each
name; type `-` to join a stage to the one before it, or give neighbouring
stages the same name to make them one. The names are kept in
`~/.fonda-vivo/stage-names/<workflow>.tsv` (or `STAGE_NAMES_FILE`): later runs
of the same workflow use them without asking, so the stages of all runs line up
on the workflow page. Edit that file to rename a stage later.

The command lines stay in the evidence folder; only the stage names and their
values are published. To publish a run without stages:
`publish-slurm-job.sh JOB_ID --no-stages`. A job that ran with an older
sampler has no `process-samples.tsv` and is published without stages.

## Energy

HPC@HU measures power per node (IPMI), not per job. How the job's energy is
obtained depends on whether the job has the node to itself.

### Shared node: estimate

This is the normal case and what the example job files give. The node's
power also covers other jobs, so the job gets its CPU-time share of Slurm's
node energy:

```text
job energy = node energy x job CPU time / CPU time of all processes on the node
```

This is an estimate. It depends on what the other jobs on the node do, and
the collector prints a note saying so.

### Whole node: measured

The published example run had the whole node to itself. Reserving a whole
node is not recommended for other users of the cluster, and the example job
files do not request it.

When a job has all of the node's CPUs, the collector uses the node's IPMI
power, which the sampler reads every 10 seconds while the job runs, and
integrates it over the job's duration:

```text
job energy = node power, integrated over the time the job ran
```

This is a measurement of the whole node and includes its idle power. Cooling
and network are not included.

Slurm's own value (`sacct` ConsumedEnergyRaw) is stated next to it for
comparison. Slurm reads the power only every 30 seconds, which is coarse for
short jobs: in two 75-second test jobs it differed from the measured value by
18% and by 2%.

In both cases the calculation with its numbers is stored in the run's energy
calculation method field.

### Energy measurement coverage

The run's energy measurement coverage field says how much of the measured node
the job had:

| Value | Meaning |
|---|---|
| `100% of the node (whole node, measured)` | the job had the whole node; its energy is measured |
| `2.4% of the node (shared, estimate)` | the job's CPU time was 2.4% of all CPU time on the node; its energy is that share of the node energy |

The lower the value, the more the energy depends on the CPU-time assumption,
and the smaller the part of the node's idle power that is counted for the job.
Runs with very different values are not comparable in energy.

For Kubernetes runs the same field gives the share of pods whose energy was
measured, for example `14.3% (40 of 280 pods)`.

## Files

| File | Purpose |
|---|---|
| `collector/slurm/run-with-node-sampler.sh` | wraps the job command; samples node CPU use and power |
| `collector/slurm/node-info.sh` | records the node hardware |
| `collector/collect_slurm_job_metadata.py` | builds the run metadata (Turtle) |
| `publish-slurm-job.sh` | collects and publishes one job |
| `remove-slurm-job.sh` | removes one published job from VIVO |
| `archive-slurm-job.sh` | uploads one job's traces to HU-Box and adds the link to VIVO |
| `slurm.env.example` | settings template |
| `rangeland-test.sbatch.example` | tested nf-core/rangeland job |
| `job.sbatch.example` | minimal job for other workflows |

## Limits

- One node per job.
- Energy is measured only when the job has the whole node; otherwise it is
  an estimate.
- The job command must be wrapped with the sampler. A job that ran without it
  cannot be published.
