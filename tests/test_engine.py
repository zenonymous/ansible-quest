"""Engine unit tests: state machine, compose generation, check runners.

Everything here runs without Docker — docker-dependent paths are exercised
by tests/e2e.sh on a machine with Docker.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from ansible_quest import checks, config, docker_env, missions  # noqa: E402
from ansible_quest.state import State  # noqa: E402


REAL_IMAGE_OUTDATED = docker_env.image_outdated


@pytest.fixture(autouse=True)
def quest_home(tmp_path, monkeypatch):
    monkeypatch.setenv("QUEST_HOME", str(tmp_path / "qhome"))
    monkeypatch.setenv("QUEST_WORKSPACE", str(tmp_path / "ws"))
    (tmp_path / "ws").mkdir()
    # asked before every provision; the tests of the real one fake `_run` instead
    monkeypatch.setattr(docker_env, "image_outdated", lambda: False)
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
    nxt = missions.next_unplayed(ms, {first.id}, after=first.id)
    assert nxt.id == "act1-02"
    everything = {m.id for m in ms}
    assert missions.next_unplayed(ms, everything, after=ms[-1].id) is None
    assert missions.by_id(ms, "act3-04").title == "Don't Restart It Twice"


# ---------------------------------------------------------------- updating the game

def test_published_missions_keep_their_place():
    """Progress is stored by mission id, so an id that vanishes or moves to
    another mission strands or misplaces everyone who already played it."""
    published = (Path(__file__).parent / "published_missions.txt").read_text().split()
    actual = [f"{m.id}={m.path.stem}" for m in missions.load_all()]
    gone = sorted(set(published) - set(actual))
    assert not gone, f"published missions renamed, renumbered or removed: {gone}"
    new = sorted(set(actual) - set(published))
    assert not new, f"append these to tests/published_missions.txt: {new}"


def _finished_except(*ids) -> State:
    s = State.load()
    for m in missions.load_all():
        if m.id not in ids:
            s.mark_complete(m.id)
    return s


def test_missions_added_later_are_reached():
    from ansible_quest import cli
    ms = missions.load_all()
    s = _finished_except("act5-05", "act12-06")    # finished before these existed
    assert cli._current(s, ms).id == s.current == "act5-05"
    s.mark_complete("act5-05")
    assert missions.next_unplayed(ms, s.completed, after="act5-05").id == "act12-06"
    # mid-campaign: carry on forward first, go back for the gap at the end
    s = _finished_except("act5-05", "act12-05", "act12-06")
    assert missions.next_unplayed(ms, s.completed, after="act12-04").id == "act12-05"
    s = _finished_except("act5-05")
    assert missions.next_unplayed(ms, s.completed, after="act12-06").id == "act5-05"
    # really finished, and never started
    assert cli._current(_finished_except(), ms) is None
    assert cli._current(State.load(), ms) is None


def test_outdated_fleet_is_reported_not_graded_or_wiped(monkeypatch, capsys):
    from ansible_quest import cli
    m = missions.by_id(missions.load_all(), "act5-05")
    monkeypatch.setattr(docker_env, "provision", lambda *a, **k: None)
    s = _env_state(m.id)
    cli._provision(m, s)
    _fake_docker_ps(monkeypatch, [f"{h}\trunning\t{config.quest_home()}" for h in m.hosts])
    monkeypatch.setattr(cli, "_provision", lambda *a: pytest.fail("wiped the player's work"))
    m.checks[0]["fail"], m.briefing = "reworded", "reworded"
    cli._ensure_env(m, State.load())               # text changes need no rebuild
    m.setup.append({"host": m.hosts[0], "cmd": "touch /new"})
    with pytest.raises(SystemExit):
        cli._ensure_env(m, State.load())
    assert "quest reset" in capsys.readouterr().out
    s = State.load()
    s.env_fingerprint = None                       # fleet built by 0.1.x
    cli._ensure_env(m, s)


def test_progress_from_a_newer_release_is_left_alone(monkeypatch, capsys):
    path = config.state_file()
    path.parent.mkdir(parents=True)
    body = json.dumps({"version": 99, "current": "act1-02", "precious": 1})
    path.write_text(body)
    code, out = _quest(monkeypatch, capsys, "hint")
    assert code == 2 and "newer version" in out.replace("\n", " ")
    assert path.read_text() == body


def test_progress_from_0_1_loads():
    path = config.state_file()
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({
        "version": 1, "current": "act1-02", "completed": {"act1-01": {"passed_at": 1.0, "hints_used": 2}},
        "hints": {"act1-01": 2}, "env_mission": "act1-02", "workspace": "/w", "started_at": 1.0}))
    s = State.load()
    assert (s.current, s.env_mission, s.env_fingerprint) == ("act1-02", "act1-02", None)
    assert s.completed["act1-01"]["hints_used"] == 2 and s.workspace == "/w"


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


def test_local_command_timeout_does_not_hang_on_an_escaped_daemon(tmp_path):
    """A child that setsid's out of the group survives the kill and keeps the
    output pipes open; the timeout must still return."""
    import time
    t0 = time.time()
    result = checks.run_check(
        {"id": "x", "desc": "d", "type": "local_command", "fail": "f", "timeout": 1,
         "cmd": "setsid sleep 30 & sleep 30", "expect": {"rc": 0}},
        _mission_stub(), tmp_path)
    assert not result.passed and "timed out" in result.detail
    assert time.time() - t0 < 15


def test_sigterm_during_a_check_kills_its_tree(tmp_path):
    """The command runs in its own session, out of reach of the terminal's
    SIGHUP — so quest must take the tree down itself when it is terminated."""
    import signal
    import subprocess
    import textwrap
    import time
    marker = tmp_path / "survivor"
    started = tmp_path / "started"
    driver = tmp_path / "driver.py"
    driver.write_text(textwrap.dedent(f"""
        import sys
        sys.path.insert(0, {str(Path(__file__).parent.parent / "src")!r})
        from pathlib import Path
        from ansible_quest import checks
        checks._local_run("touch {started}; (sleep 3; touch {marker}) & sleep 30",
                          Path({str(tmp_path)!r}), timeout=60)
    """))
    proc = subprocess.Popen([sys.executable, str(driver)])
    deadline = time.time() + 10
    while not started.exists() and time.time() < deadline:
        time.sleep(0.05)
    assert started.exists()
    proc.send_signal(signal.SIGTERM)
    assert proc.wait(timeout=10) == -signal.SIGTERM, "quest must still die of the signal"
    time.sleep(3.5)
    assert not marker.exists(), "check's child outlived quest being terminated"


# ---------------------------------------------------------------- fleet ownership

def _fake_docker_ps(monkeypatch, lines: list[str], rc: int = 0):
    import subprocess

    def fake_run(cmd, timeout=180, check=True):
        if check and rc:
            raise docker_env.DockerError("command failed: permission denied")
        # answer in as many columns as the caller's --format asks for
        width = cmd[cmd.index("--format") + 1].count("\t") + 1
        out = "\n".join("\t".join(line.split("\t")[:width]) for line in lines)
        return subprocess.CompletedProcess(cmd, rc, out + "\n", "")
    monkeypatch.setattr(docker_env, "_run", fake_run)


def test_running_fleet_reports_owners_and_unlabelled_containers(monkeypatch):
    _fake_docker_ps(monkeypatch, ["web01\trunning\t/a", "web02\trunning\t",
                                  "db01\texited\t/a"])
    assert docker_env.running_fleet() == {"web01": "/a", "web02": ""}
    assert docker_env.running_hosts(home=Path("/a")) == {"web01"}
    assert docker_env.running_hosts(home=Path("/a"), legacy=True) == {"web01", "web02"}


def test_docker_failure_is_not_an_empty_fleet(monkeypatch):
    """An empty answer makes callers rebuild; 'could not ask' must not look like it."""
    _fake_docker_ps(monkeypatch, [], rc=1)
    with pytest.raises(docker_env.DockerError):
        docker_env.running_fleet()


def _env_state(mission_id: str) -> State:
    s = State.load()
    s.current = s.env_mission = mission_id
    s.save()
    return s


def test_ensure_env_does_not_adopt_another_homes_fleet(monkeypatch):
    """A solved autoplay fleet under the same names must never be graded."""
    from ansible_quest import cli
    m = missions.load_all()[0]
    other = [f"{h}\trunning\t/tmp/quest-autoplay-x/home/.ansible-quest" for h in m.hosts]
    _fake_docker_ps(monkeypatch, other)
    provisioned = []
    monkeypatch.setattr(cli, "_provision", lambda mission, state: provisioned.append(mission.id))
    cli._ensure_env(m, _env_state(m.id))
    assert provisioned == [m.id]


def test_ensure_env_keeps_own_and_pre_label_fleets(monkeypatch):
    from ansible_quest import cli
    m = missions.load_all()[0]
    monkeypatch.setattr(cli, "_provision", lambda *a: pytest.fail("rebuilt a live fleet"))
    for owner in (str(config.quest_home()), ""):
        _fake_docker_ps(monkeypatch, [f"{h}\trunning\t{owner}" for h in m.hosts])
        cli._ensure_env(m, _env_state(m.id))


def test_failed_provision_disowns_the_half_built_fleet(monkeypatch):
    """Containers up + setup failed must be rebuilt, never graded."""
    from ansible_quest import cli
    m = missions.load_all()[0]
    state = _env_state(m.id)

    def broken(*a, **k):
        raise docker_env.DockerError("mission setup failed")
    monkeypatch.setattr(docker_env, "provision", broken)
    with pytest.raises(SystemExit):
        cli._provision(m, state)

    _fake_docker_ps(monkeypatch, [f"{h}\trunning\t{config.quest_home()}" for h in m.hosts])
    rebuilt = []
    monkeypatch.setattr(docker_env, "provision", lambda mission, *a, **k: rebuilt.append(mission.id))
    state = State.load()
    cli._ensure_env(m, state)
    assert rebuilt == [m.id]
    assert State.load().env_mission == m.id


def test_expect_means_the_same_locally_and_remotely(tmp_path, monkeypatch):
    """One host's recap line must not satisfy a pattern about another's."""
    recap = "web01 : ok=1 failed=0\nweb02 : ok=1 failed=1\n"
    monkeypatch.setattr(docker_env, "docker_exec", lambda *a, **k:
                        subprocess.CompletedProcess(a, 0, recap, ""))
    (tmp_path / "recap").write_text(recap)
    m = _mission_stub()
    for where in ({"type": "command", "host": "web01"}, {"type": "local_command"}):
        for host, want in (("web01", False), ("web02", True)):
            check = {"id": "x", "desc": "d", "fail": "f", "cmd": "cat recap", **where,
                     "expect": {"rc": 0, "stdout_regex": f"{host} : ok=1.*failed=1"}}
            assert checks.run_check(check, m, tmp_path).passed is want, (where, host)


def test_ping_needs_a_server_to_answer(tmp_path, monkeypatch):
    """`ansible all -m ping` with no matching hosts exits 0."""
    check = {"id": "p", "desc": "d", "fail": "f", "type": "ansible_ping"}
    for out, want in (('web01 | SUCCESS => {\n    "ping": "pong"\n}', True),
                      ("[WARNING]: provided hosts list is empty", False)):
        monkeypatch.setattr(checks, "_local_run", lambda *a, **k:
                            subprocess.CompletedProcess(a, 0, out, ""))
        assert checks.run_check(check, _mission_stub(), tmp_path).passed is want


def test_guard_is_true_or_absent():
    check = {"id": "g", "type": "ansible_ping"}
    missions._validate_assertions({**check, "guard": True}, "x")
    for bad in (False, "yes", None):
        with pytest.raises(missions.MissionError):
            missions._validate_assertions({**check, "guard": bad}, "x")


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


def _run_stop(monkeypatch, *ps_lines):
    from ansible_quest import cli
    _fake_docker_ps(monkeypatch, list(ps_lines))
    downs = []
    monkeypatch.setattr(docker_env, "down", lambda: downs.append(1))
    monkeypatch.setattr(sys, "argv", ["quest", "stop"])
    try:
        cli.main()
        code = 0
    except SystemExit as e:
        code = e.code or 0
    return code, len(downs)


def test_stop_removes_the_fleet_and_keeps_progress(monkeypatch):
    s = State.load()
    s.current = s.env_mission = "act1-02"
    s.mark_complete("act1-01")
    s.save()
    before = config.state_file().read_text()
    assert _run_stop(monkeypatch, f"web01\trunning\t{config.quest_home()}") == (0, 1)
    assert config.state_file().read_text() == before


def test_stop_without_a_fleet_is_fine(monkeypatch, capsys):
    assert _run_stop(monkeypatch)[0] == 0
    assert "No fleet is running" in capsys.readouterr().out


def test_stop_leaves_another_homes_fleet_alone(monkeypatch):
    assert _run_stop(monkeypatch, "web01\trunning\t/tmp/autoplay/.ansible-quest") == (1, 0)


def test_corrupt_state_is_an_error_not_a_traceback(monkeypatch, capsys):
    path = config.state_file()
    path.parent.mkdir(parents=True)
    path.write_text("{ not json")
    code, out = _quest(monkeypatch, capsys, "status")
    assert code == 2 and "state.json" in out.replace("\n", "")


@pytest.mark.parametrize("body", ["[]", "null", "42"])
def test_non_object_state_is_an_error_not_a_traceback(monkeypatch, capsys, body):
    path = config.state_file()
    path.parent.mkdir(parents=True)
    path.write_text(body)
    code, out = _quest(monkeypatch, capsys, "status")
    assert code == 2 and "state.json" in out.replace("\n", "")


def test_stale_current_mission_is_an_error_not_a_traceback(monkeypatch, capsys):
    s = State.load()
    s.current = "act1-99"
    s.save()
    code, out = _quest(monkeypatch, capsys, "brief")
    assert code == 2 and "act1-99" in out


def test_version_is_a_release_number():
    """`quest update` compares it with the release tags, and ignores anything else."""
    import ansible_quest
    from ansible_quest import update
    assert update._version(ansible_quest.__version__)
    assert update._installed_version(update.install_root()) == ansible_quest.__version__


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


def test_snapshot_goes_stale_when_the_toolchain_moves(tmp_path, monkeypatch):
    from importlib import metadata
    ap = _autoplay(tmp_path, monkeypatch)
    ms = missions.load_all()
    ap.save_snapshot(ms, ms[2], _run_tree(tmp_path / "run1"))
    real = metadata.version
    monkeypatch.setattr(metadata, "version",
                        lambda d: "99.0" if d == "ansible-core" else real(d))
    assert not ap.restore_snapshot(ms, ms[2], _run_tree(tmp_path / "run2"))


def test_snapshot_path_rewrite_leaves_other_bytes_alone(tmp_path, monkeypatch):
    ap = _autoplay(tmp_path, monkeypatch)
    ms = missions.load_all()
    old = _run_tree(tmp_path / "run1")
    body = f"path: {old}/x\r\ncaf\xe9\r\n".encode("latin-1")   # CRLF, not UTF-8
    (old / "nimbus" / "win.txt").write_bytes(body)
    ap.save_snapshot(ms, ms[2], old)
    new = _run_tree(tmp_path / "run2")
    assert ap.restore_snapshot(ms, ms[2], new)
    assert (new / "nimbus" / "win.txt").read_bytes() == \
        body.replace(str(old).encode(), str(new).encode())


# ---------------------------------------------------------------- time limits, base image

def _exec_without_docker(monkeypatch):
    """Run what docker_exec would run in a container right here instead. In its
    own session, like a real `docker exec`: the clean-up kills by session."""
    def fake_run(cmd, timeout=180, check=True):
        if "inspect" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "true\n", "")
        inner = cmd[cmd.index("bash"):]
        return subprocess.run(inner, capture_output=True, text=True, timeout=timeout,
                              start_new_session=True)
    monkeypatch.setattr(docker_env, "_run", fake_run)


def _remote(cmd: str, timeout: int) -> dict:
    return {"id": "x", "desc": "d", "type": "command", "host": "web01", "fail": "f",
            "cmd": cmd, "timeout": timeout, "expect": {"rc": 0}}


def test_timed_out_server_command_really_stops(tmp_path, monkeypatch):
    """Including a nested `timeout`, which puts itself in its own group."""
    _exec_without_docker(monkeypatch)
    marker = tmp_path / "marker"
    result = checks.run_check(
        _remote(f"timeout 30 bash -c 'sleep 2; touch {marker}'; true", 1), None, tmp_path)
    assert not result.passed
    assert result.detail == "check timed out (web01: a command took longer than 1s)"
    import time
    time.sleep(2)
    assert not marker.exists(), "the command outlived its check"


def test_timed_out_server_command_can_clean_up(tmp_path, monkeypatch):
    _exec_without_docker(monkeypatch)
    marker = tmp_path / "restored"
    checks.run_check(_remote(f"trap 'touch {marker}' EXIT; sleep 30", 1), None, tmp_path)
    assert marker.exists()


def test_server_command_that_returns_124_is_not_a_timeout(monkeypatch):
    _exec_without_docker(monkeypatch)
    proc = docker_env.docker_exec("web01", "echo out; echo err >&2; exit 124", timeout=30)
    assert (proc.returncode, proc.stdout, proc.stderr) == (124, "out\n", "err\n")


@pytest.mark.parametrize("label, rc, outdated", [
    (None, 0, False), ("", 0, True), ("something else", 0, True), ("", 1, False)])
def test_image_outdated(monkeypatch, label, rc, outdated):
    monkeypatch.setattr(docker_env, "image_outdated", REAL_IMAGE_OUTDATED)
    out = docker_env.image_recipe() if label is None else label
    assert docker_env.image_recipe()
    monkeypatch.setattr(docker_env, "_run", lambda cmd, **k:
                        subprocess.CompletedProcess(cmd, rc, out + "\n", ""))
    assert docker_env.image_outdated() is outdated
