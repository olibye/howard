# BMad Build & Review — Inputs, Processes, and Outputs Atlas

- **Domain Level:** Skill Workflow Architecture (L1 Context → L2 Skill Sequences)
- **Allowed Diagram Types:** `sequence` (active allowlist: `activity`, `c4`, `class`, `component`, `deployment`, `er`, `object`, `sequence`, `state`, `usecase`)
- **Viewing Tip:** Install a PlantUML browser extension (such as PlantUML Viewer or PlantUML Visualizer for Chrome/Firefox) to render inline PlantUML code blocks directly from source on GitHub.

---

## L1 Context Sheet — `bmad-build` & `bmad-review` End-to-End IPO

High-level sequence showing how inputs enter `bmad-build` and `bmad-review`, how each skill transforms them, and what artifacts/outputs each produces. Both skills drill down to dedicated L2 sequence sheets.

```plantuml
@startuml bmad-skills-ipo
' @type: sequence
' @child: bmad-build -> architecture-bmad-skills.md#bmad-build-ipo
' @child: bmad-review -> architecture-bmad-skills.md#bmad-review-ipo
hide footbox

participant Caller as U
participant "bmad-build" as B
participant "bmad-review" as R
participant Repo as W

U -> B : In: intent,\nticket, opts
B -> W : Clarify, plan,\ncode & diff
note over B : Lens review\n& triage
B -> W : Out: plan,\ndefer, commit
B --> U : Out: summary

U -> R : In: content,\nlenses, claims
R -> W : Stage diff &\nclaims file
note over R : Parallel +\nafter lenses
R -> W : Out: report
R --> U : Out: JSON+MD
@enduml
```

---

## L2 Detail Sheet — `bmad-build` Inputs, Processes, and Outputs

**Parent Sheet:** `architecture-bmad-skills.md#bmad-skills-ipo` (`bmad-build`)

### Summary Table

| Stage | Inputs | Processes | Outputs |
| --- | --- | --- | --- |
| **Activate & Step 01 (Clarify)** | User prompt, ticket ref (`tickets.py`), resumed `plan-*.md`, PRD/Arch/UX/Research docs, `route`/`review` overrides | Render skill via `render_skill.py`; resolve ticket/plan state; check clean VCS & single-goal scope | `{plan_file}` path (`plan-{slug}.md`), split goals in `deferred-work.md` |
| **Step 02 (Plan)** | Loaded intent & docs, codebase files | Subagent repo investigation; score `risk`; select `oneshot` (≤100 LOC) vs `full`; resolve token gate (≤1600) & Open Questions; Checkpoint 1 approval | Draft → `ready-for-dev` `plan-{slug}.md` with locked `<frozen-after-approval>` |
| **Step 03 / One-Shot (Implement)** | Approved `plan-{slug}.md`, `context:` files, `HEAD` revision | Capture `baseline_revision`; dispatch context-free coding subagent (or direct `oneshot`); stage `{diff_file}`; run `Verification` & Matrix Test Audit | Source/test edits, temp `{diff_file}`, `Implementation Notes` |
| **Step 04 (Review & Triage)** | `{diff_file}`, `{claims_file}` (`{plan_file}`), `{verbatim_intent}`, `quick` or `thorough` lenses | Run parallel reviewer subagents (`quick` or `blind-hunter`, `edge-case-hunter`, `verification-gap`, `intent-alignment`); verify claims (`high`/`medium`/`low`/`false`/`maybe-false`); cascade route (`intent_gap`→Step 02, `bad_plan`→Step 03, `patch`→subagent fix, `defer`→backlog) | `Review Triage Log`, `Plan Change Log`, patched code, `deferred-work.md` entries |
| **Step 05 (Present)** | Verified tree & `plan-{slug}.md` | Set `status: built`; create local conventional commit (no push); run `open_plan` / `on_complete` | `built` plan, local git commit, 1–2 sentence summary + next actions |

```plantuml
@startuml bmad-build-ipo
' @type: sequence
' @parent: architecture-bmad-skills.md#bmad-skills-ipo
hide footbox

participant Caller as U
participant "bmad-build" as B
participant Agents as A
participant Repo as W

U -> B : In: intent,\nticket, opts
B -> W : 1. render,\ntickets, VCS
B -> A : 2. Explore
A --> B : Code Map
B -> W : Draft plan
B --> U : Open Qs/Ckpt
U -> B : Approve plan
B -> A : 3. Implement
A -> W : Edit & test
B -> W : Diff, verify
B -> A : 4. Lenses
A --> B : Findings
B -> W : Triage/patch\nor loopback
B -> W : 5. Out: built\n& git commit
B --> U : Out: summary
@enduml
```

---

## L2 Detail Sheet — `bmad-review` Inputs, Processes, and Outputs

**Parent Sheet:** `architecture-bmad-skills.md#bmad-skills-ipo` (`bmad-review`)

### Summary Table

| Stage | Inputs | Processes | Outputs |
| --- | --- | --- | --- |
| **1. Resolve Customization** | `[workflow]` overrides (`bmad-review[.user].toml` or caller-forwarded fields), `persistent_facts`, `review_guidance`, `style_guide` | Run `resolve_customization.py`; execute `activation_steps_prepend`; load `file:` facts and standing directives | Resolved lens registry & output config (`json` / `markdown` / `both`) |
| **2. Stage & Classify** | `content` (diff, branch, uncommitted work, file, ticket, doc), optional `claims` | Stage unified diff to temp `{content_file}`; stage `claims` separately for `edge-case-hunter` only; classify `code` vs `docs` | Isolated temp paths `{content_file}`, `{claims_file}`, content class |
| **3–4. Select & Announce** | `{workflow.lenses}`, caller `lenses` filter | Filter enabled lenses by caller list or `applies_to` + `when`; emit 1-line plan; run `activation_steps_append` | Ordered execution plan (independent vs `after` lenses) |
| **5–6. Execute Lenses** | `{content_file}`, `also_consider`, `review_guidance`, `{claims_file}` (edge-case only) | Spawn independent lenses in parallel (`adversarial`, `edge-case-hunter`, `verification-gap`, `structure`); then pass findings to `after` lenses (`prose` after `structure`) | Per-lens unranked findings |
| **7. Assemble & Present** | All lens results, `output_format`, `output_preferences`, `report_path` | Merge all findings without deduping (overlap = signal) or severity ranking; run `on_complete` | Canonical JSON array (`lens`, `location`, `trigger_condition`, `guard_snippet`, `potential_consequence`) + Markdown report |

```plantuml
@startuml bmad-review-ipo
' @type: sequence
' @parent: architecture-bmad-skills.md#bmad-skills-ipo
hide footbox

participant Caller as U
participant "bmad-review" as R
participant Lenses as L
participant Store as T

U -> R : In: content,\nlenses, claims
R -> T : 1. Resolve\nworkflow cfg
R -> T : 2. Stage\ndiff/claims
R --> U : 3-4. Plan
R -> L : 5. Parallel\nindep lenses
L -> T : Read staged
L --> R : Findings
R -> L : 6. Dependent\nafter lenses
L --> R : Chained out
R -> T : 7. Out: file
R --> U : Out: JSON\n+ MD report
@enduml
```
