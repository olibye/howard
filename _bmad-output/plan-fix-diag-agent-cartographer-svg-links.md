---
title: 'Fix PlantUML SVG Hyperlinks and Harden Diagram Validator'
type: bugfix
ticket: ''
created: '2026-11-30'
status: built
baseline_revision: '19915e88df64d7ea326f817266e25a3852cb1387'
route: full
route_source: auto
risk: medium
review: quick
review_source: pinned
lenses_ran:
  - quick
review_loop_iteration: 0
context: []
---

<frozen-after-approval reason="human-owned intent">

## Intent

**Problem:** PlantUML `[[...]]` links compile to XML `<svg><a>` (`tagName === 'a'`, `target="_top"`, `xlink:show="new"`), bypassing Markdown Preview (`node.tagName === 'A'`) and opening Chrome on `*.vscode-cdn.net`; `validate_diagrams.py` misparses inline `@startuml` prose and skips `[[...]]` checks, and `bmod.toml` leaks `file:/Users/...`.

**Approach:** Bundle zero-dependency extension `bmad.diag-plantuml-links@0.1.0` + `install_ide_extension.py`; harden `validate_diagrams.py`; wire relative-link rules, `IDE` menu, and `file:skills` into Howard; verify with `pytest`, headless JS, and BMad scanners.

## Boundaries & Constraints

**Always:** Zero dependencies (`bmad.diag-plantuml-links@0.1.0`, PEP 723 Python `>=3.11`); `querySelectorAll('svg a')` + `removeAttributeNS('http://www.w3.org/1999/xlink', 'show')`; zero host paths (`file://`, `/Users/`, `/home/`, `C:\`, `~/` in `.md`); atomically upsert `bmad.diag-plantuml-links` (`identifier`, `version`, `location`, `relativeLocation`) keeping existing `extensions.json` entries.

**Never:** Intercept external URLs (`http:`, `https:`, `mailto:`, `vscode:`, `vscode-insiders:`) except `*.vscode-cdn.net` / `vscode-resource:` / `vscode-webview-resource:`; use `[*|show]`; risk browser navigation (untrusted `MouseEvent('click')` on hidden `<a data-bmad-svg-proxy="true">` with re-entry guard, removed in `finally`); push commits.

## I/O & Edge-Case Matrix

| Case | Input | Expected | Error |
|---|---|---|---|
| Relative | `<svg><a href="../../../src/foo.dart#L10" target="_top" xlink:show="new">` | Strip attrs; stop event; proxy `<a>` -> `openLink` | Remove proxy in `finally` |
| CDN URL | `https://file+.vscode-resource.vscode-cdn.net/ws/src/foo.dart#L10` (`/ws/docs/sub/arch.md`) | Recover `../../src/foo.dart#L10` via `#vscode-markdown-preview-data` -> `openLink` | `<base href>` fallback |
| Fragment | `#section-slug` or `doc.md#section-slug` on `doc.md` | Stop event; `getElementById` + smooth `scrollIntoView` | Proxy fallback |
| External | `<svg><a href="https://example.com" target="_top">` | Untouched | None |
| Prose | `` (`@startuml ... @enduml`) `` before `@startuml ctx` | Parse only `@startuml ctx` | Read unclosed to EOF |
| Bad link | `file://`, `/Users/`, `/home/`, `C:\`, or `[[missing.md#s{t} L]]` | `host_path_leak` or `broken_hyperlink`; allow relative, `#frag`, `https://` | Exit `1` JSON |
| Install | `--target-dir <dir>` with `-0.0.1` + `extensions.json` | Delete `-*`, copy `-0.1.0`, upsert index | Create dir; skip missing index |

</frozen-after-approval>

## Code Map

In `skills/diag-agent-cartographer/`:
- `resources/ide-extension/` -- `package.json`, `preview-svg-links.js` (`window` capture, `MutationObserver`, `<object>`), `extension.js` (`bmadDiag.openTarget`, `DocumentLinkProvider`).
- `scripts/install_ide_extension.py` -- `--target-dir` + `~/.{vscode,antigravity-ide,antigravity,cursor}/extensions`.
- `scripts/validate_diagrams.py` -- L19-20 fence anchors + `[[...]]` checks.
- `SKILL.md`, `customize.toml`, `bmod.toml`, `help/help.md` -- rules, `IDE` menu, `file:skills`.
- `scripts/tests/` -- `test_validate_diagrams.py`, `test_install_ide_extension.py`.

## Tasks & Acceptance

**Execution (`skills/diag-agent-cartographer/`):**
- [x] `resources/ide-extension/{package.json,preview-svg-links.js}` -- manifest (`onLanguage:{markdown,plantuml}`, `markdown.previewScripts`, `bmadDiag.openTarget`) + preview bridge -- stops Chrome handoff.
- [x] `resources/ide-extension/extension.js` -- `bmadDiag.openTarget` + `DocumentLinkProvider` (`[[target{tooltip} label]]`, `' @parent:`, `' @child:`) -- enables source links.
- [x] `scripts/install_ide_extension.py` -- installer + atomic `extensions.json` upsert -- installs locally.
- [x] `scripts/validate_diagrams.py` -- line-anchor fences + `host_path_leak` / `broken_hyperlink` checks -- hardens validator.
- [x] `SKILL.md`, `customize.toml`, `bmod.toml`, `help/help.md` -- `[[path#anchor]]` rules, `IDE` menu, `update_source = "file:skills"`, guidance -- updates Howard.
- [x] `scripts/tests/{test_validate_diagrams.py,test_install_ide_extension.py}` -- unit + `node`/`jsc` tests for all matrix rows -- proves behavior.

**Acceptance Criteria:**
- Given `markdown`/`plantuml` buffers with `[[...]]`, `' @parent:`, or `' @child:`, when `extension.js` resolves links or runs `bmadDiag.openTarget`, each resolves to the target file and 1-based line (`#L<line>`, `@startuml`/`@id:`, or heading slug).
- Given updated manifests, when `resolve_customization.py` and Verification scanners run, `IDE` resolves in Howard's menu with zero findings.

## Implementation Notes

- Bundled zero-dependency VS Code/Antigravity/Cursor extension `bmad.diag-plantuml-links@0.1.0` under `skills/diag-agent-cartographer/resources/ide-extension/`:
  - `preview-svg-links.js` sanitizes `querySelectorAll('svg a')` via `removeAttribute('target')` and `removeAttributeNS('http://www.w3.org/1999/xlink', 'show')`, observes dynamic DOM mutations and embedded `<object>` SVGs, recovers relative paths from `*.vscode-cdn.net` / `vscode-resource:` / `vscode-webview-resource:` via `#vscode-markdown-preview-data` (with `<base href>` fallback), scrolls same-document `#fragment` and `doc.md#fragment` links smoothly, leaves external URLs untouched, and dispatches untrusted `MouseEvent('click')` events on a hidden `<a data-bmad-svg-proxy="true">` cleaned up in `finally`.
  - `extension.js` registers `bmadDiag.openTarget` and a `DocumentLinkProvider` for `markdown` and `plantuml` buffers resolving `[[target{tooltip} label]]`, `' @parent:`, and `' @child:` targets to 1-based lines (`#L<line>`, `@startuml`/`@id:`, or Markdown heading slug).
- Added `scripts/install_ide_extension.py` with `--target-dir` and local IDE auto-discovery (`~/.{vscode,antigravity-ide,antigravity,cursor}/extensions`), removing prior `bmad.diag-plantuml-links-*` directories and atomically upserting `extensions.json` when present.
- Hardened `scripts/validate_diagrams.py` with line-anchored `@startuml`/`@enduml` regexes (reading unclosed blocks to EOF without dropping the final line) and `host_path_leak` / `broken_hyperlink` validation across `[[...]]` hyperlinks and diagram directives.
- Updated `bmod.toml` (`update_source = "file:skills"`), `customize.toml` (`IDE` menu item and portable hyperlink rules), `SKILL.md`, and `help/help.md` with zero host-path leaks.
- Added comprehensive unit and headless JS (`jsc`/`node` auto-probing; note local `/usr/local/bin/node` has a broken Homebrew `libllhttp.9.3.dylib` linkage on this host so tests probe engine health and execute headless JS suites cleanly via macOS `jsc`) tests covering every matrix row.

## Plan Change Log

## Review Triage Log

### Pass 1 (`quick`)
Verdict counts: `high: 2`, `medium: 7`, `low: 1`, `false: 0`, `maybe-false: 0`

- `skills/diag-agent-cartographer/scripts/validate_diagrams.py:45-49,283-307,485-500` — `high` — `patch` — Verified: `is_host_path_leak` substring checks (`"/users/"`, `"/home/"`) reject valid relative paths like `../src/users/service.py`, and `RAW_HOST_LEAK_RE` (`re.I`, unanchored `file:` and `/Users/`) falsely flags UML field types like `profile:String` and REST labels like `GET /users/me`.
- `skills/diag-agent-cartographer/scripts/validate_diagrams.py:37,435-468` & `resources/ide-extension/extension.js:16,150-165` — `medium` — `patch` — Verified: `HYPERLINK_INNER_RE` and `BRACKET_INNER_RE` require `\s+` after `{tooltip}`, rejecting valid PlantUML `[[target{tip}Label]]` links and skipping leak checks on `{tooltip}`/`label`.
- `skills/diag-agent-cartographer/scripts/validate_diagrams.py:316-361` — `medium` — `patch` — Verified: percent-encoded targets like `[[%2FUsers%2Fdev%2Farch.md]]` bypass `is_host_path_leak(raw_target)` before `unquote(raw_path)` resolves against host `/`.
- `skills/diag-agent-cartographer/resources/ide-extension/extension.js:14,203-206,424-438` & `scripts/validate_diagrams.py:40,395-416` — `high` — `patch` — Verified: case-insensitive `LINE_ANCHOR_RE` runs before `@startuml`/`@id:`, heading-slug, and HTML-id lookup (and allows `#L0` in `extension.js`), breaking C4/level anchors like `#l1`, `#l2`, or `## L1`.
- `skills/diag-agent-cartographer/resources/ide-extension/extension.js:343-369,408-420,453-462,507-511` — `medium` — `patch` — Verified: untitled buffers lack a `scheme === 'file'` guard, workspace-folder fallbacks lose their leaf folder under `path.dirname`, `openTarget` lacks `workspaceFolders[0]` fallback, and `extractSourceFsPath` passes non-`file:` URIs to `path.resolve`.
- `skills/diag-agent-cartographer/scripts/validate_diagrams.py:41,245-258` & `resources/ide-extension/extension.js:12,95-107,290-306` — `medium` — `patch` — Verified: `FENCE_RE` toggles fence state on inline leading triple-backtick code spans and closes 4+-backtick fences prematurely on 3-backtick lines.
- `skills/diag-agent-cartographer/scripts/validate_diagrams.py:201-213` & `resources/ide-extension/extension.js:184-197` — `medium` — `patch` — Verified: `slugify_heading` / `slugifyHeading` strips `<...>` inside backtick code spans (turning ``## The `<svg><a>` Bridge`` into `the-bridge` instead of `the-svga-bridge`).
- `skills/diag-agent-cartographer/resources/ide-extension/preview-svg-links.js:82-96` & `extension.js:371-382` — `medium` — `patch` — Verified: `/^\/file\/\/+/i` misses single-slash Windows webview paths (`/file/c:/...`), leaving a bogus `/file` prefix.
- `skills/diag-agent-cartographer/resources/ide-extension/preview-svg-links.js:359-365,497-517` — `medium` — `patch` — Verified: `MutationObserver` omits `attributes: true` for in-place DOM updates (`morphdom`), and `disconnect()` leaves `win` in `initializedContexts` and sub-document listeners attached.
- `skills/diag-agent-cartographer/scripts/install_ide_extension.py:124-159` — `low` — `patch` — Verified: `install_into_dir` deletes existing `bmad.diag-plantuml-links*` folders before staging `copytree` or guarding overlapping `source_dir`.

## Verification

**Commands:**
- `uv run pytest` -- exit 0.
- `uv run skills/diag-agent-cartographer/scripts/validate_diagrams.py --root _bmad-output --skill skills/diag-agent-cartographer --project-root .` -- exit 0.
- `uv run _bmad/scripts/validate_manifests.py --project-root .` -- exit 0.
- `uv run .agents/skills/bmad-toolsmith/scripts/scan_paths.py skills/diag-agent-cartographer` -- exit 0.
- `uv run .agents/skills/bmad-toolsmith/scripts/scan_scripts.py skills/diag-agent-cartographer` -- exit 0.
