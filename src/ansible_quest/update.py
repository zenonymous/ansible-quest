"""`quest update`: move this install to the newest release.

The install is a git checkout that the venv points at, so updating means
checking out the newest release tag and re-running setup.sh. This code runs
while the files under it are being replaced: it must not import anything after
the checkout, which is why it uses plain print() instead of ui.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from . import config, docker_env

RELEASES = "https://github.com/zenonymous/ansible-quest/releases"


class UpdateError(Exception):
    pass


def install_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _marker() -> Path:
    """Exists while an update is under way and holds the revision to go back
    to. Still there on the next run: that update was cut short, so the version
    number alone cannot be trusted to mean "installed"."""
    return config.quest_home() / "update-in-progress"


def _say(msg: str) -> None:
    print(msg, flush=True)      # flushed, to stay in order with setup.sh's output


def _git(root: Path, *args: str, ok: tuple[int, ...] = (0,)) -> subprocess.CompletedProcess:
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), *args], capture_output=True, text=True, timeout=300,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except FileNotFoundError:
        raise UpdateError("git is not installed") from None
    except subprocess.TimeoutExpired:
        raise UpdateError(f"`git {args[0]}` took too long") from None
    if proc.returncode not in ok:
        raise UpdateError(f"`git {args[0]}` failed:\n{proc.stderr.strip()}")
    return proc


def _version(text: str) -> tuple[int, ...]:
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", text)
    return tuple(map(int, m.groups())) if m else ()


def _installed_version(root: Path) -> str:
    text = (root / "src/ansible_quest/__init__.py").read_text()
    m = re.search(r'__version__ = "([^"]+)"', text)
    return m.group(1) if m else "unknown"


def _setup(root: Path, *args: str) -> bool:
    return subprocess.run([str(root / "setup.sh"), *args], cwd=root,
                          env={**os.environ, "QUEST_UPDATING": "1"}).returncode == 0


def _install(root: Path, tag: str) -> bool:
    _git(root, "checkout", "--quiet", tag)
    return _setup(root)


def _roll_back(root: Path, previous: str) -> None:
    _say("\nThe update did not finish. Going back to the version you had…")
    _git(root, "checkout", "--quiet", previous)
    if not _setup(root, "--no-smoke"):
        raise UpdateError(
            "your previous version's files are back, but its setup failed too (output "
            f"above). Once that is fixed, run {root / 'setup.sh'}")
    _marker().unlink(missing_ok=True)


def run(root: Path) -> int:
    """Returns the exit code. Postponing because servers are up is a success:
    an unattended timer should not report a failure every night."""
    try:
        return _run(root)
    except (UpdateError, docker_env.DockerError, OSError) as e:
        _say(f"✗ {e}")
        return 1


def _run(root: Path) -> int:
    if not (root / ".git").exists():
        raise UpdateError(f"{root} is not a git checkout, so it cannot update itself. "
                          f"Get the newest release from {RELEASES}")
    _say("Looking for a new release…")
    _git(root, "fetch", "--quiet", "--tags", "origin")
    releases = [t for t in _git(root, "tag", "--list").stdout.split() if _version(t)]
    if not releases:
        raise UpdateError("no releases found")
    latest = max(releases, key=_version)
    installed = _installed_version(root)
    unfinished = _marker().exists()
    if _version(installed) >= _version(latest) and not unfinished:
        _say(f"You have the newest release ({installed}).")
        return 0

    if _git(root, "status", "--porcelain", "--untracked-files=no").stdout.strip():
        raise UpdateError(f"{latest} is available, but files in {root} have been edited. "
                          "Commit or undo those edits (see `git status` there), then try again.")
    if _git(root, "merge-base", "--is-ancestor", "HEAD", latest, ok=(0, 1)).returncode:
        raise UpdateError(f"{latest} is available, but {root} has commits that are not "
                          "part of it. Update it with git yourself.")
    if docker_env.running_fleet():
        _say(f"{latest} is available, but your servers are running, so nothing was changed.\n"
             "Finish what you're doing or run `quest stop`, then `quest update` again.")
        return 0

    if unfinished:
        previous = _marker().read_text().strip()
    else:
        # the branch if on one, else the commit
        previous = (_git(root, "symbolic-ref", "--short", "-q", "HEAD", ok=(0, 1)).stdout
                    or _git(root, "rev-parse", "HEAD").stdout).strip()
        _marker().parent.mkdir(parents=True, exist_ok=True)
        _marker().write_text(previous)
    _say(f"Updating from {installed} to {latest}…")
    try:
        done = _install(root, latest)
    except (KeyboardInterrupt, UpdateError, OSError) as e:
        _roll_back(root, previous)
        raise UpdateError(f"not updated: {e or 'interrupted'}") from None
    if not done:
        _roll_back(root, previous)
        raise UpdateError(f"not updated: setup.sh failed for {latest} (output above). "
                          "You are back on the version you had.")
    _marker().unlink(missing_ok=True)
    _say(f"\nUpdated to {latest}. Your progress and your workspace are untouched.\n"
         f"What's new: {RELEASES}/tag/{latest}\n"
         "Run `quest start` to carry on.")
    return 0
