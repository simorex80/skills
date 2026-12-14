"""Run the marketplace's static SkillEvaluator gate."""

import html
import json
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from discover_skills import discover


CHECKS = "schema,version,security,pii,license,code-integrity,dependency,unicode,quality,lint,harness"
RISK_LIMIT = 50


def read_verdict(folder: Path, exit_code: int) -> tuple[bool, int]:
    try:
        report_file, = folder.glob("skillevaluator-output-*.json")
        report = json.loads(report_file.read_bytes())
        security, = (result for result in report["results"] if result["validator"] == "Security Scan")
        risk = security["skillspector_applicability"]["raw_risk_score"]
        if type(risk) is not int or not 0 <= risk <= 100:
            raise ValueError("Invalid raw risk score")
        passed = report["overall_passed"] is True and security["status"] == "passed"
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ValueError("Missing or incomplete scanner evidence") from error
    return exit_code == 0 and passed and risk <= RISK_LIMIT, risk


def replay_scan_log(log_path: Path) -> None:
    # Scanner output may include workflow commands quoted from a skill.
    resume_token = uuid4().hex
    print(f"::stop-commands::{resume_token}", flush=True)
    try:
        with log_path.open(encoding="utf-8", errors="replace") as log:
            for line in log:
                print(line, end="" if line.endswith("\n") else "\n")
    finally:
        print(f"::{resume_token}::", flush=True)


def scan_one(root: Path, skill: Path, output: Path) -> tuple[str, str, str]:
    output.mkdir(parents=True)
    path = skill.relative_to(root).as_posix()
    print(f"::group::{path!r}", flush=True)
    log_path = output / "scan.log"
    try:
        with log_path.open("wb") as log:
            try:
                result = subprocess.run(
                    ["skillevaluator", "validate", str(skill), "--type", "skill",
                     "--tiers", "1", "--checks", CHECKS, "--no-llm", "--continue-on-failure",
                     "-r", "json,markdown", "-o", str(output)],
                    cwd=root, stdout=log, stderr=subprocess.STDOUT, check=False,
                )
            except OSError as error:
                log.write(f"Could not launch SkillEvaluator: {error}\n".encode("utf-8"))
                result = None
        replay_scan_log(log_path)
    finally:
        print("::endgroup::", flush=True)

    if result is None:
        return "Incomplete", "Could not launch SkillEvaluator; see scan.log", "N/A"
    try:
        passed, risk = read_verdict(output, result.returncode)
    except ValueError as error:
        return "Incomplete", f"{error} (exit {result.returncode})", "N/A"
    status = "Passed" if passed else "Blocked"
    return status, f"{status} (exit {result.returncode})", f"{risk}/100"


def code_cell(path: str) -> str:
    literal = path.replace("\r", r"\r").replace("\n", r"\n")
    return f"<code>{html.escape(literal).replace('|', '&#124;')}</code>"


def write_summary(summary_path: Path, outcomes: dict[str, list[str]]) -> None:
    header = "| Skill | Status | Raw risk | Report folder |\n| --- | --- | ---: | --- |\n"
    counts = " / ".join(f"**{len(rows)} {status.lower()}**" for status, rows in outcomes.items())
    with summary_path.open("a", encoding="utf-8") as summary:
        summary.write(f"## SkillEvaluator static validation\n\n{counts}\n\n")
        summary.write(f"Tier 1 without an LLM. Raw SkillSpector risk above {RISK_LIMIT}/100 fails the gate.\n\n")
        failures = outcomes["Blocked"] + outcomes["Incomplete"]
        if failures:
            summary.write("### Needs attention\n\n" + header + "\n".join(failures) + "\n\n")
        if outcomes["Passed"]:
            summary.write("### Passed skills\n\n" + header + "\n".join(outcomes["Passed"]) + "\n\n")
        summary.write("See the `skillevaluator-reports` artifact for logs and full reports.\n")


def run(root: Path, reports: Path, summary: Path) -> int:
    manifests = discover(root)
    reports.mkdir()
    outcomes: dict[str, list[str]] = {"Passed": [], "Blocked": [], "Incomplete": []}
    for manifest in manifests:
        skill = manifest.parent
        relative = skill.relative_to(root)
        name = relative.as_posix()
        status, detail, risk = scan_one(root, skill, reports / relative)
        outcomes[status].append(f"| {code_cell(name)} | {detail} | {risk} | {code_cell(name + '/')} |")
    write_summary(summary, outcomes)
    return int(bool(outcomes["Blocked"] or outcomes["Incomplete"]))


def main() -> int:
    try:
        return run(
            Path(__file__).resolve().parents[2],
            Path(os.environ["RUNNER_TEMP"]).resolve() / "skillevaluator-reports",
            Path(os.environ["GITHUB_STEP_SUMMARY"]),
        )
    except (KeyError, OSError, ValueError) as error:
        print(f"SkillEvaluator scan could not complete: {error!r}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
