"""The `quest` commands, start to finish, with a stand-in for the fleet.

What matters most here is progress: when it moves, when it must not, and that
whatever goes wrong ends in a message instead of a traceback.
"""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from ansible_quest import checks, cli, config, docker_env, missions, ui  # noqa: E402
from ansible_quest.checks import CheckResult  # noqa: E402
from ansible_quest.state import State  # noqa: E402

ALL = missions.load_all()
IDS = [m.id for m in ALL]


@pytest.fixture(autouse=True)
def game(tmp_path, monkeypatch):
    """A fleet that comes up when provisioned, and checks that pass unless told."""
    monkeypatch.setenv("QUEST_HOME", str(tmp_path / "qhome"))
    monkeypatch.setenv("QUEST_WORKSPACE", str(tmp_path / "ws"))
    g = SimpleNamespace(fleet={}, provisioned=[], failing=set(), checked=[],
                        provision_error=None)

    def provision(mission, workspace, on_progress=None):
        if g.provision_error:
            raise docker_env.DockerError(g.provision_error)
        g.provisioned.append(mission.id)
        g.fleet = {h: str(config.quest_home()) for h in mission.hosts}

    def run_check(check, mission, workspace):
        g.checked.append(check["id"])
        return CheckResult(check["id"], check["desc"], check["id"] not in g.failing,
                           check["fail"], "saw [/this] and [that]")
    monkeypatch.setattr(missions, "load_all", lambda: ALL)     # 0.3s each time
    monkeypatch.setattr(docker_env, "provision", provision)
    monkeypatch.setattr(docker_env, "running_fleet", lambda: dict(g.fleet))
    monkeypatch.setattr(docker_env, "docker_available", lambda: (True, "27.0"))
    monkeypatch.setattr(docker_env, "image_exists", lambda: True)
    monkeypatch.setattr(docker_env, "image_outdated", lambda: False)
    monkeypatch.setattr(checks, "run_check", run_check)
    return g


@pytest.fixture
def quest(monkeypatch, capsys):
    def run(*argv):
        monkeypatch.setattr(sys, "argv", ["quest", *argv])
        code = 0
        try:
            cli.main()
        except SystemExit as e:
            code = e.code or 0
        return code, " ".join(capsys.readouterr().out.split())
    return run


def at(mission_id, completed=()):
    s = State.load()
    s.current = mission_id
    for done in completed:
        s.mark_complete(done)
    s.save()


# ---------------------------------------------------------------- start

def test_first_start(game, quest):
    code, out = quest("start")
    assert code == 0 and "Day one" in out and ALL[0].title in out
    assert game.provisioned == IDS[:1] and State.load().current == IDS[0]
    assert Path(State.load().workspace).is_dir()


def test_starting_again_keeps_the_servers(game, quest):
    quest("start")
    code, out = quest("start")
    assert code == 0 and "Day one" not in out and game.provisioned == IDS[:1]


def test_start_without_docker_changes_nothing(quest, monkeypatch):
    monkeypatch.setattr(docker_env, "docker_available", lambda: (False, "daemon is down"))
    code, out = quest("start")
    assert code == 1 and "daemon is down" in out and not config.state_file().exists()


@pytest.mark.parametrize("command", ["brief", "check", "hint", "status", "map", "reset",
                                     "solution", "env"])
def test_commands_before_the_first_start(game, quest, command):
    code, out = quest(command)
    assert code == 1 and "quest start" in out and not game.provisioned


# ---------------------------------------------------------------- check

def test_passing_moves_on_and_prepares_the_next_mission(game, quest):
    quest("start")
    code, out = quest("check")
    s = State.load()
    assert code == 0 and "COMPLETE" in out and ALL[1].title in out
    assert set(s.completed) == {IDS[0]} and s.current == s.env_mission == IDS[1]
    assert game.provisioned == IDS[:2]
    assert game.checked == [c["id"] for c in ALL[0].checks]


def test_one_failing_check_keeps_the_mission(game, quest):
    quest("start")
    before = config.state_file().read_text()
    bad = ALL[0].checks[-1]
    game.failing = {bad["id"]}
    code, out = quest("check")
    assert code == 1 and "COMPLETE" not in out
    assert "saw [/this] and [that]" in out       # brackets are not markup
    assert game.checked == [c["id"] for c in ALL[0].checks], "every check runs"
    assert config.state_file().read_text() == before


def test_every_mission_can_be_played_through_to_the_end(game, quest):
    quest("start")
    for m in ALL:
        assert State.load().current == m.id
        code, out = quest("check")
        assert code == 0
    assert game.provisioned == IDS and State.load().current is None
    assert set(State.load().completed) == set(IDS)
    for command in ("check", "hint", "reset", "brief", "status", "map", "env", "start"):
        assert quest(command)[0] == 0, command
    assert game.provisioned == IDS


def test_pass_is_kept_when_the_next_servers_do_not_come_up(game, quest):
    quest("start")
    game.provision_error = "disk full"
    code, out = quest("check")
    s = State.load()
    assert code == 1 and "disk full" in out
    assert IDS[0] in s.completed and s.current == IDS[1] and s.env_mission is None
    game.provision_error = None
    assert quest("check")[0] == 0 and game.provisioned == [IDS[0], IDS[1], IDS[2]]


def test_ctrl_c_during_a_check_changes_nothing(game, quest, monkeypatch):
    quest("start")
    before = config.state_file().read_text()
    monkeypatch.setattr(checks, "run_check", lambda *a: (_ for _ in ()).throw(KeyboardInterrupt))
    code, out = quest("check")
    assert code == 130 and "interrupted" in out
    assert config.state_file().read_text() == before


def test_pass_is_kept_when_the_debrief_is_interrupted(quest, monkeypatch):
    quest("start")
    monkeypatch.setattr(ui, "debrief", lambda m: (_ for _ in ()).throw(KeyboardInterrupt))
    quest("check")
    assert IDS[0] in State.load().completed


def test_docker_going_away_is_a_message(quest, monkeypatch):
    quest("start")

    def gone():
        raise docker_env.DockerError("no daemon")
    monkeypatch.setattr(docker_env, "running_fleet", gone)
    for command in ("start", "check", "stop"):
        code, out = quest(command)
        assert code == 1 and "no daemon" in out, command


# ---------------------------------------------------------------- hint, solution

def test_hints_come_one_at_a_time_and_are_counted(game, quest):
    quest("start")
    for level in (1, 2, 3, 3):
        code, out = quest("hint")
        assert code == 0 and f"Hint {level}/3" in out
        assert State.load().hints_revealed(IDS[0]) == level
    quest("check")
    assert State.load().completed[IDS[0]]["hints_used"] == 3
    assert "Hint 1/3" in quest("hint")[1]


def test_solution_only_after_passing(quest):
    quest("start")
    assert quest("solution")[0] == 1 and quest("solution", IDS[0])[0] == 1
    quest("check")
    assert f"mission {ALL[0].label}" in quest("solution")[1]
    code, out = quest("solution", IDS[1])
    assert code == 1 and "spoilers" in out


def test_solution_shows_the_mission_passed_last(quest):
    """An act 2 mission added by an update is played after the campaign."""
    at(None, completed=[i for i in IDS if i != "act2-05"])
    s = State.load()
    s.completed = {k: {**v, "passed_at": 1.0} for k, v in s.completed.items()}
    s.mark_complete("act2-05")
    s.save()
    assert "mission 2.5" in quest("solution")[1]


# ---------------------------------------------------------------- reset, doctor, nuke

def test_reset_rebuilds_without_losing_progress(game, quest):
    at("act2-01", completed=IDS[:3])
    assert quest("reset")[0] == 0
    assert game.provisioned == ["act2-01"] and len(State.load().completed) == 3


def test_doctor(quest, monkeypatch):
    key = config.ssh_key()
    key.parent.mkdir(parents=True)
    assert quest("doctor")[0] == 1                  # no key yet
    key.touch()
    code, out = quest("doctor")
    assert code == 0 and out.startswith("Ansible Quest ") and "68 missions" in out
    monkeypatch.setattr(docker_env, "image_outdated", lambda: True)
    assert "another version" in quest("doctor")[1]
    monkeypatch.setattr(docker_env, "image_exists", lambda: False)
    assert quest("doctor")[0] == 1


def test_nuke_asks_first(quest, monkeypatch):
    quest("start")
    nuked = []
    monkeypatch.setattr(docker_env, "nuke", lambda: nuked.append(1))
    monkeypatch.setattr("builtins.input", lambda _: "no")
    assert "aborted" in quest("nuke")[1] and not nuked and config.state_file().exists()
    workspace = Path(State.load().workspace)
    monkeypatch.setattr("builtins.input", lambda _: "nuke")
    assert quest("nuke")[0] == 0 and nuked
    assert not config.state_file().exists() and workspace.is_dir()


def test_nuke_without_docker_is_a_message(quest, monkeypatch):
    """And keeps the progress: "everything removed" would not be true."""
    quest("start")

    def gone():
        raise docker_env.DockerError("no daemon")
    monkeypatch.setattr(docker_env, "nuke", gone)
    for _ in range(2):      # Docker fails halfway, then isn't there at all
        code, out = quest("nuke", "--yes")
        assert code == 1 and "no daemon" in out and config.state_file().exists()
        monkeypatch.setattr(docker_env, "docker_available", lambda: (False, "no daemon"))
