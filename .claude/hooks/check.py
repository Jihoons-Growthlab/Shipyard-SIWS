"""Claude hooks: validate edited source syntax and report whitespace errors."""
import ast
import json
import os
from pathlib import Path
import re
import subprocess
import sys


def project_root(event):
    """The checkout being worked on: Claude names it; otherwise the Git top level of the session's directory,
    so a session in a linked worktree checks that worktree even when the hook script lives in the main checkout."""
    if os.environ.get("CLAUDE_PROJECT_DIR"):
        return Path(os.environ["CLAUDE_PROJECT_DIR"])
    result = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=event.get("cwd") or os.getcwd(),
                            capture_output=True, text=True)
    if result.returncode == 0:
        return Path(result.stdout.strip())
    return Path(__file__).resolve().parents[2]


def check(event):
    root = project_root(event)
    if event.get("hook_event_name") == "Stop":
        if event.get("stop_hook_active"):
            return
        subprocess.run(["git", "diff", "--check"], cwd=root, check=True)
        subprocess.run(["git", "diff", "--cached", "--check"], cwd=root, check=True)
        return

    payload = event.get("tool_input", {})
    filename = payload.get("file_path")
    filenames = [filename] if filename else []
    if event.get("tool_name") == "apply_patch" and isinstance(payload.get("command"), str):
        filenames.extend(re.findall(r"^\*\*\* (?:Add File|Update File|Move to): (.+)$",
                                    payload["command"], re.MULTILINE))
    cwd = Path(event.get("cwd") or root)
    for filename in dict.fromkeys(filenames):
        check_file(root, cwd, filename)


def check_file(root, cwd, filename):
    path = Path(filename)
    if not path.is_absolute():
        path = cwd / path
    path = path.resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        return
    if path.suffix == ".py":
        ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    elif path.suffix == ".json":
        json.loads(path.read_text(encoding="utf-8-sig"))
    elif path.suffix == ".sh":
        subprocess.run(["bash", "-n", str(path)], check=True)


if __name__ == "__main__":
    try:
        check(json.load(sys.stdin))
    except (OSError, ValueError, SyntaxError, subprocess.CalledProcessError) as error:
        print(f"SIWS 검사 실패: {error}", file=sys.stderr)
        sys.exit(2)
