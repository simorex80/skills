import subprocess
import sys
from pathlib import Path

from discover_skills import discover, reject_link


def raise_walk_error(error: OSError) -> None:
    raise error


def has_suite(skill: Path) -> bool:
    tests = skill / "tests"
    reject_link(tests)
    if not tests.exists():
        return False
    if not tests.is_dir():
        raise ValueError(f"Not a test directory: {str(tests)!r}")

    found = False
    for directory, subdirs, files in tests.walk(on_error=raise_walk_error):
        for name in (*subdirs, *files):
            reject_link(directory / name)
        found |= any(name.startswith("test_") and name.endswith(".py") for name in files)
    return found


def main(root: Path) -> int:
    try:
        skills = (manifest.parent for manifest in discover(root))
        suites = [skill for skill in skills if has_suite(skill)]
    except (OSError, ValueError) as error:
        print(f"Marketplace test discovery failed: {error}", file=sys.stderr)
        return 1

    if not suites:
        print("No marketplace unittest suites found.")

    failed = False
    for skill in suites:
        print(f"Testing {skill.relative_to(root).as_posix()!r}", flush=True)
        result = subprocess.run(
            [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py", "-v"],
            cwd=skill,
            check=False,
        )
        failed |= result.returncode != 0
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main(Path(__file__).resolve().parents[2]))
