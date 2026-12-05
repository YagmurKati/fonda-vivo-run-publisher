import io
import json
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
import run_parameters as rp  # noqa: E402
import collect_slurm_job_metadata as slurm  # noqa: E402

TZ = ZoneInfo("Europe/Berlin")
WORKFLOW = "http://example.org/vivo-import/run-metadata/workflow/turbulence-energy-harvesting-2d-body"
RUN_CASE = ("python3 -B /x/openfoam-verification/scripts/run_case.py --build /b/b-build-ram-1679126 "
            "--profile spalding-coarse-wall-2e-2 --run-id vivo-test-{job} --mpi-ranks 1 "
            "--trial-root /x/vivo-test/openfoam-verification-trials --end-time-star {tmax} --seed-label 31 "
            "--damping 0.005 --keep-checkpoints 3 --initial-dt 0.05 --max-dt 0.5 --in-memory-retry "
            "--courant-limit 1.0 --recover-fpe")


class TtyInput(io.StringIO):
    def isatty(self):
        return True


class CommandLineTests(unittest.TestCase):
    def test_long_options_of_the_program(self):
        program, options = rp.command_options("python3", RUN_CASE.format(job=7, tmax=100))
        self.assertEqual(program, "run_case.py")
        found = dict(options)
        self.assertEqual(found["end-time-star"], "100")
        self.assertEqual(found["damping"], "0.005")
        self.assertEqual(found["in-memory-retry"], "on")
        self.assertNotIn("B", found)  # interpreter options are not settings

    def test_forms_of_options(self):
        _, options = rp.command_options("app", "/opt/app --a=1 --b -2 --c --d x pos --e")
        self.assertEqual(options, [("a", "1"), ("b", "-2"), ("c", "on"), ("d", "x"), ("e", "on")])

    def test_cut_command_line_drops_the_last_word(self):
        line = ("app --a 1 " + "--b " + "x" * 400)[:300]
        self.assertEqual(rp.command_options("app", line)[1], [("a", "1"), ("b", "on")])

    def test_inline_code_is_skipped(self):
        self.assertEqual(rp.command_options("python3", "python3 -c import x --tmax 1")[1], [])


class FileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def read(self, name, text):
        path = self.dir / name
        path.write_text(text)
        return dict(rp.read_parameter_file(path))

    def test_formats(self):
        self.assertEqual(self.read("c.json", '{"solver": {"tmax": 100, "fast": true}, "seeds": [1, 2]}'),
                         {"solver.tmax": "100", "solver.fast": "true", "seeds": "1, 2"})
        if rp.tomllib:
            self.assertEqual(self.read("c.toml", 'seed = 31\n[solver]\ntmax = 100\n'),
                             {"seed": "31", "solver.tmax": "100"})
        self.assertEqual(rp._simple_yaml("seed: 31\nsolver:\n  tmax: 100  # end\n  dt: '0.05'\n"),
                         [("seed", "31"), ("solver.tmax", "100"), ("solver.dt", "0.05")])
        self.assertEqual(self.read("c.ini", "[solver]\ntmax = 100\n"), {"solver.tmax": "100"})
        self.assertEqual(self.read("c.cfg", "seed = 31\n"), {"seed": "31"})
        self.assertEqual(self.read("run.env", "# x\nexport TMAX=100\nSEED='31' # seed\nnot a setting\n"),
                         {"TMAX": "100", "SEED": "31"})


def evidence(root, job, tmax, config_tmax=100, extra_files=True):
    ev = root / f"ev-{job}"
    (ev / "parameter-files").mkdir(parents=True)
    start = datetime(2026, 12, 5, 17, 0, 53, tzinfo=TZ).timestamp()
    (ev / "node-samples.tsv").write_text("".join(
        f"{start + i:.3f}\t{1000 + 40.0 * i:.3f}\t256\t650\n" for i in range(52)))
    (ev / "job-info.tsv").write_text(f"slurm_job_id\t{job}\nhostname\thpc-cms01-005\nsample_interval_seconds\t1\n")
    line = RUN_CASE.format(job=job, tmax=tmax)
    (ev / "process-samples.tsv").write_text("".join(
        f"{start + i:.3f}\t1\t{0.9 * i:.2f}\t50000\tpython3\t{line}\n" for i in range(52)))
    (ev / "parameter-files" / "1-config.json").write_text(json.dumps({"solver": {"tmax": config_tmax}}))
    rows = [f"parameters\tconfig/run.json\t30\t{'a' * 64}\tparameter-files/1-config.json"]
    if extra_files:
        rows += [f"input\tconfig/forcing-seed-31/forcingCoeffs\t123456\t{'b' * 64}\t-",
                 "input\tdata/missing.dat\tmissing\t-\t-"]
    (ev / "input-files.tsv").write_text("\n".join(rows) + "\n")
    (ev / "parameters.tsv").write_text("forcing-amplitude\t0.3\t\tamplitude of the forcing\n")
    return ev


class CollectTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_sources_and_run_specific_values(self):
        params, inputs = rp.collect(evidence(self.root, "1697672", 100), "1697672")
        by_name = {p["name"]: p for p in params}
        self.assertEqual(by_name["end-time-star"]["source"], "run_case.py")
        self.assertEqual(by_name["solver.tmax"]["source"], "run.json")
        self.assertEqual(by_name["forcing-amplitude"]["meaning"], "amplitude of the forcing")
        self.assertTrue(by_name["run-id"]["run_specific"])
        self.assertFalse(by_name["build"]["run_specific"])  # 1679126 is another job's ID
        self.assertEqual(len(inputs), 3)

    def test_configuration_id(self):
        a = rp.configuration_id(*rp.collect(evidence(self.root, "1697672", 100), "1697672"))
        b = rp.configuration_id(*rp.collect(evidence(self.root, "1697680", 100), "1697680"))
        c = rp.configuration_id(*rp.collect(evidence(self.root, "1697681", 10), "1697681"))
        self.assertEqual(a, b)  # only the run ID differs
        self.assertNotEqual(a, c)
        d = rp.configuration_id(*rp.collect(evidence(self.root, "1697682", 100, extra_files=False), "1697682"))
        self.assertNotEqual(a, d)  # input files count

    def test_conflicting_names(self):
        ev = evidence(self.root, "5", 100)
        (ev / "parameters.tsv").write_text("damping\t9\t\t\n")
        names = {p["name"]: p["value"] for p in rp.collect(ev, "5")[0]}
        self.assertEqual(names["damping"], "0.005")
        self.assertEqual(names["damping (vivo-param)"], "9")


class ResolveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.file = self.root / "settings.tsv"
        self.params = rp.collect(evidence(self.root, "1697672", 100), "1697672")[0]

    def tearDown(self):
        self.tmp.cleanup()

    def number(self, name):
        return [p["name"] for p in self.params].index(name) + 1

    def test_ask_once_then_reuse(self):
        hide = f"{self.number('keep-checkpoints')} {self.number('trial-root')}-{self.number('trial-root')}\n"
        shown = [p for p in self.params if not p["run_specific"]
                 and p["name"] not in ("keep-checkpoints", "trial-root")]
        answers = TtyInput(hide + "y\n" + "".join(
            "N m s/rad\nrotational damping coefficient\n" if p["name"] == "damping" else "\n\n"
            for p in shown))
        err = io.StringIO()
        resolved = rp.resolve(self.params, self.file, WORKFLOW, "ask", stdin=answers, stream=err)
        by_name = {p["name"]: p for p in resolved}
        self.assertFalse(by_name["keep-checkpoints"]["show"])
        self.assertFalse(by_name["run-id"]["show"])
        self.assertTrue(by_name["end-time-star"]["show"])
        self.assertEqual(rp.parameter_text(by_name["damping"]),
                         "damping = 0.005 N m s/rad (rotational damping coefficient)")
        saved = rp.read_settings(self.file)
        self.assertNotIn("run-id", saved)
        again = rp.resolve(rp.collect(evidence(self.root, "1697690", 100), "1697690")[0], self.file, WORKFLOW,
                           "ask", stdin=io.StringIO(""), stream=io.StringIO())
        self.assertEqual({p["name"] for p in again if p["show"]},
                         {p["name"] for p in resolved if p["show"]})

    def test_wrong_numbers_are_asked_again(self):
        answers = TtyInput("x\n999\n\n\n")
        err = io.StringIO()
        rp.resolve(self.params, self.file, WORKFLOW, "ask", stdin=answers, stream=err)
        self.assertEqual(err.getvalue().count("try again"), 2)
        self.assertTrue(all(s["show"] for s in rp.read_settings(self.file).values()))

    def test_propose_and_no_terminal(self):
        err = io.StringIO()
        rp.resolve(self.params, self.file, WORKFLOW, "propose", stream=err)
        self.assertIn("run-id = vivo-test-1697672   [run_case.py; changes every run", err.getvalue())
        self.assertFalse(self.file.exists())
        with self.assertRaisesRegex(ValueError, "not confirmed") as caught:
            rp.resolve(self.params, self.file, WORKFLOW, "ask", stdin=io.StringIO(""), stream=io.StringIO())
        self.assertIn("end-time-star\tshow", str(caught.exception))


SACCT = """\
{job}|harvester-vivo-test|COMPLETED|2026-12-05T17:00:53|2026-12-05T17:01:45|52|00:53.569|1|||hpc-cms01-005|1|standard|0:0|billing=1,cpu=1,mem=8G,node=1
{job}.batch|batch|COMPLETED|2026-12-05T17:00:53|2026-12-05T17:01:45|52|00:53.569|1|420000K|20010|hpc-cms01-005|1||0:0|billing=1,cpu=1,mem=8G,node=1
"""


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.settings = self.root / "settings.tsv"

    def tearDown(self):
        self.tmp.cleanup()

    def collect(self, job, tmax, *extra):
        ev = evidence(self.root, job, tmax)
        (self.root / f"sacct-{job}.txt").write_text(SACCT.format(job=job))
        argv = ["--job-id", job, "--evidence-dir", str(ev), "--output-dir", str(self.root / f"out-{job}"),
                "--sacct-file", str(self.root / f"sacct-{job}.txt"), "--workflow-uri", WORKFLOW,
                "--run-operator-uri", "https://fonda.hu-berlin.de/?page_id=2066#YagmurKati", "--no-carbon",
                "--no-stages", "--parameters-file", str(self.settings), *extra]
        with mock.patch("sys.stdout", io.StringIO()), mock.patch("sys.stderr", io.StringIO()) as err:
            slurm.main(argv)
        return (self.root / f"out-{job}" / "run.ttl").read_text(), err.getvalue()

    def test_run_page_values(self):
        rp.write_settings(self.settings, WORKFLOW, {
            "end-time-star": dict(show=True, unit="", meaning="end time, nondimensional"),
            "damping": dict(show=True, unit="N m s/rad", meaning=""),
            "keep-checkpoints": dict(show=False, unit="", meaning="")})
        ttl, err = self.collect("1697672", 100, "--confirm-stages", "propose")
        self.assertIn('rm:runParameter "end-time-star = 100 (end time, nondimensional)"', ttl)
        self.assertIn('rm:runParameter "damping = 0.005 N m s/rad"', ttl)
        self.assertIn('rm:runParameter "solver.tmax = 100"', ttl)  # new: shown by default
        self.assertNotIn("keep-checkpoints", ttl)
        self.assertNotIn("run-id", ttl)
        self.assertIn('rm:inputFile "config/forcing-seed-31/forcingCoeffs (123.5 kB, SHA-256 ' + "b" * 64, ttl)
        self.assertIn("rm:inputFile \"data/missing.dat (missing when the job started)\"", ttl)
        self.assertIn("WARNING: input file data/missing.dat was missing", err)
        self.assertIn("rm:runConfiguration", ttl)
        same, _ = self.collect("1697699", 100, "--confirm-stages", "propose")
        other, _ = self.collect("1697700", 10, "--confirm-stages", "propose")
        conf = lambda text: text.split('rm:runConfiguration "')[1][:16]  # noqa: E731
        self.assertEqual(conf(ttl), conf(same))
        self.assertNotEqual(conf(ttl), conf(other))
        subprocess.run([sys.executable, str(ROOT / "publisher" / "publish_vivo.py"),
                        str(self.root / "out-1697672" / "run.ttl"), "--dry-run"], check=True,
                       capture_output=True, text=True)

    def test_no_parameters(self):
        ttl, _ = self.collect("1697672", 100, "--no-parameters")
        self.assertNotIn("rm:runParameter", ttl)
        self.assertNotIn("rm:runConfiguration", ttl)


class SamplerTests(unittest.TestCase):
    def test_parameter_and_input_files(self):
        script = ROOT / "collector" / "slurm" / "run-with-node-sampler.sh"
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "node.prom").write_text('node_cpu_seconds_total{cpu="0",mode="user"} 7.5\n')
            (tmp / "ipmi.prom").write_text("ipmi_dcmi_power_consumption_watts 952\n")
            (tmp / "config.json").write_text('{"tmax": 100}')
            (tmp / "mesh.bin").write_bytes(b"x" * 1000)
            (tmp / "work.sh").write_text(
                f'"{ROOT}/collector/slurm/vivo-param" amplitude 0.3 "" "forcing amplitude"\n'
                "python3 -c 'import time; time.sleep(0.6)'\n")
            env = dict(os.environ, NODE_EXPORTER_URL="file://" + str(tmp / "node.prom"),
                       IPMI_EXPORTER_URL="file://" + str(tmp / "ipmi.prom"), SAMPLE_INTERVAL="0.3",
                       SLURM_JOB_ID="9", VIVO_PARAMETER_FILES="config.json gone.ini",
                       VIVO_INPUT_FILES="*.bin nothing*.dat")
            result = subprocess.run([str(script), str(tmp / "ev"), "--", "bash", "work.sh"], cwd=tmp, env=env,
                                    capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            rows = [line.split("\t") for line in (tmp / "ev" / "input-files.tsv").read_text().splitlines()]
            self.assertEqual([r[:3] for r in rows], [["parameters", "config.json", "13"],
                                                     ["parameters", "gone.ini", "missing"],
                                                     ["input", "mesh.bin", "1000"],
                                                     ["input", "nothing*.dat", "missing"]])
            self.assertEqual(rows[2][3], __import__("hashlib").sha256(b"x" * 1000).hexdigest())
            self.assertEqual((tmp / "ev" / "parameter-files" / "1-config.json").read_text(), '{"tmax": 100}')
            self.assertEqual((tmp / "ev" / "parameters.tsv").read_text(), "amplitude\t0.3\t\tforcing amplitude\n")
            params = {p["name"]: p["value"] for p in rp.collect(tmp / "ev", "9")[0]}
            self.assertEqual(params, {"tmax": "100", "amplitude": "0.3"})


if __name__ == "__main__":
    unittest.main()
