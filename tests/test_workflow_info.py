import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "collector"))
sys.path.insert(0, str(ROOT / "tests"))
import workflow_info as wi  # noqa: E402
import collect_slurm_job_metadata as slurm  # noqa: E402
from test_run_parameters import evidence, SACCT, WORKFLOW  # noqa: E402

SUB = "http://141.20.184.157:8080/vivo/individual/fonda-group-"
LISTS = {"subprojects": [(SUB + "a1", "A1: Query-driven"), (SUB + "b6", "B6: Energy profiles"),
                         (SUB + "s1", "S1: Testbeds")],
         "application_domain": [("http://example.org/vivo-import/run-metadata/domain/bioinformatics",
                                 "Bioinformatics"),
                                ("http://example.org/vivo-import/run-metadata/domain/cfd",
                                 "Computational Fluid Dynamics")],
         "research_field": [("http://example.org/vivo-import/run-metadata/field/biology", "Biology"),
                            ("http://example.org/vivo-import/run-metadata/field/physics", "Physics")]}


class TtyInput(io.StringIO):
    def isatty(self):
        return True


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class ListTests(unittest.TestCase):
    def test_pages_are_read_until_the_total(self):
        pages = {1: [{"URI": "u1", "label": "B"}, {"URI": "u2", "label": "a"}], 2: [{"URI": "u3", "label": "C"}]}

        def opener(url, timeout):
            page = int(url.split("page=")[1])
            return FakeResponse(json.dumps({"totalCount": 3, "individuals": pages.get(page, [])}).encode())

        self.assertEqual(wi.vivo_list("x", opener=opener), [("u2", "a"), ("u1", "B"), ("u3", "C")])

    def test_unreachable_vivo(self):
        def opener(url, timeout):
            raise OSError("no network")

        self.assertIsNone(wi.vivo_list("x", opener=opener))


class ResolveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.file = Path(self.tmp.name) / "workflow.tsv"

    def tearDown(self):
        self.tmp.cleanup()

    def test_ask_once(self):
        answers = TtyInput("Simulates a damped harvester in turbulence.\n2 3\n2\n9\n2\nnot-an-address\n\n")
        err = io.StringIO()
        info = wi.resolve(self.file, WORKFLOW, {}, "ask", True, stdin=answers, stream=err, lists=LISTS)
        self.assertEqual(info["purpose"], "Simulates a damped harvester in turbulence.")
        self.assertEqual(info["subprojects"], SUB + "b6," + SUB + "s1")
        self.assertEqual(info["research_field"], "http://example.org/vivo-import/run-metadata/field/physics")
        self.assertEqual(info["application_domain"], "http://example.org/vivo-import/run-metadata/domain/cfd")
        self.assertEqual(info["publications"], "")
        self.assertEqual(err.getvalue().count("try again"), 2)
        self.assertEqual(wi.read(self.file), info)
        again = wi.resolve(self.file, WORKFLOW, {}, "ask", True, stdin=io.StringIO(""), stream=io.StringIO())
        self.assertEqual(again, info)

    def test_settings_preset_skip_questions(self):
        preset = {"purpose": "P", "subprojects": SUB + "a1", "application_domain": "", "publications": ""}
        info = wi.resolve(self.file, WORKFLOW, {k: v for k, v in preset.items() if v}, "ask", True,
                          stdin=TtyInput("\n2\nhttps://vivo-fonda.hu-berlin.de/vivo/individual/pub1\n"),
                          stream=io.StringIO(), lists=LISTS)
        self.assertEqual(info["purpose"], "P")
        self.assertEqual(info["publications"], "https://vivo-fonda.hu-berlin.de/vivo/individual/pub1")

    def test_no_terminal_and_dry_run_do_not_ask(self):
        err = io.StringIO()
        self.assertEqual(wi.resolve(self.file, WORKFLOW, {}, "ask", True, stdin=io.StringIO(""), stream=err), {})
        self.assertIn("NOTE: the workflow page is published without", err.getvalue())
        err = io.StringIO()
        wi.resolve(self.file, WORKFLOW, {}, "propose", True, stream=err)
        self.assertIn("when you publish you will be asked", err.getvalue())
        self.assertFalse(self.file.exists())


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.info = self.root / "workflow.tsv"
        wi.write(self.info, WORKFLOW, {"purpose": "Simulates a damped harvester.", "subprojects": SUB + "s1",
                                       "application_domain": LISTS["application_domain"][1][0],
                                       "research_field": LISTS["research_field"][1][0],
                                       "publications": ""})

    def tearDown(self):
        self.tmp.cleanup()

    def collect(self, *extra):
        job = "1697689"
        ev = self.root / f"ev-{job}"
        if not ev.exists():
            ev = evidence(self.root, job, 100)
        (self.root / "sacct.txt").write_text(SACCT.format(job=job))
        out = self.root / ("out" + str(len(list(self.root.glob("out*")))))
        argv = ["--job-id", job, "--evidence-dir", str(ev), "--output-dir", str(out),
                "--sacct-file", str(self.root / "sacct.txt"), "--workflow-uri", WORKFLOW,
                "--run-operator-uri", "https://fonda.hu-berlin.de/?page_id=2066#YagmurKati", "--no-carbon",
                "--no-stages", "--no-parameters", "--workflow-info-file", str(self.info),
                "--code-repo-url", "https://github.com/YagmurKati/harvester-openfoam-verification",
                "--language-uri", "http://example.org/vivo-import/run-metadata/language/python", *extra]
        with mock.patch("sys.stdout", io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
            slurm.main(argv)
        ttl = (out / "run.ttl").read_text()
        blocks = [b for b in ttl.split("\n\n") if b.startswith("<" + WORKFLOW + ">")]
        self.assertEqual(len(blocks), 1)
        return blocks[0]

    def test_first_run_writes_the_workflow_page(self):
        page = self.collect("--workflow-label", "Energy harvesting from turbulence with a damped 2D body")
        self.assertIn('rm:purpose "Simulates a damped harvester."@en', page)
        self.assertIn(f"rm:subproject <{SUB}s1>", page)
        self.assertIn("rm:applicationDomain <http://example.org/vivo-import/run-metadata/domain/cfd>", page)
        self.assertIn("rm:researchField <http://example.org/vivo-import/run-metadata/field/physics>", page)
        self.assertIn('rm:workflowCodeLink "https://github.com/YagmurKati/harvester-openfoam-verification"', page)
        self.assertIn("rm:language <http://example.org/vivo-import/run-metadata/language/python>", page)

    def test_later_runs_leave_it_and_update_workflow_writes_again(self):
        self.assertNotIn("rm:purpose", self.collect())
        self.assertIn("rm:purpose", self.collect("--update-workflow"))


if __name__ == "__main__":
    unittest.main()
