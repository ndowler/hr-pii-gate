import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

GATE = Path(__file__).with_name("hr_pii_gate.py").resolve()
SAMPLE = GATE.parent / "examples" / "hris-export.csv"


def run(*args, event=None):
    return subprocess.run(
        [sys.executable, str(GATE), *map(str, args)],
        input=None if event is None else (event if isinstance(event, str) else json.dumps(event)),
        capture_output=True, text=True,
    )


class GateTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def write(self, text, name="data.csv", encoding="utf-8"):
        path = self.dir / name
        path.write_text(text, encoding=encoding)
        return path

    def hook(self, *args, **event):
        return run("--hook", *args, event={"cwd": str(self.dir), **event})

    def test_default_output_is_the_articles_eight_fields(self):
        out = self.dir / "clean.csv"
        self.assertEqual(run(SAMPLE).returncode, 1)
        self.assertEqual(run(SAMPLE, "--out", out).returncode, 0)
        with open(out, newline="") as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[0], [
            "Employee ID", "Department", "Job Title", "Start Date", "Location",
            "Manager ID", "Employment Status", "Benefits Plan Name"])
        self.assertEqual(len(rows), 4)
        self.assertEqual(run(out).returncode, 0)
        self.assertEqual(run(SAMPLE, "--out", out).returncode, 2)  # no overwrite

    def test_every_red_category(self):
        for header in (
            "SSN", "EmployeeSSN", "social_security_number", "Base Salary", "PayGrade", "Total Compensation",
            "Health Insurance Election", "Medical Conditions", "Dependents", "Benefits Tier",
            "Disciplinary Record", "Visa Status", "Immigration Status", "Background Check Result",
            "Sexual Orientation", "Union Membership",
        ):
            with self.subTest(header):
                self.assertIn("RED", run(self.write(f"{header}\nx\n")).stdout)

    def test_need_narrows_and_refuses_red_and_typos(self):
        out = self.dir / "clean.csv"
        self.assertEqual(run(SAMPLE, "--need", "department,Notes", "--out", out).returncode, 0)
        self.assertEqual(out.read_text().splitlines()[0], "Department,Benefits Plan Name,Notes")
        self.assertIn("never kept", run(SAMPLE, "--need", "ssn").stderr)
        self.assertIn("no such column", run(SAMPLE, "--need", "departmnt").stderr)

    def test_ssn_in_values_is_red_and_never_printed(self):
        for text in ("Title\n900-00-0001\n", "Title\nEngineer,900-00-0001\n", "900-00-0001,Ada\n"):
            with self.subTest(text):
                result = run(self.write(text))
                self.assertIn("RED", result.stdout)
                self.assertNotIn("900", result.stdout)

    def test_excel_encoding(self):
        out = self.dir / "clean.csv"
        run(self.write("Title,SSN\nChargé,1\n", encoding="cp1252"), "--out", out)
        self.assertEqual(out.read_text(encoding="utf-8").splitlines(), ["Title", "Chargé"])

    def test_hook_blocks_each_route_to_a_red_file(self):
        path = self.write("Title,SSN\nEngineer,1\n", "my export (1).csv")
        plain = self.write("Title,SSN\nEngineer,1\n")
        for event in (
            {"tool_input": {"file_path": str(path)}},
            {"tool_input": {"path": "data.csv", "pattern": "x"}},
            {"tool_input": {"command": "cat data.csv | head"}},
            {"tool_input": {"command": "cat *.csv"}},
            {"tool_input": {"command": f'cat "{path}"'}},
            {"prompt": "summarize @data.csv"},
            {"prompt": f'summarize @"{path}"'},
        ):
            with self.subTest(event):
                self.assertEqual(self.hook(**event).returncode, 2)
        self.assertEqual(self.hook(prompt="what is data.csv?").returncode, 0)
        self.assertEqual(self.hook(tool_input={"file_path": str(GATE)}).returncode, 0)
        self.assertTrue(plain.exists())

    def test_hook_allows_only_its_own_command_alone(self):
        path = self.write("Title,SSN\nEngineer,1\n", "my export (1).csv")
        blocked = self.hook(tool_input={"file_path": str(path)})
        command = blocked.stderr.strip().splitlines()[-1].strip()
        self.assertEqual(self.hook(tool_input={"command": command}).returncode, 0)
        for extra in ("; cat {}", " && cat {}", "\ncat {}", " $(cat {})", " (cat {})"):
            with self.subTest(extra):
                attack = command + extra.format(f'"{path}"')
                self.assertEqual(self.hook(tool_input={"command": attack}).returncode, 2)

    def test_hook_policy_beats_a_clean_file_made_with_wider_need(self):
        path = self.write("Name,Title\nAda,Engineer\n")
        event = {"tool_input": {"file_path": str(path)}}
        self.assertEqual(self.hook(**event).returncode, 2)
        self.assertEqual(self.hook("--need", "name,title", **event).returncode, 0)

    def test_hook_fails_closed(self):
        self.assertEqual(run("--hook", event="not json").returncode, 2)
        bad = self.dir / "bad.csv"
        bad.write_bytes(b"Title\n\x81\xff\n")
        self.assertEqual(self.hook(tool_input={"file_path": str(bad)}).returncode, 2)


if __name__ == "__main__":
    unittest.main()
