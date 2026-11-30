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
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote, urlsplit

STARTUML_RE = re.compile(r"^\s*@startuml(?:\s+([A-Za-z0-9_.-]+))?\s*$")
ENDUML_RE = re.compile(r"^\s*@enduml\s*$")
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
HYPERLINK_RE = re.compile(r"\[\[([^\[\]\r\n]*)\]\]")
HYPERLINK_INNER_RE = re.compile(r"^([^\s{}\[\]]+)(?:\s*\{([^}]*)\}\s*(.*)|\s+(.*))?$")
WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")
SCHEME_RE = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]*):")
LINE_ANCHOR_RE = re.compile(r"^L([1-9]\d*)(?:[-–]L?([1-9]\d*))?(?:C[1-9]\d*)?$")
FENCE_OPEN_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})(.*)$")
FENCE_CLOSE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})\s*$")
INLINE_CODE_RE = re.compile(r"(`+)(.+?)\1")
HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)(?:\s+#+\s*)?$")
HTML_ID_RE = re.compile(r"""\b(?:id|name)\s*=\s*["']([^"']+)["']""", re.I)
EXTERNAL_HTTP_RE = re.compile(r"(?i:https?://(?![A-Za-z0-9+.-]*\.vscode-cdn\.net\b)\S+)")
RAW_HOST_LEAK_RE = re.compile(
    r"(?:"
    r"(?<![\w.-])(?i:file://)\S*"
    r"|(?<![\w.-])(?i:file:)/(?:Users|home)/\S*"
    r"|(?<![\w/.-])/(?:Users|home)/\S+"
    r"|(?<![\w/.-:])[A-Za-z]:[\\/]\S*"
    r"|(?<![\w/.-])~[\\/]\S+"
    r"|(?<![\w.-])(?i:[A-Za-z0-9+.-]*\.vscode-cdn\.net\S*|vscode-(?:webview-)?resource:\S+)"
    r")"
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


def extract_diagrams_from_file(md_file: Path, rel_file: str) -> list[Diagram]:
    """Extract all line-anchored @startuml...@enduml blocks from one file."""
    diagrams: list[Diagram] = []
    lines = md_file.read_text(encoding="utf-8", errors="replace").splitlines()
    i = 0
    while i < len(lines):
        start_m = STARTUML_RE.match(lines[i])
        if not start_m:
            i += 1
            continue

        start_line = i + 1
        header_id = start_m.group(1)
        block_lines = [lines[i]]
        closed = False
        i += 1
        while i < len(lines):
            block_lines.append(lines[i])
            if ENDUML_RE.match(lines[i]):
                closed = True
                break
            i += 1

        source = "\n".join(block_lines)
        meta_id = None
        parents: list[tuple[str, str]] = []
        children: list[tuple[str, str, str]] = []
        body_lines = block_lines[1:-1] if closed else block_lines[1:]
        for bl in body_lines:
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


def extract_diagrams(root: Path) -> list[Diagram]:
    """Extract all @startuml...@enduml blocks from markdown files under root."""
    diagrams: list[Diagram] = []
    if not root.exists():
        return diagrams

    for md_file in sorted(root.rglob("*.md")):
        rel_file = md_file.relative_to(root).as_posix()
        diagrams.extend(extract_diagrams_from_file(md_file, rel_file))
    return diagrams


def _strip_markdown_outside_code(text: str) -> str:
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    return re.sub(r"<[^>]+>", "", text)


def slugify_heading(raw_heading: str) -> tuple[str, str]:
    """Return (exact_vscode_slug, collapsed_hyphen_slug) for a Markdown heading."""
    parts: list[str] = []
    last = 0
    for m in INLINE_CODE_RE.finditer(raw_heading):
        parts.append(_strip_markdown_outside_code(raw_heading[last : m.start()]))
        parts.append(m.group(2))
        last = m.end()
    parts.append(_strip_markdown_outside_code(raw_heading[last:]))
    cleaned = "".join(parts).strip().lower()
    hyphenated = re.sub(r"\s+", "-", cleaned)
    exact = "".join(
        ch
        for ch in hyphenated
        if ch in ("-", "_") or ch.isalnum() or unicodedata.category(ch).startswith("M")
    ).strip("-")
    collapsed = re.sub(r"-+", "-", exact)
    return exact, collapsed


@dataclass
class TargetFileInfo:
    line_count: int
    diagram_ids: set[str]
    heading_slugs: set[str]
    html_ids: set[str]


def inspect_target_file(path: Path, cache: dict[Path, TargetFileInfo]) -> TargetFileInfo:
    resolved = path.resolve()
    if resolved in cache:
        return cache[resolved]

    text = resolved.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    diagram_ids: set[str] = set()
    for diag in extract_diagrams_from_file(resolved, resolved.name):
        diagram_ids.add(diag.diagram_id)
        first_line_m = STARTUML_RE.match(diag.source.splitlines()[0]) if diag.source else None
        if first_line_m and first_line_m.group(1):
            diagram_ids.add(first_line_m.group(1))

    heading_slugs: set[str] = set()
    html_ids: set[str] = set()
    exact_counts: dict[str, int] = {}
    collapsed_counts: dict[str, int] = {}
    in_fence = False
    fence_char = ""
    fence_len = 0

    for line in lines:
        if in_fence:
            close_m = FENCE_CLOSE_RE.match(line)
            if close_m and close_m.group(1)[0] == fence_char and len(close_m.group(1)) >= fence_len:
                in_fence = False
                fence_char = ""
                fence_len = 0
            continue

        open_m = FENCE_OPEN_RE.match(line)
        if open_m:
            marker, info_rest = open_m.group(1), open_m.group(2)
            if not (marker[0] == "`" and "`" in info_rest):
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
                continue

        if hm := HEADING_RE.match(line):
            exact, collapsed = slugify_heading(hm.group(2))
            if exact:
                cnt = exact_counts.get(exact, 0)
                exact_counts[exact] = cnt + 1
                heading_slugs.add(exact if cnt == 0 else f"{exact}-{cnt}")
            if collapsed:
                ccnt = collapsed_counts.get(collapsed, 0)
                collapsed_counts[collapsed] = ccnt + 1
                heading_slugs.add(collapsed if ccnt == 0 else f"{collapsed}-{ccnt}")

        for id_m in HTML_ID_RE.finditer(line):
            html_ids.add(id_m.group(1))

    info = TargetFileInfo(
        line_count=len(lines),
        diagram_ids=diagram_ids,
        heading_slugs=heading_slugs,
        html_ids=html_ids,
    )
    cache[resolved] = info
    return info


def is_host_path_leak(target: str) -> bool:
    """Return True if target leaks a host filesystem path, file URI, or webview CDN URL."""
    trimmed = target.strip()
    if not trimmed:
        return False
    if WIN_DRIVE_RE.match(trimmed):
        return True

    scheme_m = SCHEME_RE.match(trimmed)
    if scheme_m:
        scheme = scheme_m.group(1).lower()
        if scheme in ("file", "vscode-resource", "vscode-webview-resource"):
            return True
        if scheme in ("http", "https"):
            host = (urlsplit(trimmed).hostname or "").lower()
            return host == "vscode-cdn.net" or host.endswith(".vscode-cdn.net")
        return False

    return trimmed.startswith(("~/", "~\\", "/", "\\\\"))


def _scan_text_for_host_leaks(diagram: Diagram, text: str, line_no: int) -> list[dict]:
    cleaned = EXTERNAL_HTTP_RE.sub(" ", text)
    found: list[dict] = []
    for leak_m in RAW_HOST_LEAK_RE.finditer(cleaned):
        leaked = leak_m.group(0).rstrip("\"',;)}]")
        found.append(
            {
                "kind": "host_path_leak",
                "file": diagram.rel_file,
                "line": line_no,
                "diagram_id": diagram.diagram_id,
                "target": leaked,
                "message": f"Non-portable host path '{leaked}' found in diagram",
            }
        )
    return found


def validate_hyperlink_target(
    diagram: Diagram,
    raw_target: str,
    line_no: int,
    cache: dict[Path, TargetFileInfo],
) -> dict | None:
    """Validate one [[...]] target, returning an error dict or None."""
    if is_host_path_leak(raw_target) or is_host_path_leak(unquote(raw_target)):
        return {
            "kind": "host_path_leak",
            "file": diagram.rel_file,
            "line": line_no,
            "diagram_id": diagram.diagram_id,
            "target": raw_target,
            "message": f"Hyperlink '{raw_target}' leaks a non-portable host or webview path",
        }

    scheme_m = SCHEME_RE.match(raw_target)
    if scheme_m:
        scheme = scheme_m.group(1).lower()
        if scheme in ("http", "https"):
            host = urlsplit(raw_target).hostname
            if host:
                return None
        elif scheme == "mailto" and len(raw_target) > 7:
            return None
        return {
            "kind": "broken_hyperlink",
            "file": diagram.rel_file,
            "line": line_no,
            "diagram_id": diagram.diagram_id,
            "target": raw_target,
            "message": f"Unsupported or malformed hyperlink URI '{raw_target}'",
        }

    raw_path, sep, raw_frag = raw_target.partition("#")
    decoded_path = unquote(raw_path)
    decoded_frag = unquote(raw_frag)

    if decoded_path and is_host_path_leak(decoded_path):
        return {
            "kind": "host_path_leak",
            "file": diagram.rel_file,
            "line": line_no,
            "diagram_id": diagram.diagram_id,
            "target": raw_target,
            "message": f"Hyperlink '{raw_target}' leaks a non-portable host or webview path",
        }

    if not decoded_path:
        if not sep or not raw_frag:
            return {
                "kind": "broken_hyperlink",
                "file": diagram.rel_file,
                "line": line_no,
                "diagram_id": diagram.diagram_id,
                "target": raw_target,
                "message": f"Empty fragment hyperlink '{raw_target}'",
            }
        target_file = diagram.file.resolve()
    else:
        target_file = (diagram.file.parent / decoded_path).resolve()
        if not target_file.exists():
            return {
                "kind": "broken_hyperlink",
                "file": diagram.rel_file,
                "line": line_no,
                "diagram_id": diagram.diagram_id,
                "target": raw_target,
                "message": f"Hyperlink target file '{decoded_path}' not found",
            }
        if not raw_frag and target_file.is_dir():
            return None
        if not target_file.is_file():
            return {
                "kind": "broken_hyperlink",
                "file": diagram.rel_file,
                "line": line_no,
                "diagram_id": diagram.diagram_id,
                "target": raw_target,
                "message": f"Hyperlink target '{decoded_path}' is not a regular file",
            }

    if not raw_frag:
        if sep:
            return {
                "kind": "broken_hyperlink",
                "file": diagram.rel_file,
                "line": line_no,
                "diagram_id": diagram.diagram_id,
                "target": raw_target,
                "message": f"Empty fragment hyperlink '{raw_target}'",
            }
        return None

    info = inspect_target_file(target_file, cache)
    if (
        decoded_frag in info.diagram_ids
        or raw_frag in info.diagram_ids
        or decoded_frag.lower() in info.heading_slugs
        or decoded_frag in info.html_ids
        or raw_frag in info.html_ids
    ):
        return None

    if line_m := LINE_ANCHOR_RE.match(raw_frag):
        start_ln = int(line_m.group(1))
        end_ln = int(line_m.group(2)) if line_m.group(2) else start_ln
        if start_ln < 1 or end_ln < start_ln or end_ln > info.line_count:
            return {
                "kind": "broken_hyperlink",
                "file": diagram.rel_file,
                "line": line_no,
                "diagram_id": diagram.diagram_id,
                "target": raw_target,
                "message": f"Hyperlink line anchor '#{raw_frag}' out of range (1..{info.line_count})",
            }
        return None

    return {
        "kind": "broken_hyperlink",
        "file": diagram.rel_file,
        "line": line_no,
        "diagram_id": diagram.diagram_id,
        "target": raw_target,
        "message": f"Hyperlink anchor '#{raw_frag}' not found in '{decoded_path or diagram.file.name}'",
    }


def check_diagram_links_and_paths(diagram: Diagram, cache: dict[Path, TargetFileInfo]) -> list[dict]:
    """Check [[...]] hyperlinks and any raw host-path leaks inside a diagram block."""
    errors: list[dict] = []
    for offset, raw_line in enumerate(diagram.source.splitlines()):
        line_no = diagram.line + offset
        spans_to_blank: list[tuple[int, int]] = []

        for m in HYPERLINK_RE.finditer(raw_line):
            spans_to_blank.append(m.span())
            inner = m.group(1).strip()
            if not inner:
                errors.append(
                    {
                        "kind": "broken_hyperlink",
                        "file": diagram.rel_file,
                        "line": line_no,
                        "diagram_id": diagram.diagram_id,
                        "target": "",
                        "message": "Empty [[]] hyperlink in diagram",
                    }
                )
                continue

            parsed = HYPERLINK_INNER_RE.match(inner)
            if not parsed:
                errors.append(
                    {
                        "kind": "broken_hyperlink",
                        "file": diagram.rel_file,
                        "line": line_no,
                        "diagram_id": diagram.diagram_id,
                        "target": inner,
                        "message": f"Malformed [[{inner}]] hyperlink in diagram",
                    }
                )
                continue

            target = parsed.group(1)
            tooltip = parsed.group(2)
            label = parsed.group(3) if parsed.group(3) is not None else parsed.group(4)
            if err := validate_hyperlink_target(diagram, target, line_no, cache):
                errors.append(err)
            for extra in (tooltip, label):
                if extra:
                    errors.extend(_scan_text_for_host_leaks(diagram, extra, line_no))

        parent_m = META_PARENT_RE.match(raw_line)
        child_m = META_CHILD_RE.match(raw_line) if not parent_m else None
        directive_path = parent_m.group(1) if parent_m else (child_m.group(2) if child_m else None)
        if directive_path and (is_host_path_leak(directive_path) or is_host_path_leak(unquote(directive_path))):
            errors.append(
                {
                    "kind": "host_path_leak",
                    "file": diagram.rel_file,
                    "line": line_no,
                    "diagram_id": diagram.diagram_id,
                    "target": directive_path,
                    "message": f"Non-portable host path '{directive_path}' in diagram directive",
                }
            )
            continue

        remainder = raw_line
        for start, end in reversed(spans_to_blank):
            remainder = remainder[:start] + (" " * (end - start)) + remainder[end:]
        errors.extend(_scan_text_for_host_leaks(diagram, remainder, line_no))

    return errors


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
    target_cache: dict[Path, TargetFileInfo] = {}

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

        errors.extend(check_diagram_links_and_paths(d, target_cache))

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
            if is_host_path_leak(raw_path) or is_host_path_leak(unquote(raw_path)):
                continue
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
            if is_host_path_leak(raw_path) or is_host_path_leak(unquote(raw_path)):
                continue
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
