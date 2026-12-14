# Walkthrough: PlantUML SVG Hyperlinks & Diagram Validator Hardening

- **Target:** Commit `c331c8f09e851f301b3d5176909d28d2e317f46f` (`fix: plantuml svg hyperlinks and harden diagram validator`)
- **Status:** Wrapped up by reviewer after Block 1 (no code changes requested)

---

## - [x] Block 1: Intent *(accepted; unchanged during review)*

**Problem:** PlantUML `[[...]]` links compile to XML `<svg><a>` (`tagName === 'a'`, `target="_top"`, `xlink:show="new"`), bypassing Markdown Preview (`node.tagName === 'A'`) and opening Chrome on `*.vscode-cdn.net`; `validate_diagrams.py` misparses inline `@startuml` prose and skips `[[...]]` checks, and `bmod.toml` leaks `file:/Users/...`.

**Approach:** Bundle zero-dependency extension `bmad.diag-plantuml-links@0.1.0` + `install_ide_extension.py`; harden `validate_diagrams.py`; wire relative-link rules, `IDE` menu, and `file:skills` into Howard; verify with `pytest`, headless JS, and BMad scanners.

*Source: Verbatim `## Intent` from [plan-fix-diag-agent-cartographer-svg-links.md](../plan-fix-diag-agent-cartographer-svg-links.md#L20-L25).*

---

## - [ ] Block 2: Broad strokes *(wrapped up; unchanged during review)*

The change ships a bundled zero-dependency IDE extension that bridges SVG diagram clicks back into the editor's native link opener, pairs it with a local multi-IDE installer, and tightens Howard's Python validator to enforce line-anchored fences and portable relative hyperlinks:

1. [preview-svg-links.js:353](../../skills/diag-agent-cartographer/resources/ide-extension/preview-svg-links.js#L353) (`initPreviewSvgLinks`) — Markdown Preview webview script that strips `<svg><a>` external-target attributes and forwards workspace links through a hidden HTML `<a>` proxy.
2. [extension.js:646](../../skills/diag-agent-cartographer/resources/ide-extension/extension.js#L646) (`activate`) — extension host entrypoint registering `bmadDiag.openTarget` and the `DocumentLinkProvider` for `markdown` and `plantuml` buffers.
3. [install_ide_extension.py:137](../../skills/diag-agent-cartographer/scripts/install_ide_extension.py#L137) (`install_into_dir`) — stdlib installer that stages `bmad.diag-plantuml-links@0.1.0` into IDE extension directories and atomically upserts `extensions.json`.
4. [validate_diagrams.py:474](../../skills/diag-agent-cartographer/scripts/validate_diagrams.py#L474) (`check_diagram_links_and_paths`) — validator pass verifying `[[...]]` target files/anchors and rejecting leaked host or webview paths.

---

## - [ ] Block 3: Markdown Preview SVG Click Bridge *(unvisited; unchanged during review)*

Because PlantUML emits lowercase XML `<svg><a>` elements (`target="_top"`, `xlink:show="new"`) that VS Code's `node.tagName === 'A'` listener ignores, `preview-svg-links.js` intercepts clicks in `window` capture phase before browser navigation can hand off to Chrome. External links (`https:`, `mailto:`, `vscode:`) pass straight through, same-document `#fragment` links smooth-scroll in place, rewritten `*.vscode-cdn.net` / `vscode-webview-resource:` URLs are converted back to POSIX paths relative to the active Markdown file, and workspace links dispatch an untrusted `MouseEvent('click')` on a temporary hidden HTML `<a data-bmad-svg-proxy="true">` cleaned up in `finally`.

- [preview-svg-links.js:39-66](../../skills/diag-agent-cartographer/resources/ide-extension/preview-svg-links.js#L39-L66) — `classifyHref` / `isInterceptableHref` separate relative and `*.vscode-cdn.net` / `vscode-resource:` webview URLs from external links.
- [preview-svg-links.js:149-227](../../skills/diag-agent-cartographer/resources/ide-extension/preview-svg-links.js#L149-L227) — `getPreviewSourceInfo` (`#vscode-markdown-preview-data` with `<base href>` fallback) and `normalizeTargetHref` recover relative POSIX paths (including Windows `/file/c:/...`).
- [preview-svg-links.js:255-290](../../skills/diag-agent-cartographer/resources/ide-extension/preview-svg-links.js#L255-L290) — `stripNavigationAttributes` and `sanitizeSvgLinks` strip `target` and `xlink:show` via `querySelectorAll('svg a')` and `removeAttributeNS`.
- [preview-svg-links.js:367-426](../../skills/diag-agent-cartographer/resources/ide-extension/preview-svg-links.js#L367-L426) — `dispatchProxyLink` (re-entry guard + `finally` removal) and `handleClickCapture` (smooth `scrollIntoView` for same-doc fragments, proxy fallback otherwise).
- [preview-svg-links.js:428-563](../../skills/diag-agent-cartographer/resources/ide-extension/preview-svg-links.js#L428-L563) — same-origin `<object>` sub-document binding, `MutationObserver` (`childList`, `subtree`, `attributes`), and `disconnect()` cleanup.

---

## - [ ] Block 4: Source Buffer Links & Target Line Resolution *(unvisited; unchanged during review)*

In raw `markdown` and `plantuml` editor buffers, `extension.js` scans CommonMark code fences and `@startuml` blocks for `[[target{tooltip} label]]`, `' @parent: path#id`, and `' @child: elem -> path#id` references so Cmd/Ctrl-click opens the exact destination line. Anchor lookup prioritizes `@startuml`/`@id:` diagram IDs (exclusively for `@parent`/`@child`), then backtick-preserving Markdown heading slugs and HTML `id`/`name` attributes, and finally uppercase `#L<line>` anchors.

- [extension.js:85-191](../../skills/diag-agent-cartographer/resources/ide-extension/extension.js#L85-L191) — `parseBufferLinks` tracks CommonMark fence lengths, blanks inline prose code spans, and parses `[[target{tooltip}label]]`, `@parent`, and `@child` spans.
- [extension.js:193-370](../../skills/diag-agent-cartographer/resources/ide-extension/extension.js#L193-L370) — `slugifyHeading` (preserving `<...>` inside backticks) and `resolveAnchorLineInText` resolve 1-based target lines.
- [extension.js:385-546](../../skills/diag-agent-cartographer/resources/ide-extension/extension.js#L385-L546) — `extractSourceBase` (gating `scheme === 'file'` vs workspace directory fallback) and `resolveLinkTarget`.
- [extension.js:548-644](../../skills/diag-agent-cartographer/resources/ide-extension/extension.js#L548-L644) — `createDocumentLinkProvider` and `createOpenTargetHandler` (`bmadDiag.openTarget`).

---

## - [ ] Block 5: Diagram Fence & Hyperlink Validation *(unvisited; unchanged during review)*

`validate_diagrams.py` anchors `@startuml` and `@enduml` to full lines so inline backticked mentions in Markdown prose never swallow surrounding text as a diagram, while reading unclosed `@startuml` blocks cleanly to EOF. Every diagram's `[[...]]` hyperlinks, tooltips/labels, `@parent`/`@child` paths, and body lines are checked for non-portable host/webview leaks (`host_path_leak`, including percent-encoded paths) and verified on disk for target file, diagram ID, heading slug, HTML anchor, or `#L<line>` bounds (`broken_hyperlink`).

- [validate_diagrams.py:21-57](../../skills/diag-agent-cartographer/scripts/validate_diagrams.py#L21-L57) — line-anchored `STARTUML_RE`/`ENDUML_RE`, CommonMark `FENCE_OPEN_RE`/`FENCE_CLOSE_RE`, `HYPERLINK_INNER_RE`, and token-bounded `RAW_HOST_LEAK_RE`.
- [validate_diagrams.py:143-193](../../skills/diag-agent-cartographer/scripts/validate_diagrams.py#L143-L193) — `extract_diagrams_from_file` with `closed` tracking so unclosed blocks keep their final line.
- [validate_diagrams.py:208-303](../../skills/diag-agent-cartographer/scripts/validate_diagrams.py#L208-L303) — `slugify_heading` and cached `inspect_target_file` indexing target line counts, diagram IDs, heading slugs, and HTML IDs.
- [validate_diagrams.py:306-541](../../skills/diag-agent-cartographer/scripts/validate_diagrams.py#L306-L541) — `is_host_path_leak`, `validate_hyperlink_target`, and `check_diagram_links_and_paths`.

---

## - [ ] Block 6: Local IDE Installer & Test Suites *(unvisited; unchanged during review)*

`install_ide_extension.py` installs `bmad.diag-plantuml-links@0.1.0` into `--target-dir` or detected `~/.{vscode,antigravity-ide,antigravity,cursor}/extensions` folders by staging a temporary copy first, removing stale `bmad.diag-plantuml-links*` directories, swapping the staged folder into place, and atomically upserting `extensions.json` when present. Automated tests cover the validator, installer, customization resolution, and headless JS execution (`node` / macOS `jsc`) for both `preview-svg-links.js` and `extension.js`.

- [install_ide_extension.py:42-192](../../skills/diag-agent-cartographer/scripts/install_ide_extension.py#L42-L192) — IDE discovery, `atomic_upsert_extensions_index` (`NamedTemporaryFile` + `os.fsync` + `os.replace`), overlap guard, and staged folder swap in `install_into_dir`.
- [test_validate_diagrams.py:97-292](../../skills/diag-agent-cartographer/scripts/tests/test_validate_diagrams.py#L97-L292) — unit tests for inline `@startuml` prose, unclosed EOF blocks, `host_path_leak`, relative `users/` routes & CommonMark fences, and `broken_hyperlink`.
- [test_install_ide_extension.py:34-65](../../skills/diag-agent-cartographer/scripts/tests/test_install_ide_extension.py#L34-L65) & [test_install_ide_extension.py:1057-1320](../../skills/diag-agent-cartographer/scripts/tests/test_install_ide_extension.py#L1057-L1320) — JS runtime health probe (`node` / `jsc`), installer idempotency & overlap tests, and headless DOM/VS Code harnesses.

---

## - [ ] Block 7: Periphery *(unvisited; unchanged during review)*

- [package.json:1-26](../../skills/diag-agent-cartographer/resources/ide-extension/package.json#L1-L26) — zero-dependency manifest declaring `onLanguage:markdown`, `onLanguage:plantuml`, `markdown.previewScripts`, and `bmadDiag.openTarget`.
- [bmod.toml:7-16](../../skills/diag-agent-cartographer/bmod.toml#L7-L16) — replaces leaked `file:/Users/...` path with portable `update_source = "file:skills"` and updates `post_install_message`.
- [customize.toml:25-60](../../skills/diag-agent-cartographer/customize.toml#L25-L60) — adds portable `[[path#anchor]]` principle and `IDE` menu item for Howard.
- [SKILL.md:10-33](../../skills/diag-agent-cartographer/SKILL.md#L10-L33) — documents relative `[[path#anchor]]` rules, `IDE` extension setup, and expanded validator checks.
- [help.md:1-5](../../skills/diag-agent-cartographer/help/help.md#L1-L5) — summarizes portable hyperlink rules and Howard's `IDE` installer action.
- [plan-fix-diag-agent-cartographer-svg-links.md:1-105](../plan-fix-diag-agent-cartographer-svg-links.md#L1-L105) — build plan, verification commands, and review triage log recorded for the change.
