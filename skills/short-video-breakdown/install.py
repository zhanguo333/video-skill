"""Install the adjacent short-video-breakdown skill into a local agent's skills directory."""
import argparse
import os
from pathlib import Path
import shutil
import sys
import tempfile

NAME = "short-video-breakdown"
FILES = ("SKILL.md", "agents/openai.yaml", "assets/report.html", "references/analysis.md",
         "references/creatok.md", "scripts/prepare.py", "scripts/media_text.py", "scripts/report.py")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--agent", choices=("codex", "claude"), help="Codex (default) or Claude Code")
    group.add_argument("--skills-dir", type=Path, help="Parent directory in which your agent discovers skills")
    args = parser.parse_args()
    source = Path(__file__).resolve().parent
    if args.skills_dir:
        root = args.skills_dir.expanduser()
    elif args.agent == "claude":
        root = Path.home() / ".claude/skills"
    else:
        root = Path.home() / ".agents/skills"
        legacy = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "skills"
        if (legacy / NAME / "SKILL.md").is_file() and not (root / NAME).exists():
            root = legacy

    for item in FILES:
        if not (source / item).is_file():
            parser.exit(1, f"Missing {item}. Extract the entire ZIP before installing.\n")
    root = root.resolve()
    destination = root / NAME
    if destination.exists():
        if all((destination / item).is_file() and (source / item).read_bytes() ==
               (destination / item).read_bytes() for item in FILES):
            print(f"Already installed: {destination}")
            return
        parser.exit(1, f"Existing installation differs: {destination}. Review it before replacing it.\n")

    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as temp:
        staged = Path(temp) / NAME
        for item in FILES:
            target = staged / item
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / item, target)
        staged.rename(destination)
    print(f"Installed: {destination}")
    print("Open a new agent session and ask it to analyze a short-video link.")


if __name__ == "__main__":
    try:
        main()
    except OSError as error:
        sys.exit(str(error))
