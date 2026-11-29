#!/usr/bin/env python3
"""Validate the selected home disk before invoking the standalone Compose profile."""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import subprocess
import sys

from home_preflight import PreflightError, check


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=Path(".env.home"))
    parser.add_argument("--project-name", default="omnimemory-home")
    parser.add_argument("--no-build", action="store_true", help="Reuse previously built local application images.")
    args = parser.parse_args()
    env_file = args.env_file.resolve()
    root = Path(__file__).resolve().parent.parent
    try:
        check(env_file)
    except (PreflightError, OSError) as exc:
        print(f"Home startup refused: {exc}", file=sys.stderr)
        return 1
    if shutil.which("docker") is None:
        print("Docker Compose v2 is required; no services were started.", file=sys.stderr)
        return 1
    command = [
        "docker", "compose", "--env-file", str(env_file),
        "--project-name", args.project_name, "-f", str(root / "compose.home.yml"),
    ]
    # Quiet validation avoids printing expanded credentials from `compose config`.
    result = subprocess.run(command + ["config", "--quiet"], cwd=root, check=False)
    if result.returncode:
        return result.returncode
    if not args.no_build:
        result = subprocess.run(command + ["build"], cwd=root, check=False)
        if result.returncode:
            return result.returncode
    return subprocess.run(command + ["up", "-d"], cwd=root, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
