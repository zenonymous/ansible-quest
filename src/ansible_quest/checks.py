"""Mission validation.

Two rules make `quest check` trustworthy:

1. Host-state checks inspect the *actual* containers via `docker exec`, so
   they can't be fooled by playbook text and don't depend on the learner's
   SSH setup being healthy.
2. Process checks (idempotence, vault hygiene, ansible connectivity) run the
   learner's real artifacts from their real workspace, exactly as they would.

Every check returns a CheckResult with what was observed, so failures read
like a senior engineer's review, not a boolean.
"""

from __future__ import annotations

import contextlib
import os
import re
import shlex
import signal
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

from . import config, docker_env
from .missions import Mission


@dataclass
class CheckResult:
    id: str
    desc: str
    passed: bool
    fail_msg: str = ""   # in-character message from the mission file
    detail: str = ""     # what the validator actually observed


def _venv_bin() -> Path:
    return Path(sys.executable).parent


def _local_env() -> dict:
    env = dict(os.environ)
    env["PATH"] = f"{_venv_bin()}:{env.get('PATH', '')}"
    # validator robustness: never block on host-key prompts or color codes
    env["ANSIBLE_HOST_KEY_CHECKING"] = "False"
    env["ANSIBLE_FORCE_COLOR"] = "0"
    env["ANSIBLE_NOCOLOR"] = "1"
    # checks read results as JSON; the learner's ansible.cfg may ask for YAML
    env["ANSIBLE_CALLBACK_RESULT_FORMAT"] = "json"
    env.setdefault("ANSIBLE_PYTHON_INTERPRETER", "auto_silent")
    return env


def _local_run(cmd: str, workspace: Path, timeout: int = 120) -> subprocess.CompletedProcess:
    # stdin is closed on purpose. Without it the child inherits the learner's
    # terminal, and anything that asks a question — a playbook left with
    # `debugger: on_failed`, a vault prompt, an ssh host-key confirmation —
    # blocks `quest check` forever instead of failing with something readable.
    #
    # The command gets its own session so a timeout can kill the whole tree.
    # Killing only the shell orphans whatever it started: a timed-out
    # ansible-playbook (or molecule run) would carry on changing the fleet
    # underneath the checks that come after it.
    #
    # Its own session also means the terminal's SIGHUP no longer reaches it,
    # so while it runs, SIGTERM/SIGHUP to `quest` are turned into an exception
    # that takes the same kill-the-group path as a timeout or Ctrl-C.
    proc = subprocess.Popen(
        cmd, shell=True, cwd=workspace, env=_local_env(),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
        start_new_session=True,
    )
    with _signals_raise():
        try:
            out, err = proc.communicate(timeout=timeout)
        except BaseException:  # timeout, Ctrl-C, terminal closed, SIGTERM
            _kill_tree(proc)
            raise
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


class _Terminated(BaseException):
    """SIGTERM/SIGHUP arrived while a check's command was running."""

    def __init__(self, signum: int):
        super().__init__(signal.Signals(signum).name)
        self.signum = signum


@contextlib.contextmanager
def _signals_raise():
    """While active, SIGTERM/SIGHUP raise _Terminated; on the way out the
    signal is re-delivered under the old handler, so `quest` still dies of it."""
    if threading.current_thread() is not threading.main_thread():
        yield  # handlers can only be installed from the main thread
        return
    # a signal already ignored (quest run under nohup) stays ignored
    sigs = [s for s in (signal.SIGTERM, getattr(signal, "SIGHUP", None))
            if s and signal.getsignal(s) is not signal.SIG_IGN]

    def handler(signum, frame):
        raise _Terminated(signum)

    old = {s: signal.signal(s, handler) for s in sigs}
    try:
        yield
    except _Terminated as e:
        for s, h in old.items():
            signal.signal(s, h)
        old = {}
        os.kill(os.getpid(), e.signum)
        raise SystemExit(128 + e.signum)  # reached only if the old handler returned
    finally:
        for s, h in old.items():
            signal.signal(s, h)


def _kill_tree(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    # Drain with a deadline: a descendant that left the process group (setsid,
    # a daemonising tool, `ssh -f`) survives the kill and can hold our pipes
    # open forever, which would turn a timeout back into a hang.
    try:
        proc.communicate(timeout=5)
    except subprocess.TimeoutExpired:
        for pipe in (proc.stdout, proc.stderr):
            if pipe:
                pipe.close()
        proc.wait()


def _snip(text: str, limit: int = 400) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[:limit] + " …"


def _as_list(value) -> list:
    return value if isinstance(value, list) else [value]


def _hosts_for(check: dict, mission: Mission) -> list[str]:
    hosts = check.get("hosts") or [check["host"]]
    if hosts == ["all"] or "all" in hosts:
        return list(mission.hosts)
    return hosts


# ---------------------------------------------------------------- host state

def _per_host(check: dict, mission: Mission, fn) -> tuple[bool, str]:
    """Run fn(host) -> (ok, detail) on each addressed host; first failure wins."""
    details = []
    for host in _hosts_for(check, mission):
        ok, detail = fn(host)
        if not ok:
            return False, f"[{host}] {detail}"
        details.append(f"[{host}] ok")
    return True, "; ".join(details)


def _check_pkg(check: dict, mission: Mission) -> tuple[bool, str]:
    pkg = check["pkg"]

    def fn(host):
        proc = docker_env.docker_exec(
            host, f"dpkg-query -W -f '${{Status}}' {shlex.quote(pkg)}")
        if proc.returncode == 0 and "install ok installed" in proc.stdout:
            return True, ""
        return False, f"package {pkg!r} is not installed"
    return _per_host(check, mission, fn)


def _check_service(check: dict, mission: Mission, verb: str) -> tuple[bool, str]:
    svc = check["service"]
    want = "active" if verb == "is-active" else "enabled"

    def fn(host):
        proc = docker_env.docker_exec(host, f"systemctl {verb} {shlex.quote(svc)}")
        state = proc.stdout.strip() or proc.stderr.strip() or "unknown"
        if proc.returncode == 0:
            return True, ""
        return False, f"service {svc!r} is {state!r}, expected {want}"
    return _per_host(check, mission, fn)


def _check_user(check: dict, mission: Mission) -> tuple[bool, str]:
    user = check["user"]
    shell = check.get("shell")

    def fn(host):
        proc = docker_env.docker_exec(host, f"getent passwd {shlex.quote(user)}")
        if proc.returncode != 0:
            return False, f"user {user!r} does not exist"
        if shell and not proc.stdout.strip().endswith(shell):
            return False, (f"user {user!r} has shell "
                           f"{proc.stdout.strip().split(':')[-1]!r}, expected {shell!r}")
        return True, ""
    return _per_host(check, mission, fn)


def _check_user_in_group(check: dict, mission: Mission) -> tuple[bool, str]:
    user, group = check["user"], check["group"]

    def fn(host):
        proc = docker_env.docker_exec(host, f"id -nG {shlex.quote(user)}")
        if proc.returncode != 0:
            return False, f"user {user!r} does not exist"
        groups = proc.stdout.split()
        if group not in groups:
            return False, f"user {user!r} is in groups {groups}, missing {group!r}"
        return True, ""
    return _per_host(check, mission, fn)


def _check_file_exists(check: dict, mission: Mission, want_exists: bool) -> tuple[bool, str]:
    path = check["path"]

    def fn(host):
        # -L: a link to nowhere is still there, though -e says it isn't
        p = shlex.quote(path)
        proc = docker_env.docker_exec(
            host, f"test -e {p}" if want_exists else f"test -e {p} || test -L {p}")
        exists = proc.returncode == 0
        if exists == want_exists:
            return True, ""
        return False, (f"{path} does not exist" if want_exists
                       else f"{path} exists but should not")
    return _per_host(check, mission, fn)


def _read_remote(host: str, path: str) -> tuple[bool, str]:
    proc = docker_env.docker_exec(host, f"cat {shlex.quote(path)}")
    if proc.returncode != 0:
        return False, proc.stderr.strip()
    return True, proc.stdout


def _check_file_contains(check: dict, mission: Mission, want: bool) -> tuple[bool, str]:
    path = check["path"]
    patterns = check.get("patterns") or [check["pattern"]]

    def fn(host):
        ok, content = _read_remote(host, path)
        if not ok:
            return False, f"cannot read {path}: {content}"
        for pat in patterns:
            found = re.search(pat, content, re.MULTILINE)
            if want and not found:
                return False, f"{path} does not match /{pat}/ (got: {_snip(content, 200)!r})"
            if not want and found:
                return False, f"{path} matches /{pat}/ but must not"
        return True, ""
    return _per_host(check, mission, fn)


def _check_file_stat(check: dict, mission: Mission) -> tuple[bool, str]:
    path = check["path"]

    def fn(host):
        proc = docker_env.docker_exec(host, f"stat -c '%a %U %G' {shlex.quote(path)}")
        if proc.returncode != 0:
            return False, f"{path} does not exist"
        mode, owner, group = proc.stdout.split()
        if check.get("mode") and mode != str(check["mode"]):
            return False, f"{path} has mode {mode}, expected {check['mode']}"
        if check.get("owner") and owner != check["owner"]:
            return False, f"{path} is owned by {owner}, expected {check['owner']}"
        if check.get("group") and group != check["group"]:
            return False, f"{path} has group {group}, expected {check['group']}"
        return True, ""
    return _per_host(check, mission, fn)


def _check_port(check: dict, mission: Mission) -> tuple[bool, str]:
    port = int(check["port"])

    def fn(host):
        proc = docker_env.docker_exec(
            host, f"timeout 3 bash -c '</dev/tcp/127.0.0.1/{port}'")
        if proc.returncode == 0:
            return True, ""
        return False, f"nothing is listening on port {port}"
    return _per_host(check, mission, fn)


def _check_http(check: dict, mission: Mission) -> tuple[bool, str]:
    url = check.get("url", "http://127.0.0.1/")

    def fn(host):
        proc = docker_env.docker_exec(
            host, f"curl -s -m 5 -D /tmp/.quest-headers {shlex.quote(url)}")
        if proc.returncode != 0:
            return False, f"HTTP request to {url} failed (curl rc={proc.returncode})"
        body = proc.stdout
        hdrs = docker_env.docker_exec(host, "cat /tmp/.quest-headers").stdout
        if check.get("status") and f" {check['status']}" not in hdrs.splitlines()[0]:
            return False, f"{url} returned {hdrs.splitlines()[0].strip()!r}"
        if check.get("contains") and not re.search(check["contains"], body):
            return False, f"{url} body does not match /{check['contains']}/ (got: {_snip(body, 200)!r})"
        if check.get("header_regex") and not re.search(check["header_regex"], hdrs, re.M):
            return False, f"{url} headers do not match /{check['header_regex']}/"
        if check.get("header_not_regex") and re.search(check["header_not_regex"], hdrs, re.M):
            return False, f"{url} headers match /{check['header_not_regex']}/ but must not"
        return True, ""
    return _per_host(check, mission, fn)


def _check_expect(expect: dict, cmd: str, proc: subprocess.CompletedProcess) -> tuple[bool, str]:
    """Compare a finished command with its check's `expect:` block. Regexes are
    line-oriented (re.M, no re.S): `.` must not cross a newline, or a pattern
    about one host's PLAY RECAP line could be satisfied by another host's."""
    out = proc.stdout
    if "rc" in expect and proc.returncode != expect["rc"]:
        return False, (f"`{cmd}` exited {proc.returncode}, expected {expect['rc']}\n"
                       f"{_snip(proc.stdout + proc.stderr)}")
    for needle in _as_list(expect.get("stdout_contains") or []):
        if needle not in out:
            return False, f"output missing {needle!r} (got: {_snip(out)!r})"
    if expect.get("stdout_regex") and not re.search(expect["stdout_regex"], out, re.M):
        return False, f"output does not match /{expect['stdout_regex']}/ (got: {_snip(out)!r})"
    if expect.get("stdout_not_regex") and re.search(expect["stdout_not_regex"], out, re.M):
        return False, f"output matches /{expect['stdout_not_regex']}/ but must not"
    return True, ""


def _check_command(check: dict, mission: Mission) -> tuple[bool, str]:
    def fn(host):
        proc = docker_env.docker_exec(
            host, check["cmd"], timeout=check.get("timeout", 60),
            user=check.get("user", "root"))
        return _check_expect(check["expect"], check["cmd"], proc)
    return _per_host(check, mission, fn)


def _check_dynamic_file_contains(check: dict, mission: Mission) -> tuple[bool, str]:
    """Assert a file contains values computed live from the same host, e.g.
    'the report must contain the container's real hostname/CPU count'."""
    path = check["path"]

    def fn(host):
        ok, content = _read_remote(host, path)
        if not ok:
            return False, f"cannot read {path}: {content}"
        for pair in check["pairs"]:
            probe = docker_env.docker_exec(host, pair["shell"])
            if probe.returncode != 0:
                return False, f"probe {pair['shell']!r} failed: {_snip(probe.stderr, 100)}"
            live = probe.stdout.strip()
            if not live:
                return False, f"probe {pair['shell']!r} printed nothing"
            expected = pair["template"].replace("{out}", live)
            # whole numbers only: "cpus: 1" is not in "cpus: 16"
            whole = (("(?<!\\d)" if expected[0].isdigit() else "") + re.escape(expected)
                     + ("(?!\\d)" if expected[-1].isdigit() else ""))
            if not re.search(whole, content):
                return False, (f"{path} should contain {expected!r} "
                               f"(live value from this host), got: {_snip(content, 200)!r}")
        return True, ""
    return _per_host(check, mission, fn)


# ------------------------------------------------------------- control node

def _check_local_file_exists(check: dict, workspace: Path) -> tuple[bool, str]:
    matches = list(workspace.glob(check["path"]))
    if matches:
        return True, str(matches[0])
    return False, f"no file matching {check['path']!r} in {workspace}"


def _check_local_file_contains(check: dict, workspace: Path) -> tuple[bool, str]:
    matches = list(workspace.glob(check["path"]))
    if not matches:
        return False, f"no file matching {check['path']!r} in {workspace}"
    content = matches[0].read_text(errors="replace")
    for pat in check.get("patterns") or [check["pattern"]]:
        if not re.search(pat, content, re.MULTILINE):
            return False, f"{matches[0].name} does not match /{pat}/"
    return True, ""


def _check_local_command(check: dict, workspace: Path) -> tuple[bool, str]:
    proc = _local_run(check["cmd"], workspace, timeout=check.get("timeout", 300))
    return _check_expect(check.get("expect", {"rc": 0}), check["cmd"], proc)


def _check_workspace_scan_absent(check: dict, workspace: Path) -> tuple[bool, str]:
    """The pattern (e.g. a secret) must not appear in any plaintext file in the
    workspace. Vault-encrypted files and excluded globs are exempt."""
    pattern = re.compile(check["pattern"])
    excludes = check.get("exclude", [])
    offenders = []
    for path in workspace.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(workspace)
        if any(part in (".git", ".molecule", "__pycache__") for part in rel.parts):
            continue
        if any(rel.match(g) or str(rel).startswith(g.rstrip("*/")) for g in excludes):
            continue
        try:
            content = path.read_text()
        except (UnicodeDecodeError, PermissionError):
            continue
        if content.startswith("$ANSIBLE_VAULT"):
            continue  # encrypted — that's the point
        if pattern.search(content):
            offenders.append(str(rel))
    if offenders:
        return False, f"secret found in plaintext: {', '.join(offenders[:5])}"
    return True, ""


# ---------------------------------------------------------------- process

def _check_ansible_ping(check: dict, workspace: Path) -> tuple[bool, str]:
    pattern = check.get("pattern", "all")
    inv = f"-i {shlex.quote(check['inventory'])} " if check.get("inventory") else ""
    proc = _local_run(f"ansible {shlex.quote(pattern)} {inv}-m ping", workspace, timeout=180)
    out = proc.stdout + proc.stderr
    if proc.returncode != 0 or "UNREACHABLE" in out or "FAILED" in out:
        return False, f"ansible ping failed:\n{_snip(out, 600)}"
    # Matching no servers at all (a missing inventory file, say) exits 0 too.
    if '"ping": "pong"' not in out:
        return False, f"no server answered: nothing matches {pattern!r}\n{_snip(out, 600)}"
    return True, ""


_RECAP_RE = re.compile(r"^(\S+)\s*:\s*ok=\d+\s+changed=(\d+)", re.M)


def _run_playbook(check: dict, workspace: Path) -> tuple[subprocess.CompletedProcess, str]:
    inv = f"-i {shlex.quote(check['inventory'])} " if check.get("inventory") else ""
    extra = " ".join(check.get("extra_args", []))
    cmd = f"ansible-playbook {inv}{extra} {shlex.quote(check['playbook'])}".strip()
    proc = _local_run(cmd, workspace, timeout=check.get("timeout", 600))
    return proc, cmd


def _check_playbook_idempotent(check: dict, workspace: Path) -> tuple[bool, str]:
    if not (workspace / check["playbook"]).exists():
        return False, f"playbook {check['playbook']!r} not found in {workspace}"
    proc1, cmd = _run_playbook(check, workspace)
    if proc1.returncode != 0:
        return False, f"first run of `{cmd}` failed:\n{_snip(proc1.stdout + proc1.stderr, 600)}"
    proc2, _ = _run_playbook(check, workspace)
    if proc2.returncode != 0:
        return False, f"second run of `{cmd}` failed:\n{_snip(proc2.stdout + proc2.stderr, 600)}"
    recap = _RECAP_RE.findall(proc2.stdout)
    if not recap:
        return False, f"could not find a PLAY RECAP in the output of `{cmd}`"
    dirty = [(h, c) for h, c in recap if int(c) != 0]
    if dirty:
        report = ", ".join(f"{h} changed={c}" for h, c in dirty)
        return False, (f"second run still reports changes ({report}) — "
                       f"a truly idempotent playbook changes nothing on a converged system")
    return True, f"second run: changed=0 on {len(recap)} host(s)"


# ---------------------------------------------------------------- dispatcher

# One handler per entry in missions.CHECK_REQUIRED (a unit test holds the two
# tables together). Host checks take the mission, control-node checks the
# workspace; the lambdas give them one calling convention.
_HANDLERS = {
    "pkg": lambda c, m, w: _check_pkg(c, m),
    "service_active": lambda c, m, w: _check_service(c, m, "is-active"),
    "service_enabled": lambda c, m, w: _check_service(c, m, "is-enabled"),
    "user": lambda c, m, w: _check_user(c, m),
    "user_in_group": lambda c, m, w: _check_user_in_group(c, m),
    "file_exists": lambda c, m, w: _check_file_exists(c, m, True),
    "file_absent": lambda c, m, w: _check_file_exists(c, m, False),
    "file_contains": lambda c, m, w: _check_file_contains(c, m, True),
    "file_not_contains": lambda c, m, w: _check_file_contains(c, m, False),
    "file_stat": lambda c, m, w: _check_file_stat(c, m),
    "port": lambda c, m, w: _check_port(c, m),
    "http": lambda c, m, w: _check_http(c, m),
    "command": lambda c, m, w: _check_command(c, m),
    "dynamic_file_contains": lambda c, m, w: _check_dynamic_file_contains(c, m),
    "local_file_exists": lambda c, m, w: _check_local_file_exists(c, w),
    "local_file_contains": lambda c, m, w: _check_local_file_contains(c, w),
    "local_command": lambda c, m, w: _check_local_command(c, w),
    "workspace_scan_absent": lambda c, m, w: _check_workspace_scan_absent(c, w),
    "ansible_ping": lambda c, m, w: _check_ansible_ping(c, w),
    "playbook_idempotent": lambda c, m, w: _check_playbook_idempotent(c, w),
}


def run_check(check: dict, mission: Mission, workspace: Path) -> CheckResult:
    ctype = check["type"]
    try:
        handler = _HANDLERS.get(ctype)
        if handler is None:  # unreachable: schema validation rejects unknown types
            ok, detail = False, f"unknown check type {ctype!r}"
        else:
            ok, detail = handler(check, mission, workspace)
    except subprocess.TimeoutExpired as e:
        ok, detail = False, f"check timed out after {e.timeout:.0f}s"
    except docker_env.DockerTimeout as e:
        ok, detail = False, f"check timed out ({e})"
    except docker_env.DockerError as e:
        ok, detail = False, str(e)
    except Exception as e:  # a broken check must fail loudly, not crash the game
        ok, detail = False, f"validator error: {e}"
    return CheckResult(
        id=check["id"], desc=check["desc"], passed=ok,
        fail_msg=check["fail"], detail=detail,
    )


def run_all(mission: Mission, workspace: Path, on_result=None,
            on_start=None) -> list[CheckResult]:
    results = []
    for check in mission.checks:
        if on_start:
            on_start(check)
        result = run_check(check, mission, workspace)
        results.append(result)
        if on_result:
            on_result(result)
    return results
