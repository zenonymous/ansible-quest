"""Engine unit tests: state machine, compose generation, check runners.

Everything here runs without Docker — docker-dependent paths are exercised
by tests/e2e.sh on a machine with Docker.
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from ansible_quest import checks, config, docker_env, missions  # noqa: E402
from ansible_quest.state import State  # noqa: E402


@pytest.fixture(autouse=True)
def quest_home(tmp_path, monkeypatch):
    monkeypatch.setenv("QUEST_HOME", str(tmp_path / "qhome"))
    monkeypatch.setenv("QUEST_WORKSPACE", str(tmp_path / "ws"))
    (tmp_path / "ws").mkdir()
    return tmp_path


# ---------------------------------------------------------------- state

def test_state_roundtrip():
    s = State.load()
    assert s.current is None
    s.current = "act1-01"
    s.reveal_hint("act1-01")
    s.reveal_hint("act1-01")
    s.mark_complete("act1-01")
    s.save()

    s2 = State.load()
    assert s2.current == "act1-01"
    assert s2.is_complete("act1-01")
    assert s2.completed["act1-01"]["hints_used"] == 2
    assert s2.hints_revealed("act1-01") == 2


def test_state_survives_missing_file():
    s = State.load()
    assert s.completed == {} and s.hints == {}


def test_mission_progression():
    ms = missions.load_all()
    first = ms[0]
    nxt = missions.next_after(ms, first.id)
    assert nxt.id == "act1-02"
    assert missions.next_after(ms, ms[-1].id) is None
    assert missions.by_id(ms, "act3-04").title == "Don't Restart It Twice"


# ---------------------------------------------------------------- compose

def test_compose_spec_shape():
    spec = docker_env.compose_spec(["web01", "lb01"])
    svc = spec["services"]["web01"]
    assert svc["container_name"] == "quest-web01"
    assert "127.0.0.1:2201:22" in svc["ports"]
    assert "127.0.0.1:8081:80" in svc["ports"]
    assert svc["labels"]["quest.host"] == "web01"
    assert "web" in svc["labels"]["quest.groups"]
    assert svc["privileged"] is True
    lb = spec["services"]["lb01"]
    assert "127.0.0.1:2251:22" in lb["ports"]
    assert spec["networks"]["quest_net"]["name"] == "quest_net"


def test_write_compose_creates_file():
    path = docker_env.write_compose(["db01"])
    assert path.exists()
    assert "quest-db01" in path.read_text()


def test_stable_ports_across_registry():
    reg = config.host_registry()
    ports = [v["ssh_port"] for v in reg.values()]
    assert len(ports) == len(set(ports)), "ssh ports must be unique"
    https = [v["http_port"] for v in reg.values() if "http_port" in v]
    assert len(https) == len(set(https)), "http ports must be unique"


# ---------------------------------------------------------------- checks

def _mission_stub():
    ms = missions.load_all()
    return ms[0]


def test_local_file_checks(tmp_path, monkeypatch):
    ws = tmp_path / "ws2"
    ws.mkdir()
    (ws / "inventory.ini").write_text("[web]\nweb01 ansible_port=2201\n")

    ok, _ = checks._check_local_file_exists({"path": "inventory.ini"}, ws)
    assert ok
    ok, detail = checks._check_local_file_exists({"path": "nope.yml"}, ws)
    assert not ok and "nope.yml" in detail

    ok, _ = checks._check_local_file_contains(
        {"path": "inventory.ini", "pattern": r"ansible_port=2201"}, ws)
    assert ok
    ok, _ = checks._check_local_file_contains(
        {"path": "inventory.ini", "pattern": r"ansible_user"}, ws)
    assert not ok


def test_local_command_check(tmp_path):
    ws = tmp_path / "ws3"
    ws.mkdir()
    ok, _ = checks._check_local_command(
        {"cmd": "echo hello world", "expect": {"rc": 0, "stdout_contains": ["hello", "world"]}}, ws)
    assert ok
    ok, detail = checks._check_local_command(
        {"cmd": "echo hello", "expect": {"rc": 0, "stdout_contains": "goodbye"}}, ws)
    assert not ok and "goodbye" in detail
    ok, _ = checks._check_local_command(
        {"cmd": "exit 3", "expect": {"rc": 0}}, ws)
    assert not ok
    ok, _ = checks._check_local_command(
        {"cmd": "echo changed=0", "expect": {"rc": 0, "stdout_not_regex": "changed=[1-9]"}}, ws)
    assert ok


def test_workspace_scan_absent(tmp_path):
    ws = tmp_path / "ws4"
    (ws / "group_vars" / "db").mkdir(parents=True)
    (ws / "group_vars" / "db" / "vault.yml").write_text(
        "$ANSIBLE_VAULT;1.1;AES256\n61626364…ciphertext-that-mentions-nothing\n")
    (ws / "notes.md").write_text("remember to rotate stuff\n")

    ok, _ = checks._check_workspace_scan_absent({"pattern": "hunter2-nimbus-9000"}, ws)
    assert ok, "vault ciphertext and clean files must pass"

    (ws / "oops.yml").write_text("password: hunter2-nimbus-9000\n")
    ok, detail = checks._check_workspace_scan_absent({"pattern": "hunter2-nimbus-9000"}, ws)
    assert not ok and "oops.yml" in detail

    ok, _ = checks._check_workspace_scan_absent(
        {"pattern": "hunter2-nimbus-9000", "exclude": ["oops.yml"]}, ws)
    assert ok, "excluded globs are exempt"


def test_run_check_never_raises(tmp_path, monkeypatch):
    """A broken check definition fails the check, not the game."""
    m = _mission_stub()
    result = checks.run_check(
        {"id": "x", "desc": "d", "type": "local_command", "cmd": "true",
         "expect": {"rc": 0}, "fail": "f"},
        m, tmp_path)
    assert result.passed
    # Point the container name at one that cannot exist, so the unreachable-host
    # path is exercised whether or not Docker is installed and a fleet is up.
    # (Keyed off the real prefix, this test failed against a live web01.)
    monkeypatch.setattr(config, "CONTAINER_PREFIX", "quest-absent-")
    result = checks.run_check(
        {"id": "x", "desc": "d", "type": "pkg", "host": "web01", "pkg": "nginx",
         "fail": "f"},
        m, tmp_path)  # no such container -> must fail gracefully
    assert not result.passed
    assert result.detail  # says WHY


def test_idempotence_parser_flags_changes(tmp_path, monkeypatch):
    ws = tmp_path / "ws5"
    ws.mkdir()
    (ws / "play.yml").write_text("---\n")
    fake_out = """
PLAY RECAP ****
web01 : ok=2    changed=1    unreachable=0    failed=0
"""

    class FakeProc:
        returncode = 0
        stdout = fake_out
        stderr = ""

    monkeypatch.setattr(checks, "_run_playbook", lambda c, w: (FakeProc(), "cmd"))
    ok, detail = checks._check_playbook_idempotent({"playbook": "play.yml"}, ws)
    assert not ok and "changed=1" in detail


def test_autoplay_commands_are_strings():
    for m in missions.load_all():
        for cmd in m.autoplay.get("commands", []):
            assert isinstance(cmd, str), f"{m.id}: autoplay command not a string"
        for path, content in m.autoplay.get("files", {}).items():
            assert isinstance(content, str) and content.strip(), f"{m.id}: {path}"


def test_local_command_timeout_kills_the_whole_tree(tmp_path):
    """A timed-out check must not leave its children running against the fleet."""
    import time
    marker = tmp_path / "survivor"
    t0 = time.time()
    result = checks.run_check(
        {"id": "x", "desc": "d", "type": "local_command", "fail": "f", "timeout": 1,
         "cmd": f"(sleep 3; touch {marker}) & sleep 30", "expect": {"rc": 0}},
        _mission_stub(), tmp_path)
    assert not result.passed and "timed out" in result.detail
    assert time.time() - t0 < 10
    time.sleep(3.5)
    assert not marker.exists(), "background child outlived the timeout"


# ---------------------------------------------------------------- cli

def _quest(monkeypatch, capsys, *argv):
    from ansible_quest import cli
    monkeypatch.setattr(sys, "argv", ["quest", *argv])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    return exc.value.code, capsys.readouterr().out


def test_solution_unknown_mission_is_an_error_not_a_traceback(monkeypatch, capsys):
    s = State.load()
    s.current = "act1-02"
    s.mark_complete("act1-01")
    s.save()
    code, out = _quest(monkeypatch, capsys, "solution", "act99-01")
    assert code == 1 and "act99-01" in out


def test_corrupt_state_is_an_error_not_a_traceback(monkeypatch, capsys):
    path = config.state_file()
    path.parent.mkdir(parents=True)
    path.write_text("{ not json")
    code, out = _quest(monkeypatch, capsys, "status")
    assert code == 2 and "state.json" in out.replace("\n", "")


def test_stale_current_mission_is_an_error_not_a_traceback(monkeypatch, capsys):
    s = State.load()
    s.current = "act1-99"
    s.save()
    code, out = _quest(monkeypatch, capsys, "brief")
    assert code == 2 and "act1-99" in out


def test_every_check_type_has_exactly_one_handler():
    assert set(checks._HANDLERS) == missions.CHECK_TYPES == set(missions.CHECK_REQUIRED)


def test_fleet_is_labelled_with_its_owner():
    """Autoplay tells a learner's live fleet from its own by this label."""
    labels = docker_env.compose_spec(["web01"])["services"]["web01"]["labels"]
    assert labels["quest.home"] == str(config.quest_home())


# ---------------------------------------------------------------- autoplay

def _autoplay(tmp_path, monkeypatch):
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "autoplay", Path(__file__).parent / "autoplay.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "SNAPSHOTS", tmp_path / "snapshots")
    return mod


def _run_tree(root: Path) -> Path:
    (root / "home" / ".ansible-quest" / "keys").mkdir(parents=True)
    (root / "home" / ".ansible" / "cp").mkdir(parents=True)
    (root / "nimbus").mkdir()
    return root


def test_snapshot_roundtrip_carries_side_effects_and_follows_the_move(tmp_path, monkeypatch):
    ap = _autoplay(tmp_path, monkeypatch)
    ms = missions.load_all()
    old = _run_tree(tmp_path / "run1")
    script = old / "nimbus" / "inventory.py"
    script.write_text("#!/usr/bin/env python3\n")
    script.chmod(0o755)                                       # a command's side effect
    (old / "nimbus" / "ansible.cfg").write_text(f"roles_path = {old}/nimbus/roles\n")
    (old / "home" / ".ansible-quest" / "keys" / "id_ed25519").write_text("run1 key")
    ap.save_snapshot(ms, ms[2], old)

    new = _run_tree(tmp_path / "run2")
    assert ap.restore_snapshot(ms, ms[2], new)
    assert (new / "nimbus" / "inventory.py").stat().st_mode & 0o111
    assert (new / "nimbus" / "ansible.cfg").read_text() == f"roles_path = {new}/nimbus/roles\n"
    assert not (new / "home" / ".ansible-quest" / "keys" / "id_ed25519").exists(), \
        "a snapshot must not carry another run's SSH key"


def test_snapshot_is_refused_when_missing_or_stale(tmp_path, monkeypatch):
    ap = _autoplay(tmp_path, monkeypatch)
    ms = missions.load_all()
    new = _run_tree(tmp_path / "run2")
    assert not ap.restore_snapshot(ms, ms[2], new)            # never taken
    ap.save_snapshot(ms, ms[2], _run_tree(tmp_path / "run1"))
    (ap.SNAPSHOTS / ms[2].id / "key").write_text("built from older mission files")
    assert not ap.restore_snapshot(ms, ms[2], new)
