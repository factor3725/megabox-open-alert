"""GitHub Actions의 workflow를 시작하거나 켜고 끄는 작은 도구입니다.

감시를 국내 서버(self-hosted runner)에서 돌리면 그 서버에는 gh CLI가 없을 수 있어서,
workflow 안에서 gh 대신 이 파일을 씁니다. 표준 라이브러리만 사용합니다.

사용법:
    python ghapi.py dispatch watch.yml handoff_from=123   workflow를 시작합니다.
    python ghapi.py enable watchdog.yml                   workflow를 켭니다.
    python ghapi.py disable watch.yml                     workflow를 끕니다.
    python ghapi.py ensure-running watchdog.yml           돌고 있는 실행이 없으면 시작합니다.
"""

import json
import os
import sys
import time
import urllib.request

API_URL = "https://api.github.com"
REQUEST_TIMEOUT_SECONDS = 15
DISPATCH_ATTEMPTS = 5
DISPATCH_RETRY_SECONDS = 10


class GithubError(Exception):
    """GitHub API 요청이 실패했을 때 냅니다."""


def github_request(method, path, body=None):
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        raise GithubError("GH_TOKEN이 없습니다.")
    request = urllib.request.Request(
        API_URL + path,
        data=json.dumps(body).encode("utf-8") if body is not None else None,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "megabox-open-alert",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            text = response.read().decode("utf-8")
    except Exception as error:  # 접속 오류와 HTTP 오류를 모두 같은 오류로 다룹니다.
        raise GithubError(f"{method} {path} 요청에 실패했습니다: {type(error).__name__}: {error}") from error
    return json.loads(text) if text.strip() else None


def repository():
    name = os.environ.get("GITHUB_REPOSITORY") or os.environ.get("GH_REPO")
    if not name:
        raise GithubError("GITHUB_REPOSITORY가 없습니다.")
    return name


def default_ref():
    return os.environ.get("GITHUB_REF_NAME") or "main"


def workflow_path(repo, workflow_file):
    return f"/repos/{repo}/actions/workflows/{workflow_file}"


def workflow_state(repo, workflow_file):
    """workflow가 켜져 있으면 "active"입니다."""
    return github_request("GET", workflow_path(repo, workflow_file))["state"]


def active_runs(repo, workflow_file):
    """끝나지 않은 실행들입니다. 대기 중인 실행도 포함합니다."""
    runs = github_request("GET", workflow_path(repo, workflow_file) + "/runs?per_page=30")["workflow_runs"]
    return [run for run in runs if run.get("status") != "completed"]


def run_jobs(repo, run_id):
    return github_request("GET", f"/repos/{repo}/actions/runs/{run_id}/jobs?per_page=30")["jobs"]


def dispatch(repo, workflow_file, ref, inputs=None):
    body = {"ref": ref}
    if inputs:
        body["inputs"] = inputs
    github_request("POST", workflow_path(repo, workflow_file) + "/dispatches", body)


def dispatch_with_retry(repo, workflow_file, ref, inputs=None):
    for attempt in range(1, DISPATCH_ATTEMPTS + 1):
        try:
            dispatch(repo, workflow_file, ref, inputs)
            return
        except GithubError as error:
            print(f"{workflow_file}을 시작하지 못했습니다 ({attempt}/{DISPATCH_ATTEMPTS}): {error}", flush=True)
            if attempt == DISPATCH_ATTEMPTS:
                raise
            time.sleep(DISPATCH_RETRY_SECONDS)


def set_enabled(repo, workflow_file, enabled):
    action = "enable" if enabled else "disable"
    github_request("PUT", workflow_path(repo, workflow_file) + f"/{action}")


def ensure_running(repo, workflow_file, ref):
    """workflow를 켜고, 돌고 있는 실행이 없으면 시작합니다. 시작했으면 True입니다."""
    try:
        set_enabled(repo, workflow_file, True)
    except GithubError as error:
        print(f"{workflow_file}을 켜지 못했습니다. 그대로 계속합니다: {error}", flush=True)
    count = len(active_runs(repo, workflow_file))
    print(f"진행 중인 {workflow_file} 실행: {count}개", flush=True)
    if count:
        return False
    dispatch_with_retry(repo, workflow_file, ref)
    print(f"{workflow_file}을 시작했습니다.", flush=True)
    return True


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    command, workflow_file, extra = argv[0], argv[1], argv[2:]
    try:
        repo = repository()
        if command == "dispatch":
            inputs = dict(item.split("=", 1) for item in extra)
            dispatch_with_retry(repo, workflow_file, default_ref(), inputs)
            print(f"{workflow_file}을 시작했습니다.", flush=True)
        elif command == "enable":
            set_enabled(repo, workflow_file, True)
        elif command == "disable":
            set_enabled(repo, workflow_file, False)
            print(f"{workflow_file}을 껐습니다.", flush=True)
        elif command == "ensure-running":
            ensure_running(repo, workflow_file, default_ref())
        else:
            print(__doc__)
            return 2
    except (GithubError, ValueError) as error:
        print(f"오류: {error}", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
