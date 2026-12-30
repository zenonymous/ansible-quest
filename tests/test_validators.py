"""What each validator accepts and rejects. No Docker and no Ansible needed.

"Server" commands run on this machine, through the same shell wrapper a
container would get, against real files and a real web server. Only what this
machine can't stand in for (dpkg, systemd, Ansible itself) is canned.
"""

import http.server
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from ansible_quest import checks, docker_env, missions  # noqa: E402

FLEET = SimpleNamespace(hosts=["web01", "web02"])


@pytest.fixture
def server(monkeypatch):
    """docker_exec runs its command right here. Returns the hosts asked."""
    asked = []

    def fake_run(cmd, timeout=180, check=True):
        if "inspect" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "true\n", "")
        asked.append(cmd[cmd.index("bash") - 1].removeprefix("quest-"))
        return subprocess.run(cmd[cmd.index("bash"):], capture_output=True, text=True,
                              timeout=timeout, start_new_session=True)
    monkeypatch.setattr(docker_env, "_run", fake_run)
    return asked


def canned(monkeypatch, **answers):
    """docker_exec answers per host with (exit code, stdout); records commands."""
    seen = []

    def fake(host, cmd, timeout=60, user="root"):
        seen.append((host, cmd, timeout, user))
        rc, out = answers.get(host, answers.get("any", (1, "")))
        return subprocess.CompletedProcess(cmd, rc, out, "")
    monkeypatch.setattr(docker_env, "docker_exec", fake)
    return seen


def run(ctype, workspace=Path("/nonexistent"), **keys):
    check = {"id": "x", "desc": "d", "fail": "f", "type": ctype, **keys}
    if ctype in missions.HOST_CHECKS and "hosts" not in keys:
        check.setdefault("host", "web01")
    missions._validate_assertions(check, "test")     # only test checks a mission could have
    return checks.run_check(check, FLEET, workspace)


# ---------------------------------------------------------------- which servers

def test_all_means_every_server_of_the_mission(server, tmp_path):
    f = tmp_path / "f"
    f.touch()
    assert run("file_exists", path=str(f), hosts=["all"]).passed
    assert server == ["web01", "web02"]


def test_one_bad_server_fails_the_check_and_is_named(monkeypatch):
    canned(monkeypatch, web01=(0, "install ok installed"), web02=(1, ""))
    r = run("pkg", pkg="nginx", hosts=["all"])
    assert not r.passed and "[web02]" in r.detail and "web01" not in r.detail


_HOST_CHECKS = [(m, c) for m in missions.load_all() for c in m.checks
                if c["type"] in missions.HOST_CHECKS]


@pytest.mark.parametrize("m, c", [
    pytest.param(m, c, id=f"{m.id}:{c['id']}") for m, c in _HOST_CHECKS])
def test_no_check_passes_when_its_server_is_gone(monkeypatch, m, c):
    monkeypatch.setattr(docker_env, "_run", lambda cmd, **k: subprocess.CompletedProcess(
        cmd, 1, "", "Error response from daemon: No such container: quest-web01"))
    r = checks.run_check(c, m, Path("/nonexistent"))
    assert not r.passed and "is not running" in r.detail


# ---------------------------------------------------------------- server state

def test_pkg(monkeypatch):
    canned(monkeypatch, any=(0, "install ok installed"))
    assert run("pkg", pkg="nginx").passed
    # removed but not purged: dpkg still knows it, and exits 0
    canned(monkeypatch, any=(0, "deinstall ok config-files"))
    assert not run("pkg", pkg="nginx").passed


@pytest.mark.parametrize("ctype, good, bad", [
    ("service_active", "active", "failed"), ("service_enabled", "enabled", "disabled")])
def test_service(monkeypatch, ctype, good, bad):
    canned(monkeypatch, any=(0, good + "\n"))
    assert run(ctype, service="nginx").passed
    canned(monkeypatch, any=(3, bad + "\n"))
    r = run(ctype, service="nginx")
    assert not r.passed and bad in r.detail and good in r.detail


def test_user_and_shell(server):
    shell = subprocess.run(["getent", "passwd", "root"], capture_output=True,
                           text=True).stdout.strip().split(":")[-1]
    assert run("user", user="root").passed
    assert run("user", user="root", shell=shell).passed
    assert not run("user", user="root", shell="/usr/sbin/nologin").passed
    assert "does not exist" in run("user", user="no-such-user").detail


def test_user_in_group_wants_the_whole_name(monkeypatch):
    canned(monkeypatch, any=(0, "deploy sudoers www-data\n"))
    assert run("user_in_group", user="deploy", group="www-data").passed
    assert not run("user_in_group", user="deploy", group="sudo").passed


def test_file_exists_and_absent(server, tmp_path):
    there, gone = tmp_path / "with space.conf", tmp_path / "gone"
    there.touch()
    assert run("file_exists", path=str(there)).passed
    assert not run("file_exists", path=str(gone)).passed
    assert run("file_absent", path=str(gone)).passed
    assert not run("file_absent", path=str(there)).passed


def test_dangling_link_is_not_absent(server, tmp_path):
    link = tmp_path / "99-gerald.conf"
    link.symlink_to(tmp_path / "gone")
    assert not run("file_absent", path=str(link)).passed


def test_file_contains(server, tmp_path):
    f = tmp_path / "sshd.conf"
    f.write_text("Port 22\nPermitRootLogin no\n")
    assert run("file_contains", path=str(f), pattern="^PermitRootLogin no$").passed
    assert run("file_contains", path=str(f), patterns=["^Port", "no$"]).passed
    r = run("file_contains", path=str(f), patterns=["^Port", "^Banner"])
    assert not r.passed and "/^Banner/" in r.detail


def test_file_not_contains(server, tmp_path):
    f = tmp_path / "f"
    f.write_text("a\nb\n")
    assert run("file_not_contains", path=str(f), pattern="^c$").passed
    assert not run("file_not_contains", path=str(f), patterns=["^c$", "^b$"]).passed
    # nothing was shown to be clean if the file can't be read
    assert not run("file_not_contains", path=str(tmp_path / "gone"), pattern="x").passed


def test_file_stat(server, tmp_path):
    f = tmp_path / "secret"
    f.touch()
    f.chmod(0o640)
    owner, group = f.owner(), f.group()
    assert run("file_stat", path=str(f), mode="640", owner=owner, group=group).passed
    for wrong in ({"mode": "600"}, {"owner": "nobody"}, {"group": "nogroup"}):
        assert not run("file_stat", path=str(f), **wrong).passed
    assert "does not exist" in run("file_stat", path=str(tmp_path / "no"), mode="640").detail


def test_command_passes_on_its_settings(monkeypatch):
    seen = canned(monkeypatch, any=(0, "ok\n"))
    assert run("command", cmd="id", user="deploy", timeout=7, expect={"rc": 0}).passed
    assert seen == [("web01", "id", 7, "deploy")]
    run("command", cmd="id", expect={"rc": 0})
    assert seen[-1][2:] == (60, "root")


def test_dynamic_file_contains(server, tmp_path):
    f = tmp_path / "facts"
    f.write_text("accounts=41\n")
    pair = {"shell": "echo 41", "template": "accounts={out}"}
    assert run("dynamic_file_contains", path=str(f), pairs=[pair]).passed
    r = run("dynamic_file_contains", path=str(f), pairs=[pair, {**pair, "shell": "echo 7"}])
    assert not r.passed and "accounts=7" in r.detail
    r = run("dynamic_file_contains", path=str(f), pairs=[{**pair, "shell": "exit 3"}])
    assert not r.passed and "probe" in r.detail


def test_dynamic_value_must_match_completely(server, tmp_path):
    f = tmp_path / "facts"
    f.write_text("cpus: 16\nkeepalive 250;\nYou reached web01.\n41 users\n")

    def finds(shell, template):
        return run("dynamic_file_contains", path=str(f),
                   pairs=[{"shell": shell, "template": template}]).passed
    assert finds("echo 16", "cpus: {out}") and not finds("echo 1", "cpus: {out}")
    assert finds("echo 41", "{out} users") and not finds("echo 1", "{out} users")
    assert finds("echo 250", "keepalive {out};") and finds("echo web01", "You reached {out}")
    assert not finds("true", "cpus: {out}"), "a probe that prints nothing proves nothing"


@pytest.fixture
def web():
    class Handler(http.server.BaseHTTPRequestHandler):
        server_version, sys_version = "nginx", ""

        def do_GET(self):
            # 200 bytes, so a 404 has a "200" in its Content-Length
            body = b"back soon\n".ljust(200)
            self.send_response(200 if self.path == "/" else 404)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass
    httpd = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_port
    httpd.shutdown()
    httpd.server_close()


def test_port(server, web):
    assert run("port", port=web).passed
    assert not run("port", port=1).passed


def test_http(server, web):
    url = f"http://127.0.0.1:{web}/"
    assert run("http", url=url, status=200, contains="back soon").passed
    # curl's header lines end in \r\n; act 3's pattern must still reach the end
    assert run("http", url=url, header_regex=r"(?i)^server:\s*nginx\s*$",
               header_not_regex=r"(?i)^server:\s*nginx/\d").passed
    assert "404" in run("http", url=url + "x", status=200).detail
    for wrong in ({"contains": "welcome"}, {"header_regex": "^X-Nimbus"},
                  {"header_not_regex": "(?i)^server:"}):
        assert not run("http", url=url, **wrong).passed
    assert "failed" in run("http", url="http://127.0.0.1:1/", status=200).detail


# ---------------------------------------------------------------- workspace

def test_local_file_accepts_any_name_the_pattern_allows(tmp_path):
    (tmp_path / "group_vars").mkdir()
    (tmp_path / "group_vars" / "web.yaml").write_text("a: 1\nb: 2\n")
    assert run("local_file_exists", tmp_path, path="group_vars/web.y*ml").passed
    assert run("local_file_contains", tmp_path, path="group_vars/web.y*ml",
               patterns=["^a:", "^b: 2$"]).passed
    assert not run("local_file_contains", tmp_path, path="group_vars/web.y*ml",
                   patterns=["^a:", "^c:"]).passed
    assert not run("local_file_exists", tmp_path, path="group_vars/db.yml").passed


# ---------------------------------------------------------------- Ansible

@pytest.fixture
def ansible(tmp_path, monkeypatch):
    """Stand-ins for ansible / ansible-playbook. script(name, body) installs one;
    calls() lists the command lines they were run with."""
    bin_dir, log = tmp_path / "bin", tmp_path / "calls"
    bin_dir.mkdir()
    monkeypatch.setattr(checks, "_venv_bin", lambda: bin_dir)

    def script(name, body):
        p = bin_dir / name
        p.write_text(f'#!/bin/bash\necho "{name} $*" >> {log}\n{body}\n')
        p.chmod(0o755)
    return SimpleNamespace(script=script, calls=lambda: log.read_text().splitlines()
                           if log.exists() else [])


PONG = """cat <<'EOF'
web01 | SUCCESS => {
    "changed": false,
    "ping": "pong"
}
EOF"""


def test_ping(ansible, tmp_path):
    ansible.script("ansible", PONG)
    assert run("ansible_ping", tmp_path, pattern="web*", inventory="my hosts.ini").passed
    assert ansible.calls() == ["ansible web* -i my hosts.ini -m ping"]
    ansible.script("ansible", PONG + "\necho 'web02 | UNREACHABLE! => {}'; exit 4")
    assert not run("ansible_ping", tmp_path).passed


def test_ping_with_results_shown_as_yaml(ansible, tmp_path):
    """`callback_result_format = yaml` in ansible.cfg; output of ansible-core 2.22."""
    ansible.script("ansible", f"[ \"$ANSIBLE_CALLBACK_RESULT_FORMAT\" = json ] && {PONG}\n"
                              "[ $? = 0 ] || printf 'web01 | SUCCESS => \\n"
                              "    changed: false\\n    ping: pong\\n'")
    assert run("ansible_ping", tmp_path).passed


RECAP = "web01 : ok=3 changed={} unreachable=0 failed=0\nweb02 : ok=3 changed={} unreachable=0"


def _playbook(ansible, tmp_path, first, second):
    (tmp_path / "site.yml").touch()
    ansible.script("ansible-playbook", f"if [ -e {tmp_path}/ran ]; then\n{second}\nelse\n"
                                       f"touch {tmp_path}/ran\n{first}\nfi")


def _recap(*changed):
    return f"printf '{RECAP.format(*changed)}\\n'"


def test_idempotent_playbook(ansible, tmp_path):
    _playbook(ansible, tmp_path, _recap(3, 1), _recap(0, 0))
    r = run("playbook_idempotent", tmp_path, playbook="site.yml", inventory="inv.ini",
            extra_args=["--limit", "web"])
    assert r.passed and "2 host" in r.detail
    assert ansible.calls() == ["ansible-playbook -i inv.ini --limit web site.yml"] * 2


@pytest.mark.parametrize("first, second, complaint", [
    (_recap(3, 1), _recap(0, 1), "web02 changed=1"),
    ("echo boom; exit 2", _recap(0, 0), "first run"),
    (_recap(1, 1), "echo boom; exit 2", "second run"),
    (_recap(1, 1), "echo 'skipping: no hosts matched'", "RECAP"),
])
def test_playbook_that_is_not_idempotent(ansible, tmp_path, first, second, complaint):
    _playbook(ansible, tmp_path, first, second)
    r = run("playbook_idempotent", tmp_path, playbook="site.yml")
    assert not r.passed and complaint in r.detail


def test_missing_playbook_is_named_and_never_run(ansible, tmp_path):
    r = run("playbook_idempotent", tmp_path, playbook="site.yml")
    assert not r.passed and "site.yml" in r.detail and not ansible.calls()
