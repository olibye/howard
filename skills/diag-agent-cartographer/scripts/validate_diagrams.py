#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Validate PlantUML diagrams in BMad markdown artifacts for type, links, and syntax."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

STARTUML_RE = re.compile(r"@startuml(?:\s+([A-Za-z0-9_.-]+))?")
ENDUML_RE = re.compile(r"@enduml\b")
META_ID_RE = re.compile(r"^\s*'\s*@id:\s*([A-Za-z0-9_.-]+)\s*$")
META_TYPE_RE = re.compile(r"^\s*'\s*@type:\s*([A-Za-z0-9_.-]+)\s*$")
META_PARENT_RE = re.compile(r"^\s*'\s*@parent:\s*([^\s#]+)#([A-Za-z0-9_.-]+)\s*$")
META_CHILD_RE = re.compile(
    r"^\s*'\s*@child:\s*(.+?)\s*->\s*([^\s#]+)#([A-Za-z0-9_.-]+)\s*$"
)
ER_BLOCK_RE = re.compile(r"^\s*entity\b[^\n]*\{", re.M)
CROWS_FOOT_RE = re.compile(
    r"(?:\|\||\|o|o\||\}\||\}o)(?:--+|\.\.+|-[udlr]-|\.[udlr]\.)(?:\|\||o\||\|o|\|\{|o\{)"
)
SEQ_PARTICIPANT_RE = re.compile(
    r"^\s*(?:participant|actor|boundary|control|entity|database)\b[^\n{]*$", re.M
)


@dataclass
class Diagram:
    file: Path
    rel_file: str
    diagram_id: str
    line: int
    diagram_type: str | None
    parents: list[tuple[str, str]] = field(default_factory=list)
    children: list[tuple[str, str, str]] = field(default_factory=list)
    source: str = ""


def load_allowed_types(skill_root: Path, project_root: Path) -> tuple[set[str], list[str]]:
    """Resolve included minus excluded diagram types from customization."""
    warnings: list[str] = []
    resolver = project_root / "_bmad" / "scripts" / "resolve_customization.py"
    data: dict = {}
    if resolver.exists():
        proc = subprocess.run(
            [
                "uv",
                "run",
                str(resolver),
                "--skill",
                str(skill_root),
                "--project-root",
                str(project_root),
                "--key",
                "diagrams",
            ],
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0:
            try:
                data = json.loads(proc.stdout).get("diagrams", {})
            except json.JSONDecodeError:
                warnings.append("Failed to parse resolve_customization.py output; using defaults.")
        else:
            warnings.append("resolve_customization.py failed; using customize.toml defaults.")

    if not data:
        with (skill_root / "customize.toml").open("rb") as f:
            data = tomllib.load(f).get("diagrams", {})

    included = set(data.get("included_diagram_types", []))
    excluded = set(data.get("excluded_diagram_types", []))
    return included - excluded, warnings


def infer_diagram_type(body: str) -> str | None:
    """Infer PlantUML diagram type from explicit @type or body keywords."""
    for line in body.splitlines():
        m = META_TYPE_RE.match(line)
        if m:
            return m.group(1).lower()

    lower = body.lower()
    if any(k in lower for k in ("!include <c4/", "person(", "container(", "system(")):
        return "c4"
    # Detect ER blocks and Crow's-foot notation before sequence so ER entities with --> are not misclassified.
    if ER_BLOCK_RE.search(body) or CROWS_FOOT_RE.search(body):
        return "er"
    if SEQ_PARTICIPANT_RE.search(body) and ("->" in body or "-->" in body):
        return "sequence"
    if re.search(r"^\s*(class|interface|abstract\s+class|enum)\b", body, re.M):
        return "class"
    if re.search(r"^\s*state\b", body, re.M) or "[*]" in body:
        return "state"
    if re.search(r"^\s*usecase\b", body, re.M):
        return "usecase"
    if re.search(r"^\s*(component|\[[^\]]+\])\b", body, re.M):
        return "component"
    if re.search(r"^\s*(node|cloud|frame|folder)\b", body, re.M):
        return "deployment"
    if re.search(r"^\s*(start|stop|if\s*\(|while\s*\(|:[^;]+;)", body, re.M):
        return "activity"
    if re.search(r"^\s*object\b", body, re.M):
        return "object"
    if re.search(r"^\s*entity\b", body, re.M):
        return "er"
    return None


def extract_diagrams(root: Path) -> list[Diagram]:
    """Extract all @startuml...@enduml blocks from markdown files under root."""
    diagrams: list[Diagram] = []
    if not root.exists():
        return diagrams

    for md_file in sorted(root.rglob("*.md")):
        rel_file = md_file.relative_to(root).as_posix()
        lines = md_file.read_text(encoding="utf-8", errors="replace").splitlines()
        i = 0
        while i < len(lines):
            start_m = STARTUML_RE.search(lines[i])
            if not start_m:
                i += 1
                continue

            start_line = i + 1
            header_id = start_m.group(1)
            block_lines = [lines[i]]
            i += 1
            while i < len(lines):
                block_lines.append(lines[i])
                if ENDUML_RE.search(lines[i]):
                    break
                i += 1

            source = "\n".join(block_lines)
            meta_id = None
            parents: list[tuple[str, str]] = []
            children: list[tuple[str, str, str]] = []
            for bl in block_lines[1:-1]:
                if m := META_ID_RE.match(bl):
                    meta_id = m.group(1)
                elif m := META_PARENT_RE.match(bl):
                    parents.append((m.group(1), m.group(2)))
                elif m := META_CHILD_RE.match(bl):
                    children.append((m.group(1).strip(), m.group(2), m.group(3)))

            diagram_id = meta_id or header_id or f"line-{start_line}"
            diagrams.append(
                Diagram(
                    file=md_file,
                    rel_file=rel_file,
                    diagram_id=diagram_id,
                    line=start_line,
                    diagram_type=infer_diagram_type(source),
                    parents=parents,
                    children=children,
                    source=source,
                )
            )
            i += 1
    return diagrams


def resolve_ref(base_file: Path, root: Path, ref_path: str) -> str:
    """Resolve a relative reference path to a posix path relative to root."""
    candidate = (base_file.parent / ref_path).resolve()
    try:
        return candidate.relative_to(root.resolve()).as_posix()
    except ValueError:
        return ref_path


def check_plantuml_syntax(diagram: Diagram) -> str | None:
    """Run plantuml -tutxt -pipe if plantuml is installed."""
    if not shutil.which("plantuml"):
        return None
    proc = subprocess.run(
        ["plantuml", "-tutxt", "-pipe"],
        input=diagram.source,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout).strip()
        return err or "PlantUML syntax error"
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, help="Root folder containing BMad artifacts")
    parser.add_argument("--skill", required=True, help="Path to diag-agent-cartographer skill")
    parser.add_argument("--project-root", required=True, help="Project root containing _bmad/")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    skill_root = Path(args.skill).resolve()
    project_root = Path(args.project_root).resolve()

    allowed_types, warnings = load_allowed_types(skill_root, project_root)
    diagrams = extract_diagrams(root)

    errors: list[dict] = []
    index: dict[tuple[str, str], Diagram] = {}

    for d in diagrams:
        key = (d.rel_file, d.diagram_id)
        if key in index:
            errors.append(
                {
                    "kind": "duplicate_id",
                    "file": d.rel_file,
                    "line": d.line,
                    "diagram_id": d.diagram_id,
                    "message": f"Duplicate diagram id '{d.diagram_id}' in {d.rel_file}",
                }
            )
        index[key] = d

        if d.diagram_type is None:
            warnings.append(
                f"{d.rel_file}:{d.line} ({d.diagram_id}): could not infer diagram type; add `' @type: <type>`."
            )
        elif d.diagram_type not in allowed_types:
            errors.append(
                {
                    "kind": "disallowed_type",
                    "file": d.rel_file,
                    "line": d.line,
                    "diagram_id": d.diagram_id,
                    "diagram_type": d.diagram_type,
                    "message": f"Diagram type '{d.diagram_type}' is not in allowed types {sorted(allowed_types)}",
                }
            )

        if syntax_err := check_plantuml_syntax(d):
            errors.append(
                {
                    "kind": "syntax_error",
                    "file": d.rel_file,
                    "line": d.line,
                    "diagram_id": d.diagram_id,
                    "message": syntax_err,
                }
            )

    # Referential integrity checks
    for d in diagrams:
        for raw_path, target_id in d.parents:
            target_rel = resolve_ref(d.file, root, raw_path)
            target = index.get((target_rel, target_id))
            if not target:
                errors.append(
                    {
                        "kind": "broken_parent",
                        "file": d.rel_file,
                        "line": d.line,
                        "diagram_id": d.diagram_id,
                        "target": f"{raw_path}#{target_id}",
                        "message": f"@parent target '{raw_path}#{target_id}' not found",
                    }
                )
            else:
                has_backlink = any(
                    resolve_ref(target.file, root, c_path) == d.rel_file and c_id == d.diagram_id
                    for _, c_path, c_id in target.children
                )
                if not has_backlink:
                    errors.append(
                        {
                            "kind": "missing_child_backlink",
                            "file": target.rel_file,
                            "line": target.line,
                            "diagram_id": target.diagram_id,
                            "message": f"{target.rel_file}#{target.diagram_id} is referenced as @parent by {d.rel_file}#{d.diagram_id} but has no matching @child link",
                        }
                    )

        for elem, raw_path, target_id in d.children:
            target_rel = resolve_ref(d.file, root, raw_path)
            target = index.get((target_rel, target_id))
            if not target:
                errors.append(
                    {
                        "kind": "broken_child",
                        "file": d.rel_file,
                        "line": d.line,
                        "diagram_id": d.diagram_id,
                        "target": f"{raw_path}#{target_id}",
                        "message": f"@child '{elem}' target '{raw_path}#{target_id}' not found",
                    }
                )
            else:
                has_backlink = any(
                    resolve_ref(target.file, root, p_path) == d.rel_file and p_id == d.diagram_id
                    for p_path, p_id in target.parents
                )
                if not has_backlink:
                    errors.append(
                        {
                            "kind": "missing_parent_backlink",
                            "file": target.rel_file,
                            "line": target.line,
                            "diagram_id": target.diagram_id,
                            "message": f"{target.rel_file}#{target.diagram_id} is referenced as @child by {d.rel_file}#{d.diagram_id} but has no matching @parent link",
                        }
                    )

    result = {
        "ok": len(errors) == 0,
        "diagrams_checked": len(diagrams),
        "allowed_types": sorted(allowed_types),
        "plantuml_cli": bool(shutil.which("plantuml")),
        "errors": errors,
        "warnings": warnings,
    }
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
