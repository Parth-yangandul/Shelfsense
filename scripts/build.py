"""Build the Lambda package and write what was actually installed."""
import hashlib
import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from importlib.metadata import distributions
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "build" / "package"


def manifest(declared_text, locked_text, installed, git_sha, build_id, built_at):
    declared = dict(re.findall(r"^([A-Za-z0-9_.-]+)\s*([<>=!~][^#\n]*?)\s*$", declared_text, re.M))
    pins = dict(re.findall(r"^([A-Za-z0-9_.-]+)==([^\s\\]+)", locked_text, re.M))
    return {
        "type": "build_manifest", "schema_version": "1.0",
        "surface": "api", "environment": "dev",
        "build_id": build_id, "git_sha": git_sha, "built_at": built_at,
        "runtime": {"name": "python", "version": "3.12"}, "package_manager": "uv",
        "lockfile_sha256": hashlib.sha256(locked_text.encode()).hexdigest(),
        # top-level dependencies only
        "declared": declared,
        "locked": {name: pins.get(name) for name in declared},
        "installed": {name: installed.get(name) for name in declared},
    }


def main():
    shutil.rmtree(PACKAGE, ignore_errors=True)
    lock = ROOT / "api" / "requirements.txt"
    subprocess.run(
        ["uv", "pip", "install", "--target", str(PACKAGE), "--python-version", "3.12",
         "--python-platform", "x86_64-manylinux2014", "--require-hashes", "-r", str(lock)],
        check=True,
    )
    shutil.rmtree(PACKAGE / "bin", ignore_errors=True)  # holds local paths, unused by Lambda
    for source in (ROOT / "api").glob("*.py"):
        shutil.copy(source, PACKAGE)
    installed = {d.metadata["Name"].lower(): d.version for d in distributions(path=[str(PACKAGE)])}
    result = manifest(
        (ROOT / "api" / "requirements.in").read_text(),
        lock.read_text().replace("\r\n", "\n"),
        installed,
        os.environ.get("GITHUB_SHA", "local"),
        "gha#" + os.environ.get("GITHUB_RUN_NUMBER", "0"),
        datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
    (ROOT / "build" / "manifest.json").write_text(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
