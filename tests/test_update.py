"""`quest update` against real git repos, with a stand-in setup.sh."""

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ansible_quest import config, docker_env, update  # noqa: E402

OK = "#!/bin/sh\necho \"$(cat src/ansible_quest/__init__.py) $*\" >> \"$QUEST_HOME/setups\"\n"
BROKEN = OK + "exit 1\n"


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        check=True, capture_output=True, text=True).stdout.strip()


class Game:
    def __init__(self, tmp: Path):
        self.origin, self.root = tmp / "origin", tmp / "install"
        (self.origin / "src/ansible_quest").mkdir(parents=True)
        git(tmp, "init", "-q", "-b", "main", str(self.origin))
        self.release("0.9.0")
        git(tmp, "clone", "-q", str(self.origin), str(self.root))

    def release(self, version, setup=OK, tag=True):
        (self.origin / "src/ansible_quest/__init__.py").write_text(f'__version__ = "{version}"')
        (self.origin / "setup.sh").write_text(setup)
        (self.origin / "setup.sh").chmod(0o755)
        git(self.origin, "add", ".")
        git(self.origin, "commit", "-qm", version)
        if tag:
            git(self.origin, "tag", f"v{version}")

    @property
    def version(self):
        return update._installed_version(self.root)

    @property
    def setups(self):
        log = config.quest_home() / "setups"
        return [line.split('"')[1] + line.split('"')[2].rstrip()
                for line in log.read_text().splitlines()] if log.exists() else []


@pytest.fixture
def game(tmp_path, monkeypatch):
    monkeypatch.setenv("QUEST_HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    monkeypatch.setattr(docker_env, "running_fleet", lambda: {})
    return Game(tmp_path)


def test_installs_the_newest_release_not_main(game, capfd):
    game.release("0.10.0")                      # newer than 0.9.0, though it sorts lower
    game.release("0.11.0", tag=False)           # unreleased work on main
    assert update.run(game.root) == 0
    assert game.version == "0.10.0" and game.setups == ["0.10.0"]
    assert "Updated to v0.10.0" in capfd.readouterr().out
    assert update.run(game.root) == 0           # and again: nothing to do
    assert game.setups == ["0.10.0"]


def test_running_servers_postpone_it(game, monkeypatch, capfd):
    game.release("0.10.0")
    monkeypatch.setattr(docker_env, "running_fleet", lambda: {"web01": "/h"})
    assert update.run(game.root) == 0
    assert game.version == "0.9.0" and game.setups == []
    assert "quest stop" in capfd.readouterr().out


def test_unknown_docker_state_stops_it(game, monkeypatch):
    game.release("0.10.0")

    def broken():
        raise docker_env.DockerError("no daemon")
    monkeypatch.setattr(docker_env, "running_fleet", broken)
    assert update.run(game.root) == 1 and game.version == "0.9.0"


def test_local_work_is_never_overwritten(game):
    game.release("0.10.0")
    with (game.root / "setup.sh").open("a") as f:
        f.write("# mine\n")
    assert update.run(game.root) == 1
    assert game.version == "0.9.0" and "# mine" in (game.root / "setup.sh").read_text()
    git(game.root, "commit", "-qam", "mine")
    assert update.run(game.root) == 1
    assert game.version == "0.9.0" and git(game.root, "log", "-1", "--format=%s") == "mine"


def test_failed_setup_returns_to_the_old_version(game, capfd):
    game.release("0.10.0", setup=BROKEN)
    assert update.run(game.root) == 1
    assert game.version == "0.9.0" and game.setups == ["0.10.0", "0.9.0 --no-smoke"]
    assert git(game.root, "branch", "--show-current") == "main"
    assert "back on the version you had" in capfd.readouterr().out
    game.release("0.10.1")                      # the fixed release installs normally
    assert update.run(game.root) == 0 and game.version == "0.10.1"


def test_ctrl_c_returns_to_the_old_version(game, monkeypatch):
    game.release("0.10.0")
    real = update._setup

    def interrupted(root, *args):
        if not args:
            raise KeyboardInterrupt
        return real(root, *args)
    monkeypatch.setattr(update, "_setup", interrupted)
    assert update.run(game.root) == 1
    assert game.version == "0.9.0" and not update._marker().exists()


def test_an_update_that_was_killed_is_finished_next_time(game, monkeypatch):
    """Files are new, setup never completed: the version number looks current."""
    game.release("0.10.0")

    def killed(*a):
        raise SystemExit                        # nothing gets to clean up
    monkeypatch.setattr(update, "_setup", killed)
    with pytest.raises(SystemExit):
        update.run(game.root)
    monkeypatch.undo()
    monkeypatch.setenv("QUEST_HOME", str(game.root.parent / "home"))
    monkeypatch.setattr(docker_env, "running_fleet", lambda: {})
    assert game.version == "0.10.0" and game.setups == []
    assert update.run(game.root) == 0
    assert game.setups == ["0.10.0"] and not update._marker().exists()


def test_offline_or_not_a_checkout_is_a_clear_error(game, tmp_path, capfd):
    git(game.root, "remote", "set-url", "origin", str(tmp_path / "gone"))
    assert update.run(game.root) == 1 and game.version == "0.9.0"
    (tmp_path / "tarball").mkdir()
    assert update.run(tmp_path / "tarball") == 1
    assert "not a git checkout" in capfd.readouterr().out
