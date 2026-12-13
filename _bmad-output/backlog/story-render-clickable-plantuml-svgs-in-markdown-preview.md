---
id: 1
type: story
title: "Render clickable PlantUML SVGs in built-in Markdown Preview"
parent: ""
covers: []
sources: []
companions: []
after: []
refined: true
hitl: true
risk: medium
---

# Render clickable PlantUML SVGs in built-in Markdown Preview

## Description

Opening a Markdown file with fenced PlantUML blocks in the IDE's built-in Markdown Preview renders each diagram inline as a clickable SVG using the local PlantUML CLI (with no remote server required), and clicking workspace links inside those diagrams opens the target file inside the IDE editor instead of launching an external browser. After the extension is installed locally, the user reloads the IDE window to activate it.

## Requirements

1. **Inline SVG rendering in built-in Markdown Preview**
   **Given** a Markdown document containing a fenced `plantuml`, `puml`, or `uml` diagram block and a working local PlantUML CLI
   **When** the document is opened in the IDE's built-in Markdown Preview
   **Then** the diagram renders inline as an SVG without requiring a configured PlantUML server
   **And** the renderer invokes the configured PlantUML command setting when set, defaulting to `plantuml`
   **And** external-target navigation attributes (`target`, `xlink:show`) are stripped from workspace links in the rendered SVG

2. **Non-blocking render with content-hash caching**
   **Given** a PlantUML block that has not yet been rendered in the current session
   **When** the built-in Markdown Preview renders the document
   **Then** the preview immediately displays a lightweight loading placeholder without freezing the IDE, renders the diagram asynchronously in the background, caches the SVG by diagram content hash, and refreshes the preview to show the diagram
   **And** subsequent renders of the same unchanged diagram serve the cached SVG immediately without re-invoking the PlantUML CLI
   **And** if the local PlantUML CLI is missing, times out, or returns a syntax or render error, the preview displays a readable inline error message instead of crashing or hanging

3. **Coexistence with third-party PlantUML extensions**
   **Given** a third-party PlantUML extension is also installed and registers its own Markdown Preview renderer
   **When** a Markdown document with a PlantUML block is previewed in the built-in Markdown Preview
   **Then** our extension's inline SVG renderer takes precedence regardless of extension load order, instead of showing a "PlantUML server not configured" warning or a non-clickable image

4. **In-IDE workspace link opening from rendered SVGs**
   **Given** a PlantUML diagram rendered inline in the built-in Markdown Preview containing a relative workspace link (such as a sibling or parent file path, a Markdown file with a heading or diagram anchor, or a file with a `#L<line>` anchor)
   **When** the user clicks that link inside the diagram
   **Then** the target opens inside the IDE editor (or scrolls smoothly to the anchor for same-document links) and does not launch an external browser
   **And** external links (`https://`, `http://`, `mailto:`, `vscode:`, `vscode-insiders:` outside webview CDN hosts) remain untouched and open externally as normal

5. **Local IDE installation and version bump**
   **Given** the updated bundled IDE extension
   **When** the local IDE installer runs against the user's detected IDE extension directories
   **Then** the updated extension is installed and registered in each IDE's extension index with an incremented version, replacing any older copy of the same extension without disturbing other installed extensions

## Constraints

- Zero external runtime dependencies in the bundled IDE extension (Node built-ins only) and stdlib-only Python installer.
- Zero host-specific file paths in committed extension or skill files.

## Boundaries

- Must not change: External URL links (`https://`, `http://`, `mailto:`, `vscode:`, `vscode-insiders:`) still open externally.
- Must not change: Source-buffer `Cmd+Click` link resolution in Markdown and PlantUML editors (`[[target]]`, `' @parent:`, `' @child:`) continues to work.
- Must not change: Third-party PlantUML `.puml` syntax highlighting and standalone `Alt+D` preview are not broken.
- Out of scope: Markdown Preview Enhanced (MPE) custom webview integration.

## References

- plan — `_bmad-output/plan-fix-diag-agent-cartographer-svg-links.md`, section Intent, I/O & Edge-Case Matrix

## Notes

- Decision: Use built-in Markdown Preview with local inline SVG rendering (Option A) instead of hooking Markdown Preview Enhanced (2026-12-13).
- Decision: Local PlantUML CLI command defaults to `plantuml` and is configurable via an extension setting; no remote PlantUML server is required (2026-12-13).
- Decision: Bump the bundled extension version from `0.1.0` to `0.2.0` so IDE extension registries pick up the update cleanly (2026-12-13).
- Decision: Keep as a standalone backlog story under `_bmad-output/backlog/` rather than creating a new initiative (2026-12-13).
- Decision: Risk is `medium` and `hitl` is `true` — after local installation, the user reloads the IDE window and clicks a workspace link in built-in Markdown Preview to verify live behavior (2026-12-13).
