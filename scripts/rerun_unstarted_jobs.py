"""Re-run, once, the jobs of a workflow run that GitHub cancelled because no hosted runner took them.

    python3 scripts/rerun_unstarted_jobs.py OWNER/REPO RUN_ID            # re-runs them if that is all that failed
    python3 scripts/rerun_unstarted_jobs.py OWNER/REPO RUN_ID --dry-run  # only says what it would do

GitHub sometimes has no free hosted macOS runner. After about 15 minutes it cancels the job, with the annotation "The
job was not acquired by Runner of type hosted even after multiple attempts", and the run fails although no step ran.
Such a job has no steps and no runner name. Used by `.github/workflows/nightly-retry.yml` (DECISIONS.md, D36).

A run is re-run only when it is its first attempt and every job that did not succeed is such a job, so a test that
failed, or a shortage that lasts into the second attempt, stays red. Standard library only, so the workflow needs no
install. The token comes from GH_TOKEN or GITHUB_TOKEN.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from collections.abc import Iterable, Mapping
from typing import Any

API = "https://api.github.com"
FINE = {"success", "skipped", "neutral"}


def never_started(job: Mapping[str, Any]) -> bool:
    """A job GitHub cancelled before any runner took it: no steps ran and no runner is named."""
    return job.get("conclusion") == "cancelled" and not job.get("steps") and not job.get("runner_name")


def jobs_to_rerun(jobs: Iterable[Mapping[str, Any]]) -> list[str]:
    """Names of the jobs to re-run: all unsuccessful jobs if each of them never started, otherwise none."""
    unsuccessful = [j for j in jobs if j.get("conclusion") not in FINE]
    if unsuccessful and all(never_started(j) for j in unsuccessful):
        return [str(j.get("name")) for j in unsuccessful]
    return []


def _request(method: str, url: str, token: str) -> Any:
    req = urllib.request.Request(
        url,
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = resp.read()
    return json.loads(body) if body else None


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    dry_run = "--dry-run" in args
    args = [a for a in args if a != "--dry-run"]
    if len(args) != 2 or not args[1].isdigit() or args[0].count("/") != 1:
        print(__doc__.strip().splitlines()[0], file=sys.stderr)
        print("usage: rerun_unstarted_jobs.py OWNER/REPO RUN_ID [--dry-run]", file=sys.stderr)
        return 2
    repo, run_id = args
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    if not token:
        print("GH_TOKEN or GITHUB_TOKEN is needed", file=sys.stderr)
        return 2
    run = _request("GET", f"{API}/repos/{repo}/actions/runs/{run_id}", token)
    if run.get("run_attempt") != 1:
        print(f"run {run_id} is attempt {run.get('run_attempt')}: nothing is re-run after the first attempt")
        return 0
    jobs = _request("GET", f"{API}/repos/{repo}/actions/runs/{run_id}/jobs?filter=latest&per_page=100", token)
    names = jobs_to_rerun(jobs.get("jobs", []))
    if not names:
        print(f"run {run_id}: no job to re-run (a job that ran failed, or nothing failed)")
        return 0
    print(
        f"run {run_id}: no runner took {', '.join(names)}; " + ("would re-run" if dry_run else "re-running")
    )
    if not dry_run:
        _request("POST", f"{API}/repos/{repo}/actions/runs/{run_id}/rerun-failed-jobs", token)
    return 0


if __name__ == "__main__":
    sys.exit(main())
