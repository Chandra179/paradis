"""Verify policies that Cargo accepts but does not enforce for members."""

import json
import subprocess
import tomllib
from pathlib import Path

metadata = json.loads(
    subprocess.check_output(
        ["cargo", "metadata", "--format-version", "1", "--locked", "--no-deps"]
    )
)
errors = []
for package in metadata["packages"]:
    if package["id"] not in metadata["workspace_members"]:
        continue
    path = Path(package["manifest_path"])
    data = tomllib.loads(path.read_text())
    for field in ("version", "edition", "rust-version", "publish"):
        if data["package"].get(field) != {"workspace": True}:
            errors.append(f"{path}: inherit package.{field}")
    if data.get("lints") != {"workspace": True}:
        errors.append(f"{path}: inherit workspace lints")
    for section in [data, *data.get("target", {}).values()]:
        for group in ("dependencies", "dev-dependencies", "build-dependencies"):
            for name, spec in section.get(group, {}).items():
                if not isinstance(spec, dict) or spec.get("workspace") is not True:
                    errors.append(f"{path}: inherit {group}.{name}")
    if package["name"] == "paradis-core" and any(
        d["kind"] != "dev"
        and d["name"]
        in {"paradis-document", "lux-server", "sqlx", "reqwest", "duckdb", "rusqlite"}
        for d in package["dependencies"]
    ):
        errors.append(
            f"{path}: review core dependencies against the in-memory anchor boundary"
        )
if errors:
    raise SystemExit("\n".join(errors))
print(f"Checked {len(metadata['workspace_members'])} workspace members")
