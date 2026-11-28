import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = SKILL_ROOT / "scripts" / "validate_diagrams.py"


class ValidateDiagramsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_validator(self, project_root: Path | None = None) -> tuple[int, dict]:
        proj = project_root or self.root
        proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--root",
                str(self.root),
                "--skill",
                str(SKILL_ROOT),
                "--project-root",
                str(proj),
            ],
            capture_output=True,
            text=True,
        )
        self.assertTrue(proc.stdout.strip(), f"stderr: {proc.stderr}")
        return proc.returncode, json.loads(proc.stdout)

    def test_valid_bidirectional_diagrams(self) -> None:
        (self.root / "overview.md").write_text(
            "```plantuml\n"
            "@startuml ctx\n"
            "' @type: component\n"
            "' @child: API -> detail.md#api-seq\n"
            "[API]\n"
            "@enduml\n"
            "```\n",
            encoding="utf-8",
        )
        (self.root / "detail.md").write_text(
            "```plantuml\n"
            "@startuml api-seq\n"
            "' @type: sequence\n"
            "' @parent: overview.md#ctx\n"
            "participant Client\n"
            "Client -> API: GET\n"
            "@enduml\n"
            "```\n",
            encoding="utf-8",
        )
        code, data = self.run_validator()
        self.assertEqual(code, 0)
        self.assertTrue(data["ok"])
        self.assertEqual(data["diagrams_checked"], 2)

    def test_broken_child_and_disallowed_type(self) -> None:
        (self.root / "bad.md").write_text(
            "```plantuml\n"
            "@startuml bad-gantt\n"
            "' @type: gantt\n"
            "' @child: Task -> missing.md#nope\n"
            "[Task] lasts 2 days\n"
            "@enduml\n"
            "```\n",
            encoding="utf-8",
        )
        code, data = self.run_validator()
        self.assertEqual(code, 1)
        kinds = {e["kind"] for e in data["errors"]}
        self.assertIn("disallowed_type", kinds)
        self.assertIn("broken_child", kinds)


if __name__ == "__main__":
    unittest.main()
