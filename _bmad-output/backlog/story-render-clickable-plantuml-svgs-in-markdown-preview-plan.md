---
title: 'Render clickable PlantUML SVGs in built-in Markdown Preview'
type: feature
ticket: '1'
created: '2026-12-14'
status: built
baseline_revision: '720ea438902820487122e6c137869ed8f09c5bcf'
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

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** Built-in VS Code Markdown Preview does not render fenced PlantUML blocks as clickable SVGs (`jebbs.plantuml` requires a remote `plantuml.server` and only outputs non-clickable `<img>` tags), and `bmad.diag-plantuml-links` is not installed locally — leaving users either without rendered diagrams or clicking links in third-party webviews that launch Chrome on `*.vscode-cdn.net`.

**Approach:** Extend `bmad.diag-plantuml-links@0.2.0` with a zero-dependency `markdown.markdownItPlugins` renderer that compiles `plantuml`/`puml`/`uml` fences asynchronously via the local `plantuml` CLI with content-hash caching, strips external-target attributes from workspace links, overrides third-party `plantuml` markdown-it rules regardless of load order, sets `data-href` on the preview proxy `<a>`, and installs the updated extension into detected local IDEs.

## Boundaries & Constraints

**Always:** Zero runtime dependencies in `bmad.diag-plantuml-links@0.2.0` (Node built-ins only) and stdlib-only Python installer; zero host-specific paths in committed files; configurable `bmadDiag.plantumlCommand` setting defaulting to `plantuml`; non-blocking async rendering with content-hash cache + `markdown.preview.refresh`; strip `target` and `xlink:show` on workspace SVG links; set both `href` and `data-href` on the proxy `<a>`; keep `extension.js` compatible with both `node` and `jsc` test harnesses.

**Never:** Require a remote `plantuml.server`; block the extension host synchronously while running `plantuml`; intercept external URLs (`http:`, `https:`, `mailto:`, `vscode:`, `vscode-insiders:` outside webview CDN hosts); break `bmadDiag.openTarget`, `DocumentLinkProvider`, or third-party `.puml` syntax highlighting / `Alt+D` preview; touch Markdown Preview Enhanced (MPE) webviews; push commits.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|---|---|---|---|
| Cold render | ```` ```plantuml ```` (or `puml`/`uml`) fence, cache miss | Return lightweight loading placeholder; spawn `plantuml -tsvg -pipe -charset UTF-8` async (deduped per hash); cache sanitized SVG; trigger `markdown.preview.refresh` | On non-zero exit, missing binary, or timeout, cache/render readable inline error `<pre>` |
| Warm render | Same unchanged diagram source | Return cached inline `<svg>` synchronously without spawning CLI | None |
| Custom CLI | `bmadDiag.plantumlCommand` set to custom command | Invoke configured command instead of `plantuml` | Empty/whitespace falls back to `plantuml` |
| SVG links | `<svg><a href="../../../foo.yaml" target="_top" xlink:show="new">` | Strip `target` and `xlink:show` on workspace links; proxy `<a>` sets both `href` and `data-href` -> VS Code `openLink` | External `https://` links untouched |
| Coexistence | `jebbs.plantuml` already rewrote fence to `token.type = 'plantuml'` OR loads after us | Override `md.renderer.rules.plantuml` AND intercept `plantuml`/`puml`/`uml` fences so inline SVG wins regardless of load order | Non-PlantUML fences delegate to prior `fence` rule |
| Local install | `install_ide_extension.py` against local IDE dirs | Replace any `bmad.diag-plantuml-links-*` with `bmad.diag-plantuml-links-0.2.0` and atomically upsert `extensions.json` | Preserve all other installed extensions |

</frozen-after-approval>

## Code Map

In `skills/diag-agent-cartographer/`:
- `resources/ide-extension/package.json` (L1–26) -- bump `version` `0.1.0` → `0.2.0`; add `contributes["markdown.markdownItPlugins"] = true` and `contributes.configuration` with `bmadDiag.plantumlCommand` (default `"plantuml"`). Keep zero `dependencies`/`devDependencies` and existing `commands`, `markdown.previewScripts`, `activationEvents`.
- `resources/ide-extension/extension.js` (L1–682) -- keep all existing link-parsing/opening exports untouched; add PlantUML inline SVG renderer + LRU/Map content-hash cache + deduplicated in-flight async runner (`spawn` with timeout, lazy-requiring `child_process`/`crypto` or injectable runner so `jsc` harness still works without `Buffer`); return `{ provider, openTarget: openTargetHandler, extendMarkdownIt }` from `activate(context, injectedVscode)` (L646–665) with safe `vscode.workspace?.getConfiguration` guard.
- `resources/ide-extension/preview-svg-links.js` (L367–389) -- in `dispatchProxyLink(targetHref)`, add `proxy.setAttribute('data-href', targetHref)` alongside `href`. Keep ES5/IIFE style intact.
- `scripts/install_ide_extension.py` (L1–269) -- already reads `version` dynamically from `package.json`; no code changes needed, run against local IDEs during verification.
- `scripts/tests/test_install_ide_extension.py` (L1–1324) -- update hardcoded `0.1.0` assertions (L1094, L1097, L1111–1112, L1131, L1136, L1167, L1169, L1181) to `0.2.0`; assert `markdown.markdownItPlugins` and `bmadDiag.plantumlCommand` in `test_manifest_and_customization_expose_ide_menu`; assert `data-href` in `PREVIEW_HARNESS_JS` (L379–383, L474–476); update `EXTENSION_PORTABLE_HARNESS_TEMPLATE` (`localRequire` + `createMockVscode().workspace.getConfiguration`) and add tests for all matrix rows.

## Tasks & Acceptance

**Execution:**
- [x] `skills/diag-agent-cartographer/resources/ide-extension/package.json` -- bump version to `0.2.0`, enable `markdown.markdownItPlugins`, and declare `bmadDiag.plantumlCommand` setting -- exposes inline renderer and CLI configuration to VS Code.
- [x] `skills/diag-agent-cartographer/resources/ide-extension/extension.js` -- implement non-blocking PlantUML CLI SVG renderer, content-hash cache, SVG workspace-link attribute sanitizer, and `extendMarkdownIt(md)` overriding both `fence` and `plantuml` rules regardless of load order -- renders clickable inline SVGs in built-in Markdown Preview without freezing or requiring a server.
- [x] `skills/diag-agent-cartographer/resources/ide-extension/preview-svg-links.js` -- set `data-href` alongside `href` on the hidden proxy `<a>` in `dispatchProxyLink` -- guarantees VS Code's native `openLink` click handler picks up forwarded workspace paths.
- [x] `skills/diag-agent-cartographer/scripts/tests/test_install_ide_extension.py` -- update `0.1.0` → `0.2.0` expectations, assert `data-href` on proxy clicks, and add unit/headless JS tests covering cold/warm cache, deduplication, error/missing-CLI/timeout handling, custom `bmadDiag.plantumlCommand`, `jebbs.plantuml` coexistence (both load orders), and SVG link sanitization -- proves all I/O matrix cases under `jsc`/`node`.
- [x] Local IDE install -- run `uv run skills/diag-agent-cartographer/scripts/install_ide_extension.py` to install `bmad.diag-plantuml-links-0.2.0` into detected local IDE extension directories -- delivers the fix to the user's IDEs.

**Acceptance Criteria:**
- Given `bmad.diag-plantuml-links-0.2.0` installed in local IDEs alongside `jebbs.plantuml`, when a Markdown file with a `plantuml` block is opened in built-in Markdown Preview, then it renders inline `<svg>` without requiring `plantuml.server` and clicking a workspace link opens the target file in the IDE editor.
- Given all automated test suites and BMad scanners, when run after edits, then every check exits `0` with zero findings.

## Implementation Notes

- Upgraded `bmad.diag-plantuml-links` to `0.2.0` with `markdown.markdownItPlugins: true` and `bmadDiag.plantumlCommand` (default `"plantuml"`).
- Added non-blocking local `plantuml -tsvg -pipe -charset UTF-8` rendering with 128-entry LRU content-hash cache, in-flight deduplication, 15s timeout, nested-`<svg>`-safe workspace-link sanitization, and load-order-independent coexistence with `jebbs.plantuml`.
- Added `data-href` alongside `href` on the hidden proxy `<a>` in `preview-svg-links.js`, extended `node`/`jsc` headless tests (18/18 passing), and installed `0.2.0` across `~/.vscode`, `~/.antigravity-ide`, `~/.antigravity`, and `~/.cursor`.

## Plan Change Log

## Review Triage Log

### Pass 1 (`quick`)
Verdict counts: `high: 0`, `medium: 2`, `low: 0`, `false: 0`, `maybe-false: 0`

- `skills/diag-agent-cartographer/resources/ide-extension/extension.js:725-728` — `medium` — `patch` — Verified: `/<\/svg\s*>/i.exec(svg)` matches the first `</svg>` rather than the last, truncating diagrams containing nested `<svg>` icons/sprites (e.g., C4-PlantUML).
- `skills/diag-agent-cartographer/scripts/tests/test_install_ide_extension.py:1232-1254` — `medium` — `patch` — Verified: Block 7 tests missing binary and non-zero exit under Node, but does not exercise `defaultRenderPlantUml`'s timeout kill/error path required by the I/O matrix.

## Design Notes

- **Load-order-independent `jebbs.plantuml` override:** `jebbs.plantuml` pushes a core rule (`plantumlWorker`) that rewrites `fence` tokens (`plantuml`/`puml`/`uml`) to `token.type = 'plantuml'` and assigns `md.renderer.rules.plantuml`. If we run *after* `jebbs`, replacing `md.renderer.rules.plantuml` catches its tokens. If we run *before* `jebbs`, pushing our own core rule that rewrites PlantUML fences to a distinct `token.type = 'bmad_plantuml'` prevents `jebbs`'s `isPlanUMLImage` (`token.type !== 'fence'`) from touching them, while still replacing `md.renderer.rules.plantuml` as a belt-and-suspenders fallback.
- **Non-blocking cache + `jsc` portability:** Use a pure-JS deterministic hash fallback (or lazy `require('crypto')` when available) and injectable `renderPlantUml(source, command, cb)` default backed by lazy `require('child_process').spawn` (UTF-8 strings, no top-level `Buffer`) so unit tests run cleanly under both `node` and macOS `jsc`. Cap cache size (e.g. 128 entries) and enforce a render timeout (e.g. 15s) to avoid runaway JVM processes.

## Verification

**Commands:**
- `uv run pytest` -- expected: exit `0`, all Python and headless JS tests pass.
- `uv run skills/diag-agent-cartographer/scripts/install_ide_extension.py` -- expected: exit `0`, installs `bmad.diag-plantuml-links-0.2.0` into detected `~/.{vscode,antigravity-ide,antigravity,cursor}/extensions`.
- `uv run _bmad/scripts/validate_manifests.py --project-root .` -- expected: exit `0`.
- `uv run .agents/skills/bmad-toolsmith/scripts/scan_paths.py skills/diag-agent-cartographer` -- expected: exit `0`.
- `uv run .agents/skills/bmad-toolsmith/scripts/scan_scripts.py skills/diag-agent-cartographer` -- expected: exit `0`.

**Manual checks (HITL):**
- Reload the IDE window (`Developer: Reload Window`), open a Markdown file with a ```` ```plantuml ```` block containing a relative workspace link (e.g. `visual-architecture.md`) in built-in Markdown Preview (`Cmd+K V`), and click the link to verify it opens the target file in the IDE editor instead of Chrome.
