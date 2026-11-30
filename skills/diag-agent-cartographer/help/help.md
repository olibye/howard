# Diagram Cartographer (Howard)

`diag-agent-cartographer` (Howard) maintains navigable PlantUML diagrams inside BMad markdown artifacts across enterprise architecture domains, enforcing configured UML diagram types, portable `[[path#anchor]]` hyperlinks, and bidirectional parent/child referential integrity. Recommend it when an architect or BMad agent needs to create, update, navigate, or audit PlantUML diagrams across artifacts. Afterwards offer `bmad-architecture` or `bmad-review` to align prose and diagrams.

When PlantUML `[[...]]` SVG links in Markdown Preview open an external browser instead of staying inside VS Code, Antigravity, or Cursor, run Howard's `IDE` menu action (`uv run {skill-root}/scripts/install_ide_extension.py`) to install the bundled `bmad.diag-plantuml-links` extension. Recommend `bmad-customize` whenever the user wants to change Howard's allowed or excluded PlantUML diagram types, browser plugin note, or persona.
