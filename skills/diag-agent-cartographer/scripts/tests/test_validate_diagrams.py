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
        self.root = Path(self.tmp.name) / "artifacts"
        self.root.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_validator(self, project_root: Path | None = None) -> tuple[int, dict]:
        proj = project_root or Path(self.tmp.name)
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

    def test_inline_prose_startuml_ignored_before_diagram(self) -> None:
        (self.root / "prose.md").write_text(
            "# Architecture Notes\n\n"
            "Inline prose mentions (`@startuml ... @enduml`) and `@startuml inline-prose` before the diagram.\n\n"
            "```plantuml\n"
            "@startuml ctx\n"
            "' @type: component\n"
            "[Gateway]\n"
            "@enduml\n"
            "```\n",
            encoding="utf-8",
        )
        code, data = self.run_validator()
        self.assertEqual(code, 0, f"Unexpected errors: {data}")
        self.assertTrue(data["ok"])
        self.assertEqual(data["diagrams_checked"], 1)

    def test_unclosed_startuml_reads_to_eof(self) -> None:
        (self.root / "unclosed.md").write_text(
            "Prose before (`@startuml ... @enduml`).\n"
            "```plantuml\n"
            "@startuml fallback-id\n"
            "' @type: component\n"
            "' Inline mention of `@enduml` does not close the block\n"
            "[Service]\n"
            "' @id: tail-id\n",
            encoding="utf-8",
        )
        diagrams = validate_diagrams.extract_diagrams(self.root)
        self.assertEqual(len(diagrams), 1)
        self.assertEqual(diagrams[0].diagram_id, "tail-id")
        self.assertIn("[Service]", diagrams[0].source)
        self.assertTrue(diagrams[0].source.endswith("' @id: tail-id"))

    def test_host_path_leaks_rejected(self) -> None:
        # Build leaked targets dynamically so test literals stay clean and explicit.
        u_root = "/" + "Users/dev/arch.md"
        h_root = "/" + "home/dev/arch.md"
        f_uri = "file://" + u_root
        win_path = "C:" + "\\repo\\arch.md"
        tilde_path = "~" + "/repo/arch.md"
        cdn_url = "https://file+.vscode-resource.vscode-cdn.net/ws/src/foo.dart#L10"
        pct_u_root = "%2FUsers%2Fdev%2Farch.md"
        pct_win_path = "C%3A%5Crepo%5Carch.md"

        (self.root / "target.md").write_text("# Target\n", encoding="utf-8")
        (self.root / "leaks.md").write_text(
            "```plantuml\n"
            "@startuml leak-map\n"
            "' @type: component\n"
            f'component "F [[{f_uri}]]" as F\n'
            f'component "U [[{u_root}]]" as U\n'
            f'component "H [[{h_root}]]" as H\n'
            f'component "W [[{win_path}]]" as W\n'
            f'component "T [[{tilde_path}]]" as T\n'
            f'component "C [[{cdn_url}]]" as C\n'
            f'component "PU [[{pct_u_root}]]" as PU\n'
            f'component "PW [[{pct_win_path}]]" as PW\n'
            f'component "TipLeak [[target.md{{{u_root}}}Label]]" as TL\n'
            f'component "LblLeak [[target.md{{ok}}{f_uri}]]" as LL\n'
            "@enduml\n"
            "```\n",
            encoding="utf-8",
        )
        code, data = self.run_validator()
        self.assertEqual(code, 1)
        self.assertFalse(data["ok"])
        leaks = [e for e in data["errors"] if e["kind"] == "host_path_leak"]
        self.assertEqual(len(leaks), 10, f"Expected 10 host leaks, got: {leaks}")
        leak_targets = {e["target"] for e in leaks}
        self.assertEqual(
            leak_targets,
            {f_uri, u_root, h_root, win_path, tilde_path, cdn_url, pct_u_root, pct_win_path},
        )

    def test_relative_users_routes_fences_and_slugs_allowed(self) -> None:
        users_dir = Path(self.tmp.name) / "src" / "users"
        home_dir = Path(self.tmp.name) / "home"
        users_dir.mkdir(parents=True, exist_ok=True)
        home_dir.mkdir(parents=True, exist_ok=True)
        (users_dir / "service.py").write_text("def get_user():\n    return True\n", encoding="utf-8")
        (home_dir / "view.md").write_text("# Home View\n", encoding="utf-8")

        (self.root / "guide.md").write_text(
            "# Guide\n\n"
            "Inline code span ```not-a-fence``` keeps headings active.\n\n"
            "## L1\n\n"
            "## The `<svg><a>` Bridge <span>v2</span>\n\n"
            "````markdown\n"
            "```text\n"
            "## Ignored Inside Four-Backtick Fence\n"
            "```\n"
            "````\n\n"
            "## After Outer Fence\n",
            encoding="utf-8",
        )
        (self.root / "routes.md").write_text(
            "```plantuml\n"
            "@startuml users-seq\n"
            "' @type: sequence\n"
            "participant Client\n"
            'participant "Users [[../src/users/service.py#L1{TightTip}NoSpaceLabel]]" as U\n'
            'participant "Home [[../home/view.md{HomeTip}HomeView]]" as H\n'
            'participant "Bridge [[guide.md#the-svga-bridge-v2{Slug}Bridge]]" as B\n'
            'participant "Level [[guide.md#l1{L1 heading}L1]]" as L\n'
            'participant "After [[guide.md#after-outer-fence]]" as A\n'
            "Client -> U : GET /users/me (profile:String)\n"
            "U --> H : GET /api/home/dashboard\n"
            "@enduml\n"
            "```\n",
            encoding="utf-8",
        )
        code, data = self.run_validator()
        self.assertEqual(code, 0, f"Unexpected errors: {data}")
        self.assertTrue(data["ok"])

        # Confirm heading inside 4-backtick fence was NOT indexed
        (self.root / "bad_fenced_heading.md").write_text(
            "```plantuml\n"
            "@startuml bad-fenced\n"
            "' @type: component\n"
            'component "X [[guide.md#ignored-inside-four-backtick-fence]]" as X\n'
            "@enduml\n"
            "```\n",
            encoding="utf-8",
        )
        code2, data2 = self.run_validator()
        self.assertEqual(code2, 1)
        self.assertEqual([e["kind"] for e in data2["errors"]], ["broken_hyperlink"])

    def test_broken_hyperlinks_rejected(self) -> None:
        src_dir = Path(self.tmp.name) / "src"
        src_dir.mkdir(parents=True, exist_ok=True)
        (src_dir / "foo.dart").write_text("void main() {}\n", encoding="utf-8")
        (self.root / "target.md").write_text("# Present Heading\n", encoding="utf-8")

        (self.root / "broken-links.md").write_text(
            "```plantuml\n"
            "@startuml broken-links\n"
            "' @type: component\n"
            'component "MissingFile [[missing.md#s{t} L]]" as M\n'
            'component "MissingAnchor [[target.md#absent-section{tip} Sec]]" as A\n'
            'component "OutOfRangeLine [[../src/foo.dart#L50{line} Src]]" as L\n'
            "@enduml\n"
            "```\n",
            encoding="utf-8",
        )
        code, data = self.run_validator()
        self.assertEqual(code, 1)
        self.assertFalse(data["ok"])
        broken = [e for e in data["errors"] if e["kind"] == "broken_hyperlink"]
        self.assertEqual(
            {e["target"] for e in broken},
            {"missing.md#s", "target.md#absent-section", "../src/foo.dart#L50"},
        )

    def test_valid_relative_fragment_and_https_hyperlinks(self) -> None:
        src_dir = Path(self.tmp.name) / "src"
        src_dir.mkdir(parents=True, exist_ok=True)
        (src_dir / "foo.dart").write_text("class Foo {\n  void run() {}\n}\n", encoding="utf-8")

        (self.root / "detail.md").write_text(
            "# Service Detail\n\n"
            "## API Contract\n\n"
            "```plantuml\n"
            "@startuml api-seq\n"
            "' @type: sequence\n"
            "' @parent: overview.md#ctx\n"
            "participant Client\n"
            "participant API\n"
            "Client -> API : call\n"
            "@enduml\n"
            "```\n",
            encoding="utf-8",
        )
        (self.root / "overview.md").write_text(
            "# Domain Overview\n\n"
            "## Context Notes\n\n"
            "```plantuml\n"
            "@startuml ctx\n"
            "' @type: component\n"
            "' @child: API -> detail.md#api-seq\n"
            'component "API [[detail.md#api-seq{Sequence} Drill]]" as API\n'
            'component "Contract [[detail.md#api-contract{Heading} Spec]]" as Spec\n'
            'component "Source [[../src/foo.dart#L2{Code} Impl]]" as Impl\n'
            'component "Local [[#context-notes{Same doc} Notes]]" as Local\n'
            'component "Docs [[https://example.com/home/reference{Web} Docs]]" as Docs\n'
            "API --> Impl\n"
            "@enduml\n"
            "```\n",
            encoding="utf-8",
        )
        code, data = self.run_validator()
        self.assertEqual(code, 0, f"Unexpected validator failure: {data}")
        self.assertTrue(data["ok"])
        self.assertEqual(data["errors"], [])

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
