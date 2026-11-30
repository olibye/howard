#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Install bundled bmad.diag-plantuml-links IDE extension into local VS Code-compatible IDEs."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

IDE_CONFIG_DIRS = (
    ".vscode",
    ".antigravity-ide",
    ".antigravity",
    ".cursor",
)


def default_source_dir() -> Path:
    return Path(__file__).resolve().parents[1] / "resources" / "ide-extension"


def load_extension_metadata(source_dir: Path) -> tuple[str, str, str]:
    manifest_path = source_dir / "package.json"
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    publisher = str(data["publisher"]).strip()
    name = str(data["name"]).strip()
    version = str(data["version"]).strip()
    ext_id = f"{publisher}.{name}"
    return ext_id, version, f"{ext_id}-{version}"


def discover_target_dirs(home_dir: Path) -> list[Path]:
    targets: list[Path] = []
    for ide_folder in IDE_CONFIG_DIRS:
        ide_root = home_dir / ide_folder
        if ide_root.is_dir():
            targets.append(Path(os.path.abspath(ide_root / "extensions")))
    return targets


def is_matching_entry(item: object, ext_id: str) -> bool:
    if not isinstance(item, dict):
        return False
    ident = item.get("identifier")
    if isinstance(ident, dict) and str(ident.get("id", "")).strip().lower() == ext_id.lower():
        return True
    rel_loc = str(item.get("relativeLocation", "")).strip()
    return rel_loc == ext_id or rel_loc.startswith(f"{ext_id}-")


def build_index_entry(ext_id: str, version: str, folder_name: str, dest_dir: Path) -> dict:
    abs_dest = Path(os.path.abspath(dest_dir))
    uri = abs_dest.as_uri()
    uri_path = urlsplit(uri).path
    return {
        "identifier": {"id": ext_id},
        "version": version,
        "location": {
            "$mid": 1,
            "fsPath": str(abs_dest),
            "path": uri_path,
            "external": uri,
            "scheme": "file",
        },
        "relativeLocation": folder_name,
        "metadata": {
            "installedTimestamp": int(time.time() * 1000),
            "source": "vsix",
        },
    }


def atomic_upsert_extensions_index(index_path: Path, new_entry: dict, ext_id: str) -> None:
    raw = index_path.read_text(encoding="utf-8").strip()
    entries = json.loads(raw) if raw else []
    if not isinstance(entries, list):
        raise ValueError(f"{index_path} must contain a JSON array of extensions")

    updated: list[object] = []
    replaced = False
    for item in entries:
        if is_matching_entry(item, ext_id):
            if not replaced:
                updated.append(new_entry)
                replaced = True
        else:
            updated.append(item)

    if not replaced:
        updated.append(new_entry)

    payload = json.dumps(updated, indent=2) + "\n"
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=index_path.parent,
            prefix=".extensions-",
            suffix=".json.tmp",
            delete=False,
        ) as tmp_file:
            tmp_path = Path(tmp_file.name)
            tmp_file.write(payload)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        os.replace(tmp_path, index_path)
    except Exception:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def _rmtree_force(target: Path) -> None:
    if sys.version_info >= (3, 12):
        shutil.rmtree(
            target,
            onexc=lambda func, p, _: (os.chmod(p, 0o700), func(p)),
        )
    else:
        shutil.rmtree(
            target,
            onerror=lambda func, p, _: (os.chmod(p, 0o700), func(p)),
        )


def install_into_dir(source_dir: Path, target_dir: Path, ext_id: str, version: str, folder_name: str) -> dict:
    abs_source = Path(os.path.abspath(os.path.expanduser(str(source_dir))))
    abs_target = Path(os.path.abspath(os.path.expanduser(str(target_dir))))
    dest_dir = abs_target / folder_name

    real_source = abs_source.resolve()
    real_target = Path(os.path.realpath(abs_target))
    real_dest = Path(os.path.realpath(dest_dir))
    if (
        real_source == real_target
        or real_source == real_dest
        or real_target in real_source.parents
        or real_source in real_target.parents
    ):
        raise ValueError(f"source_dir '{abs_source}' overlaps target_dir '{abs_target}'")

    abs_target.mkdir(parents=True, exist_ok=True)

    stage_root = Path(tempfile.mkdtemp(dir=abs_target, prefix=f".stage-{ext_id}-"))
    staged_dir = stage_root / folder_name
    removed: list[str] = []
    try:
        shutil.copytree(
            abs_source,
            staged_dir,
            ignore=shutil.ignore_patterns("__pycache__", ".*", "*.pyc"),
        )

        prefix = f"{ext_id}-"
        for child in sorted(abs_target.iterdir()):
            if child.name == ext_id or child.name.startswith(prefix):
                removed.append(child.name)
                if child.is_symlink() or child.is_file():
                    child.unlink()
                elif child.is_dir():
                    _rmtree_force(child)

        os.replace(staged_dir, dest_dir)
    finally:
        if stage_root.exists():
            _rmtree_force(stage_root)

    index_path = abs_target / "extensions.json"
    index_updated = False
    if index_path.exists():
        new_entry = build_index_entry(ext_id, version, folder_name, dest_dir)
        atomic_upsert_extensions_index(index_path, new_entry, ext_id)
        index_updated = True

    return {
        "target_dir": str(abs_target),
        "installed_path": str(dest_dir),
        "relative_location": folder_name,
        "removed": removed,
        "index_updated": index_updated,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--target-dir",
        action="append",
        default=[],
        help="Explicit IDE extensions folder to install into (repeatable)",
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=default_source_dir(),
        help="Extension source folder containing package.json",
    )
    parser.add_argument(
        "--home",
        type=Path,
        default=None,
        help="Home directory override for IDE auto-discovery",
    )
    args = parser.parse_args(argv)

    source_dir = Path(os.path.abspath(os.path.expanduser(str(args.source_dir))))
    if not (source_dir / "package.json").is_file():
        print(
            json.dumps(
                {
                    "ok": False,
                    "installed": [],
                    "errors": [f"Extension manifest not found at {source_dir / 'package.json'}"],
                    "warnings": [],
                },
                indent=2,
            )
        )
        return 1

    ext_id, version, folder_name = load_extension_metadata(source_dir)
    home_dir = Path(os.path.abspath(os.path.expanduser(str(args.home)))) if args.home else Path.home()

    if args.target_dir:
        targets = [Path(os.path.abspath(os.path.expanduser(raw))) for raw in args.target_dir]
    else:
        targets = discover_target_dirs(home_dir)

    installed: list[dict] = []
    errors: list[str] = []
    warnings: list[str] = []

    if not targets:
        warnings.append(
            "No local IDE configuration folders (.vscode, .antigravity-ide, .antigravity, .cursor) found; "
            "pass --target-dir <extensions-dir> to install into a custom location."
        )

    for target in targets:
        try:
            installed.append(install_into_dir(source_dir, target, ext_id, version, folder_name))
        except Exception as exc:
            errors.append(f"{target}: {exc}")

    result = {
        "ok": len(errors) == 0,
        "extension_id": ext_id,
        "version": version,
        "installed": installed,
        "errors": errors,
        "warnings": warnings,
    }
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
