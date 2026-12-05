import io
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "collector"))
sys.path.insert(0, str(ROOT / "publisher"))
import slurm_stages as stages  # noqa: E402
import collect_slurm_job_metadata as slurm  # noqa: E402
from publish_vivo import run_owned_resource_iris  # noqa: E402

TZ = ZoneInfo("Europe/Berlin")
WORKFLOW = "http://example.org/vivo-import/run-metadata/workflow/turbulence-energy-harvesting-2d-body"
PREP = ("python3", "python3 -B /x/scripts/run_case.py --build /b --profile p --mpi-ranks 1")
SOLVER = ("harvesterPilotRu", "/b/bin/harvesterPilotRun -case /x/case")
MESH = ("blockMesh", "blockMesh -case /x/case")
WRAPPER = ("bash", "bash /x/cluster/vivo-test-run.sh")


class TtyInput(io.StringIO):
    def isatty(self):
        return True


def harvester_samples(start=1_796_485_000.0):
    """1 s samples: 6 s case preparation (with a 1 s blockMesh), 40 s solver, 5 s check."""
    samples, prep_cpu, solver_cpu, mesh_cpu = {}, 0.0, 0.0, 0.0
    for i in range(52):
        t = start + i
        row = {WRAPPER: (1, 0.01, 3000)}
        if i < 6 or i >= 46:
            prep_cpu += 0.9 if i else 0.0
            row[PREP] = (1, prep_cpu, 50_000)
        if i == 3:
            mesh_cpu += 0.95
            row[MESH] = (1, mesh_cpu, 20_000)
        if 6 <= i < 46:
            row[PREP] = (1, prep_cpu, 50_000)
            solver_cpu += 0.98 if i > 6 else 0.5
            row[SOLVER] = (1, solver_cpu, 400_000)
        samples[t] = row
    return samples


class CommandKeyTests(unittest.TestCase):
    def test_programs(self):
        key = stages.command_key
        self.assertEqual(key(*PREP), "run_case.py")
        self.assertEqual(key(*SOLVER), "harvesterPilotRun")
        self.assertEqual(key("python3", "/v/.venv/bin/python -m redq.smoke --config c.json"), "redq.smoke")
        self.assertEqual(key("python3", "python3 -W ignore -X dev train.py"), "train.py")
        self.assertEqual(key("python3", "python -c import x"), "python -c")
        self.assertEqual(key("bash", "bash -c sleep 1"), "bash -c")
        self.assertEqual(key("bash", "/bin/bash ./run.sh a b"), "run.sh")
        self.assertEqual(key("java", "java -Xmx4g -jar /opt/lotaru.jar --x"), "lotaru.jar")
        self.assertEqual(key("java", "java -cp a.jar org.example.Main"), "Main")
        self.assertEqual(key("Rscript", "Rscript --vanilla analyse.R"), "analyse.R")
        self.assertEqual(key("snakemake", "/env/bin/python3 /env/bin/snakemake --cores 4"), "snakemake")
        self.assertEqual(key("x", ""), "x")

    def test_proposed_names(self):
        self.assertEqual(stages.propose_name("harvesterPilotRun"), "Harvester pilot run")
        self.assertEqual(stages.propose_name("run_case.py"), "Run case")
        self.assertEqual(stages.propose_name("blockMesh"), "Mesh generation (blockMesh)")
        self.assertEqual(stages.propose_name("redq.smoke"), "Redq smoke")
        self.assertEqual(stages.propose_name("bash -c"), "Shell commands")


class DetectionTests(unittest.TestCase):
    def test_harvester_run_has_three_stages(self):
        found = stages.detect_stages(harvester_samples())
        self.assertEqual([s["key"] for s in found], ["run_case.py", "harvesterPilotRun", "run_case.py#2"])
        self.assertEqual([stages.proposal(s) for s in found], ["Run case", "Harvester pilot run", "Run case, part 2"])
        # the 1 s blockMesh is too short for a stage of its own
        self.assertNotIn("blockMesh", [s["program"] for s in found])
        self.assertIn("blockMesh", found[0]["programs"])
        self.assertAlmostEqual(found[1]["end"] - found[1]["start"], 40, delta=2)
        self.assertEqual(found[1]["rss_kb_peak"], 453_000)

    def test_short_preparation_before_a_long_solver_is_a_stage(self):
        # Job 1697657 on HPC@HU: 1 s idle, 1 s run_case.py, 1 s blockMesh, 67 s harvesterPilotRun.
        samples, prep, mesh, solver = {}, 0.0, 0.0, 0.0
        for i in range(71):
            row = {WRAPPER: (1, 0.05, 3000)}
            if i >= 2:
                prep += 0.5 if i == 2 else 0.04
            row[PREP] = (1, prep, 50_000)
            if i == 3:
                mesh = 0.4
                row[MESH] = (1, mesh, 20_000)
            if i >= 4:
                solver += 0.87
                row[SOLVER] = (1, solver, 400_000)
            samples[1000.0 + i] = row
        found = stages.detect_stages(samples)
        self.assertEqual([s["key"] for s in found], ["run_case.py", "harvesterPilotRun"])
        self.assertEqual(found[0]["programs"][:2], ["run_case.py", "blockMesh"])
        self.assertAlmostEqual(found[0]["end"] - found[0]["start"], 3, delta=0.01)

    def test_named_stage_stays_in_a_long_run(self):
        # Job 1697672: 12 min; 1 s samples for the first minute, then 10 s; 3 s preparation, then the solver.
        times = [1000.0 + i for i in range(61)] + [1060.0 + 10 * i for i in range(1, 66)]
        samples, prep, solver = {}, 0.0, 0.0
        for k, t in enumerate(times):
            dt = t - times[k - 1] if k else 0
            row = {WRAPPER: (1, 0.05, 3000)}
            if t <= 1003:
                prep += 0.9 * dt
            else:
                solver += 0.97 * dt
                row[SOLVER] = (1, solver, 400_000)
            row[PREP] = (1, prep, 50_000)
            samples[t] = row
        self.assertEqual(stages.detect_stages(samples), [])  # 3 s of 710 s: below the minimum
        found = stages.detect_stages(samples, keep={"run_case.py"})
        self.assertEqual([s["key"] for s in found], ["run_case.py", "harvesterPilotRun"])
        self.assertAlmostEqual(found[0]["end"] - found[0]["start"], 3, delta=0.01)

    def test_named_programs_of_the_names_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "names.tsv"
            stages.write_names(path, WORKFLOW, {"run_case.py": "Case preparation", "run_case.py#2": "Check",
                                                "harvesterPilotRun": "CFD", "blockMesh": "-"})
            self.assertEqual(stages.named_programs(path), {"run_case.py", "harvesterPilotRun"})

    def test_single_program_gives_no_stages(self):
        samples = {1000.0 + i: {SOLVER: (1, 0.9 * i, 1000)} for i in range(30)}
        self.assertEqual(stages.detect_stages(samples), [])

    def test_alternating_programs_are_capped(self):
        samples, cpu = {}, {"a": 0.0, "b": 0.0}
        for i in range(400):
            name = "a" if (i // 5) % 2 else "b"
            cpu[name] += 1
            samples[1000.0 + i] = {(name, name): (1, cpu[name], 10), ("x", "other"): (1, 0, 1)}
        found = stages.detect_stages(samples)
        self.assertLessEqual(len(found), stages.MAX_STAGES)

    def test_idle_start_joins_the_first_stage(self):
        samples = harvester_samples()
        first = min(samples)
        for t in list(samples)[:3]:
            samples[t] = {WRAPPER: (1, 0.0, 3000)}
        found = stages.detect_stages(samples)
        self.assertEqual(found[0]["start"], first)

    def test_reads_the_sampler_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "process-samples.tsv"
            path.write_text("1.0\t2\t3.50\t100\tpython3\tpython3 a.py\t--x\nbad line\n0.5\t1\t1.00\t10\tsh\tsh -c x\n")
            samples = stages.read_process_samples(path)
            self.assertEqual(list(samples), [0.5, 1.0])
            self.assertEqual(samples[1.0][("python3", "python3 a.py\t--x")], (2, 3.5, 100))


class NamingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.names = Path(self.tmp.name) / "names.tsv"

    def tearDown(self):
        self.tmp.cleanup()

    def test_propose_does_not_ask_or_save(self):
        err = io.StringIO()
        named = stages.resolve_names(stages.detect_stages(harvester_samples()), self.names, WORKFLOW, "propose",
                                     stdin=TtyInput(""), stream=err)
        self.assertEqual([s["name"] for s in named], ["Run case", "Harvester pilot run", "Run case, part 2"])
        self.assertFalse(self.names.exists())
        self.assertIn("(proposed)", err.getvalue())

    def test_ask_saves_answers_and_later_runs_do_not_ask(self):
        answers = TtyInput("Case preparation\n\nResult check\n")
        named = stages.resolve_names(stages.detect_stages(harvester_samples()), self.names, WORKFLOW, "ask",
                                     stdin=answers, stream=io.StringIO())
        self.assertEqual([s["name"] for s in named], ["Case preparation", "Harvester pilot run", "Result check"])
        self.assertEqual(stages.read_names(self.names),
                         {"run_case.py": "Case preparation", "harvesterPilotRun": "Harvester pilot run",
                          "run_case.py#2": "Result check"})
        again = stages.resolve_names(stages.detect_stages(harvester_samples(2e9)), self.names, WORKFLOW, "ask",
                                     stdin=io.StringIO(""), stream=io.StringIO())
        self.assertEqual([s["name"] for s in again], ["Case preparation", "Harvester pilot run", "Result check"])

    def test_dash_and_equal_names_join_stages(self):
        found = stages.detect_stages(harvester_samples())
        named = stages.resolve_names(found, self.names, WORKFLOW, "ask",
                                     stdin=TtyInput("Simulation\n\n-\n"), stream=io.StringIO())
        self.assertEqual([s["name"] for s in named], ["Simulation", "Harvester pilot run"])
        stages.write_names(self.names, WORKFLOW, {"run_case.py": "CFD", "harvesterPilotRun": "CFD",
                                                  "run_case.py#2": "CFD"})
        self.assertEqual(stages.resolve_names(stages.detect_stages(harvester_samples()), self.names, WORKFLOW,
                                              "ask", stream=io.StringIO()), [])

    def test_same_name_for_stages_apart_is_refused(self):
        stages.write_names(self.names, WORKFLOW, {"run_case.py": "Python", "harvesterPilotRun": "Solver",
                                                  "run_case.py#2": "Python"})
        with self.assertRaisesRegex(ValueError, "same name"):
            stages.resolve_names(stages.detect_stages(harvester_samples()), self.names, WORKFLOW, "ask",
                                 stream=io.StringIO())

    def test_without_a_terminal_missing_names_stop_publication(self):
        with self.assertRaisesRegex(ValueError, "not confirmed") as caught:
            stages.resolve_names(stages.detect_stages(harvester_samples()), self.names, WORKFLOW, "ask",
                                 stdin=io.StringIO(""), stream=io.StringIO())
        self.assertIn("harvesterPilotRun\tHarvester pilot run", str(caught.exception))

    def test_default_names_file_is_per_workflow(self):
        path = stages.default_names_file(WORKFLOW, root="/r")
        self.assertEqual(str(path), "/r/turbulence-energy-harvesting-2d-body.tsv")


class MeasureTests(unittest.TestCase):
    def test_stages_add_up_to_the_job(self):
        found = stages.detect_stages(harvester_samples())
        for st in found:
            st["name"] = st["key"]
        measured = stages.measure(found, job_cpu_seconds=53.6, energy_joules=187.0)
        self.assertAlmostEqual(sum(s["cpu_seconds"] for s in measured), 53.6)
        self.assertAlmostEqual(sum(s["energy_joules"] for s in measured), 187.0)
        self.assertGreater(measured[1]["cpu_share"], 0.75)
        whole = stages.measure(found, 53.6, 187.0, fraction=lambda a, b: (b - a) / 51)
        self.assertAlmostEqual(sum(s["energy_joules"] for s in whole), 187.0)


SACCT = """\
1697656|harvester-vivo-test|COMPLETED|2026-12-05T17:00:53|2026-12-05T17:01:45|52|00:53.569|1|||hpc-cms01-005|1|standard|0:0|billing=1,cpu=1,mem=8G,node=1
1697656.batch|batch|COMPLETED|2026-12-05T17:00:53|2026-12-05T17:01:45|52|00:53.569|1|420000K|20010|hpc-cms01-005|1||0:0|billing=1,cpu=1,mem=8G,node=1
"""


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "sacct.txt").write_text(SACCT)
        ev = self.root / "ev"
        ev.mkdir()
        start = datetime(2026, 12, 5, 17, 0, 53, tzinfo=TZ).timestamp()
        (ev / "node-samples.tsv").write_text("".join(
            f"{start + i:.3f}\t{1000 + 40.0 * i:.3f}\t256\t{650 - i % 3}\n" for i in range(52)))
        (ev / "job-info.tsv").write_text("slurm_job_id\t1697656\nhostname\thpc-cms01-005\nsample_interval_seconds\t1\n")
        lines = []
        for t, row in harvester_samples(start + 0.3).items():
            for (comm, cmd), (count, cpu, rss) in row.items():
                lines.append(f"{t:.3f}\t{count}\t{cpu:.2f}\t{rss}\t{comm}\t{cmd}\n")
        (ev / "process-samples.tsv").write_text("".join(lines))
        self.names = self.root / "names.tsv"
        self.info = self.root / "workflow.tsv"
        self.info.write_text("purpose\t\nsubprojects\t\nresearch_field\t\napplication_domain\t\npublications\t\n")

    def tearDown(self):
        self.tmp.cleanup()

    def collect(self, *extra, out="out", stdin=None):
        argv = ["--job-id", "1697656", "--evidence-dir", str(self.root / "ev"), "--output-dir", str(self.root / out),
                "--sacct-file", str(self.root / "sacct.txt"), "--workflow-uri", WORKFLOW,
                "--workflow-label", "Energy harvesting from turbulence with a damped 2D body",
                "--run-operator-uri", "https://fonda.hu-berlin.de/?page_id=2066#YagmurKati", "--no-carbon",
                "--stage-names", str(self.names), "--no-parameters",
                "--workflow-info-file", str(self.info), *extra]
        with mock.patch("sys.stdout", io.StringIO()), mock.patch("sys.stderr", io.StringIO()) as err, \
                mock.patch("sys.stdin", stdin or io.StringIO("")):
            slurm.main(argv)
        return (self.root / out / "run.ttl").read_text(), err.getvalue()

    def test_dry_run_proposes_and_publication_uses_confirmed_names(self):
        ttl, err = self.collect("--confirm-stages", "propose")
        self.assertIn("(proposed)", err)
        self.assertIn('rdfs:label "Harvester pilot run"@en', ttl)
        stages.write_names(self.names, WORKFLOW, {"run_case.py": "Case preparation",
                                                  "harvesterPilotRun": "CFD and mechanics simulation",
                                                  "run_case.py#2": "Result check"})
        ttl, _ = self.collect(out="out2")
        for name in ("Case preparation", "CFD and mechanics simulation", "Result check"):
            self.assertIn(f'rdfs:label "{name}"@en', ttl)
        self.assertEqual(ttl.count("rdf:type rm:WorkflowProcessRun"), 3)
        self.assertEqual(ttl.count("rdf:type rm:WorkflowStage"), 3)
        self.assertIn("stage/turbulence-energy-harvesting-2d-body/cfd-and-mechanics-simulation>", ttl)
        self.assertIn('rm:taskName "harvesterPilotRun"', ttl)
        owned = run_owned_resource_iris(ttl)
        self.assertEqual(len(owned), 5)  # run, date, three stages
        subprocess.run([sys.executable, str(ROOT / "publisher" / "publish_vivo.py"), str(self.root / "out2" / "run.ttl"),
                        "--dry-run"], check=True, capture_output=True, text=True)

    def test_publication_without_terminal_and_names_stops(self):
        with self.assertRaisesRegex(ValueError, "not confirmed"):
            self.collect()

    def test_no_stages_option(self):
        ttl, _ = self.collect("--no-stages")
        self.assertNotIn("rm:WorkflowProcessRun", ttl)

    def test_answers_in_the_terminal(self):
        ttl, err = self.collect(stdin=TtyInput("Case preparation\nCFD and mechanics simulation\nResult check\n"))
        self.assertIn("Stage names saved", err)
        self.assertIn('rdfs:label "Result check"@en', ttl)


class FastStartTests(unittest.TestCase):
    def test_processes_are_read_at_1_s_steps_at_the_start_only(self):
        script = ROOT / "collector" / "slurm" / "run-with-node-sampler.sh"
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "node.prom").write_text('node_cpu_seconds_total{cpu="0",mode="user"} 7.5\n')
            (tmp / "ipmi.prom").write_text("ipmi_dcmi_power_consumption_watts 952\n")
            env = dict(os.environ, NODE_EXPORTER_URL="file://" + str(tmp / "node.prom"),
                       IPMI_EXPORTER_URL="file://" + str(tmp / "ipmi.prom"), SAMPLE_INTERVAL="3",
                       START_SECONDS="4", SLURM_JOB_ID="11")
            result = subprocess.run([str(script), str(tmp / "ev"), "--", "sleep", "7.5"], env=env,
                                    capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            node = [float(line.split("\t")[0]) for line in (tmp / "ev" / "node-samples.tsv").read_text().splitlines()]
            self.assertEqual([round(b - a) for a, b in zip(node, node[1:])][:2], [3, 3])  # exporters: 3 s only
            procs = sorted({float(line.split("\t")[0]) for line in
                            (tmp / "ev" / "process-samples.tsv").read_text().splitlines()})
            offsets = [round(t - procs[0]) for t in procs]
            self.assertEqual(offsets[:5], [0, 1, 2, 3, 6], offsets)  # 1 s steps for 4 s, then every 3 s
            self.assertIn("process_start_interval\t1 s for the first 4 s",
                          (tmp / "ev" / "job-info.tsv").read_text())
            refused = subprocess.run([str(script), str(tmp / "ev2"), "--", "true"],
                                     env=dict(env, START_SECONDS="x"), capture_output=True, text=True, timeout=30)
            self.assertEqual(refused.returncode, 2)


class SamplerTests(unittest.TestCase):
    def test_sampler_records_processes_and_passes_signals_on(self):
        script = ROOT / "collector" / "slurm" / "run-with-node-sampler.sh"
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "node.prom").write_text('node_cpu_seconds_total{cpu="0",mode="user"} 7.5\n')
            (tmp / "ipmi.prom").write_text("ipmi_dcmi_power_consumption_watts 952\n")
            (tmp / "work.sh").write_text(
                "trap 'echo usr1 > \"$1\"' USR1\n"
                "python3 -c 'import time\nt = time.time()\nwhile time.time() - t < 1.2: pass'\n"
                "awk 'BEGIN { for (i = 0; i < 3e7; i++) s += i }'\n"
                "read line; echo \"$line\" > \"$2\"\nexit 4\n")
            env = dict(os.environ, NODE_EXPORTER_URL="file://" + str(tmp / "node.prom"),
                       IPMI_EXPORTER_URL="file://" + str(tmp / "ipmi.prom"), SAMPLE_INTERVAL="0.3",
                       SLURM_JOB_ID="9")
            proc = subprocess.Popen([str(script), str(tmp / "ev"), "--", "bash", str(tmp / "work.sh"),
                                     str(tmp / "usr1.txt"), str(tmp / "stdin.txt")],
                                    env=env, stdin=subprocess.PIPE, text=True)
            import time
            time.sleep(0.8)
            proc.send_signal(10)  # SIGUSR1
            proc.stdin.write("hello\n")
            proc.stdin.close()
            self.assertEqual(proc.wait(timeout=60), 4)
            self.assertEqual((tmp / "usr1.txt").read_text().strip(), "usr1")
            self.assertEqual((tmp / "stdin.txt").read_text().strip(), "hello")
            samples = stages.read_process_samples(tmp / "ev" / "process-samples.tsv")
            programs = {stages.command_key(*group) for row in samples.values() for group in row}
            self.assertIn("python -c", programs)
            self.assertIn("work.sh", programs)
            cpu = max(c for row in samples.values() for g, (_, c, _) in row.items() if g[0] == "python3")
            self.assertGreater(cpu, 0.5)


if __name__ == "__main__":
    unittest.main()
