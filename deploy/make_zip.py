"""Package the app for Azure App Service: python deploy/make_zip.py  ->  deploy/out/app.zip

Includes the repository's files (tracked, plus new files that git does not ignore) and the built website
in frontend/dist. Leaves out every .env file, local databases and run logs, so no keys are uploaded.
Run `npm run build` in frontend/ first. App Service installs Python packages from requirements.txt
during the deployment (SCM_DO_BUILD_DURING_DEPLOYMENT=true), so no virtual environment is included.
"""
from __future__ import annotations

import subprocess
import sys
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "deploy" / "out" / "app.zip"


def excluded(path: str) -> bool:
    parts = PurePosixPath(path).parts
    name = parts[-1]
    if (name == ".env" or name.startswith(".env.")) and name != ".env.example":
        return True
    if name.endswith((".sqlite3", ".sqlite3-journal", ".sqlite3-wal", ".sqlite3-shm")):
        return True
    return parts[0] in {"diagnostics", ".git", ".venv"} or "node_modules" in parts or "__pycache__" in parts \
        or path.startswith("deploy/out/")


def files(root: Path = ROOT) -> list[str]:
    listed = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=root,
                            capture_output=True, text=True, check=True).stdout.splitlines()
    dist = [p.relative_to(root).as_posix() for p in (root / "frontend" / "dist").rglob("*") if p.is_file()]
    return sorted({path for path in listed + dist if (root / path).is_file() and not excluded(path)})


def main() -> int:
    if not (ROOT / "frontend" / "dist" / "index.html").is_file():
        print("frontend/dist is missing. Build the website first: cd frontend; npm run build", file=sys.stderr)
        return 1
    if not (ROOT / "requirements.txt").is_file():
        print("requirements.txt is missing at the repository root.", file=sys.stderr)
        return 1
    selected = files()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in selected:
            archive.write(ROOT / path, path)
    print(f"Wrote {OUT.relative_to(ROOT)}: {len(selected)} files, {OUT.stat().st_size / 1_048_576:.1f} MB "
          "(no .env files, databases or logs).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
