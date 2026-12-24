#!/usr/bin/env python3
"""Check the model downloads that a first launch depends on.

    urls      every file answers and has the expected size; downloads one byte of each
    download  download every file into a temporary directory and verify size and SHA-256
    report    open an issue for a failed scheduled check, or comment on the open one

Repositories, revisions, file names, hashes and addresses come from app/models.py.
The program does not use file sizes, so they are recorded in model_sizes.json; the
tests fail when that file no longer lists the same revisions and files.

Standard library only, so the scheduled workflow needs no dependency install.
"""

import argparse
import hashlib
import http.client
import json
import logging
import os
import pathlib
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
SIZES_PATH = pathlib.Path(__file__).with_name("model_sizes.json")
USER_AGENT = "model-url-check/1.0"
ISSUE_TITLE = "Speech model download check failed"


def load_models(data_dir):
    """Import app.models with its data directory pointed away from the user's own."""
    os.environ["MC_DATA_DIR"] = str(data_dir)
    sys.path.insert(0, str(ROOT))
    from app import models

    if models.config.DATA_DIR != pathlib.Path(data_dir):
        raise RuntimeError("app.config was imported before the data directory was set")
    return models


def load_sizes():
    return json.loads(SIZES_PATH.read_text(encoding="utf-8"))


def size_key(models, repo):
    return f"{repo}@{models.REVISIONS[repo]}"


def manifest_problems(models, sizes):
    """Differences between the recorded sizes and what the program downloads."""
    problems = []
    expected = {size_key(models, repo): set(files) for repo, files in models.FILES.items()}
    for key in sorted(expected.keys() - sizes.keys()):
        problems.append(f"no sizes recorded for {key}")
    for key in sorted(sizes.keys() - expected.keys()):
        problems.append(f"sizes recorded for {key}, which the program does not download")
    for key in sorted(expected.keys() & sizes.keys()):
        for name in sorted(expected[key] - sizes[key].keys()):
            problems.append(f"no size recorded for {key} {name}")
        for name in sorted(sizes[key].keys() - expected[key]):
            problems.append(f"size recorded for {key} {name}, which the program does not download")
        for name, size in sizes[key].items():
            if type(size) is not int or size <= 0:
                problems.append(f"size of {key} {name} is not a positive integer")
    return problems


def remote_size(url, timeout):
    """Total size of the file at url, fetching only its first byte."""
    request = urllib.request.Request(url, headers={"Range": "bytes=0-0", "User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        if response.status == 206:
            total = response.headers.get("Content-Range", "").rpartition("/")[2]
        else:  # the server ignored Range; the body is left unread
            total = response.headers.get("Content-Length", "")
        if not total.isdigit():
            raise ValueError(f"HTTP {response.status} without a file size")
        if not response.read(1):
            raise ValueError(f"HTTP {response.status} with an empty body")
        return int(total)


def _transient(error):
    if isinstance(error, urllib.error.HTTPError):
        return error.code == 429 or error.code >= 500
    return isinstance(error, (OSError, http.client.HTTPException))


def probe(url, expected, timeout, attempts, retry_delay):
    """None when the file is fine, otherwise the reason it is not."""
    for attempt in range(1, attempts + 1):
        try:
            size = remote_size(url, timeout)
        except (OSError, http.client.HTTPException, ValueError) as error:
            if isinstance(error, urllib.error.HTTPError):
                error.close()
            if _transient(error) and attempt < attempts:
                time.sleep(retry_delay * attempt)
                continue
            return f"{error} (attempt {attempt} of {attempts})"
        if size != expected:
            return f"size is {size} bytes, expected {expected}"
        return None


def check_urls(models, sizes, timeout=30, attempts=3, retry_delay=10):
    problems = manifest_problems(models, sizes)
    for repo, files in models.FILES.items():
        for name in files:
            expected = sizes.get(size_key(models, repo), {}).get(name)
            if expected is None:
                continue  # already listed by manifest_problems
            url = models.file_url(repo, name)
            reason = probe(url, expected, timeout, attempts, retry_delay)
            print(f"{'FAIL' if reason else 'ok  '} {repo}/{name} {reason or expected}", flush=True)
            if reason:
                problems.append(f"{repo}/{name}: {reason}\n  {url}")
    return problems


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_downloads(models, sizes):
    """Download through the program's own models.ensure(), then verify every file."""
    problems = manifest_problems(models, sizes)
    for repo, files in models.FILES.items():
        try:
            directory = models.ensure(repo)
        except Exception as error:
            problems.append(f"{repo}: download failed: {error}")
            continue
        for name in files:
            size = (directory / name).stat().st_size
            digest = sha256_of(directory / name)
            expected = sizes.get(size_key(models, repo), {}).get(name)
            reasons = []
            if size != expected:
                reasons.append(f"size is {size} bytes, expected {expected}")
            if digest != models.SHA256[repo][name]:
                reasons.append(f"SHA-256 is {digest}, expected {models.SHA256[repo][name]}")
            print(f"{'FAIL' if reasons else 'ok  '} {repo}/{name} {size} {digest}", flush=True)
            problems.extend(f"{repo}/{name}: {reason}" for reason in reasons)
    return problems


def _github(url, token, payload=None):
    request = urllib.request.Request(
        url,
        data=None if payload is None else json.dumps(payload).encode(),
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "User-Agent": USER_AGENT,
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def report_failure(detail, env):
    """Open the failure issue, or comment on the one this workflow already opened."""
    issues = f"{env.get('GITHUB_API_URL', 'https://api.github.com')}/repos/{env['GITHUB_REPOSITORY']}/issues"
    token = env["GITHUB_TOKEN"]
    run = (f"{env.get('GITHUB_SERVER_URL', 'https://github.com')}/{env['GITHUB_REPOSITORY']}"
           f"/actions/runs/{env.get('GITHUB_RUN_ID', '')}")
    # Fenced, so text that came from a server cannot mention anyone or add links.
    body = f"```text\n{detail.replace('```', '')[:50000]}\n```\n\nRun: {run}"
    page = 1
    while True:
        # Only the workflow's own issues: anyone can open one with the same title.
        found = _github(f"{issues}?state=open&creator=github-actions%5Bbot%5D&per_page=100&page={page}", token)
        for issue in found:
            if issue["title"] == ISSUE_TITLE and "pull_request" not in issue:
                _github(f"{issues}/{issue['number']}/comments", token, {"body": body})
                return f"commented on issue #{issue['number']}"
        if len(found) < 100:
            break
        page += 1
    created = _github(issues, token, {"title": ISSUE_TITLE, "body": body})
    return f"opened issue #{created['number']}"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    urls = commands.add_parser("urls", help="check addresses and sizes without downloading")
    urls.add_argument("--report", type=pathlib.Path, help="write the failures to this file")
    urls.add_argument("--timeout", type=float, default=30)
    urls.add_argument("--attempts", type=int, default=3)
    urls.add_argument("--retry-delay", type=float, default=10)
    commands.add_parser("download", help="download everything and verify size and SHA-256")
    report = commands.add_parser("report", help="open or update the GitHub issue")
    report.add_argument("--report", type=pathlib.Path, required=True, help="file written by the urls command")
    args = parser.parse_args(argv)

    if args.command == "report":
        try:
            detail = args.report.read_text(encoding="utf-8")
        except OSError:
            detail = "The check stopped before it could write a report. See the run log."
        print(report_failure(detail, os.environ))
        return 0

    with tempfile.TemporaryDirectory(prefix="model-check-") as data_dir:
        if args.command == "urls":
            models = load_models(data_dir)
            problems = check_urls(models, load_sizes(), args.timeout, args.attempts, args.retry_delay)
        else:
            logging.basicConfig(level=logging.INFO, format="%(message)s")
            print(f"Downloading into {data_dir}, removed afterwards", flush=True)
            models = load_models(data_dir)
            problems = verify_downloads(models, load_sizes())
    if not problems:
        print("All model files passed.")
        return 0
    text = "\n".join(f"- {problem}" for problem in problems)
    print(f"\n{len(problems)} problem(s):\n{text}", file=sys.stderr)
    if args.command == "urls" and args.report:
        args.report.write_text(text + "\n", encoding="utf-8")
    return 1


if __name__ == "__main__":
    sys.exit(main())
