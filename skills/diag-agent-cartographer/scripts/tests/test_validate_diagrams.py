import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = SKILL_ROOT / "scripts" / "validate_diagrams.py"


def load_module():
    spec = importlib.util.spec_from_file_location("validate_diagrams", SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


validate_diagrams = load_module()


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

    def test_infer_er_block_with_arrow(self) -> None:
        body = (
            "@startuml orders-er\n"
            "entity Order {\n"
            "  * id : uuid\n"
            "}\n"
            "entity LineItem {\n"
            "  * id : uuid\n"
            "}\n"
            "Order --> LineItem\n"
            "@enduml\n"
        )
        self.assertEqual(validate_diagrams.infer_diagram_type(body), "er")

    def test_infer_er_crows_foot(self) -> None:
        body_one_to_many = (
            "@startuml catalog-er\n"
            "entity Customer\n"
            "entity Invoice\n"
            "Customer ||--o{ Invoice\n"
            "@enduml\n"
        )
        body_many_to_one = (
            "@startuml catalog-er-rev\n"
            "entity Invoice\n"
            "entity Customer\n"
            "Invoice }o--|| Customer\n"
            "Invoice --> Customer\n"
            "@enduml\n"
        )
        self.assertEqual(validate_diagrams.infer_diagram_type(body_one_to_many), "er")
        self.assertEqual(validate_diagrams.infer_diagram_type(body_many_to_one), "er")

    def test_infer_sequence_with_entity_participant(self) -> None:
        body = (
            "@startuml entity-seq\n"
            "entity Foo\n"
            "entity Bar\n"
            "Foo -> Bar: notify\n"
            "Bar --> Foo: ack\n"
            "@enduml\n"
        )
        self.assertEqual(validate_diagrams.infer_diagram_type(body), "sequence")


if __name__ == "__main__":
    unittest.main()
