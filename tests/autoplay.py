#!/usr/bin/env python3
"""Play Ansible Quest missions automatically, end to end. Needs Docker.

For each mission, in campaign order:
  1. provision a fresh fleet (exactly what `quest start`/advance does)
  2. NEGATIVE: run `quest check`'s validators on the untouched state
     -> at least one check must FAIL (guards against checks that pass vacuously)
  3. apply the mission's reference solution (autoplay: files + commands)
  4. POSITIVE: run the validators again -> every check must PASS

Usage:
  tests/autoplay.py --acts 1,2        # the default
  tests/autoplay.py --acts all
  tests/autoplay.py --mission act2-03
  tests/autoplay.py --keep            # keep workspace + containers on exit
  tests/autoplay.py --force           # run even though your own fleet is up

A full run (`--acts all`) saves a snapshot of the workspace after every
mission. `--mission X` starts from the snapshot taken just before X, so it
sees everything earlier missions *did* (exec bits, galaxy installs, vault
setup, built artifacts), not only the files they wrote. Snapshots are keyed on
the mission files they were built from; a stale or missing one falls back to
materializing earlier missions' files only, and says so.

State is fully isolated: a temp HOME containing a temp QUEST_HOME (fresh SSH
key), plus a temp workspace. Your own quest progress and ~/nimbus are
untouched. HOME moves too because mission inventories name the key by its
real path, `~/.ansible-quest/keys/id_ed25519`.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))


def log(msg: str) -> None:
    print(f"\033[1;34m[autoplay]\033[0m {msg}", flush=True)


def die(msg: str) -> None:
    print(f"\033[1;31m[autoplay] FAIL:\033[0m {msg}", flush=True)
    sys.exit(1)


# Captured before setup_isolated_env() moves HOME / QUEST_HOME out from under us.
REAL_HOME = Path.home()
REAL_QUEST_HOME = Path(os.environ.get("QUEST_HOME", str(REAL_HOME / ".ansible-quest")))
SNAPSHOTS = Path(os.environ.get("XDG_CACHE_HOME", str(REAL_HOME / ".cache"))) \
    / "ansible-quest" / "autoplay-snapshots"


def _snapshot_skip(directory: str, names: list[str]) -> set[str]:
    """Leave out what belongs to one run only: the throwaway SSH key, and
    Ansible's connection sockets and scratch space (sockets cannot be copied)."""
    skip = {n for n in names if (Path(directory) / n).is_socket()}
    if ".ansible-quest" in names:
        skip.add(".ansible-quest")
    if Path(directory).name == ".ansible":
        skip |= {"cp", "tmp"} & set(names)
    return skip


# Inputs besides the mission files that shape what a mission leaves behind:
# the host registry (ports baked into inventories), the image the fleet runs,
# and the pinned toolchain (galaxy/molecule/ansible-test output).
_KEY_FILES = ("src/ansible_quest/data/hosts.yaml", "docker/Dockerfile.base",
              "docker/apt-99-nimbus-nginx", "constraints.txt")
_KEY_TOOLS = ("ansible-core", "ansible-lint", "molecule")


def _campaign_key(all_missions, upto) -> str:
    """Fingerprint of everything that produced a snapshot: the environment
    files, the installed tool versions, and every mission file up to and
    including `upto` — a snapshot is only as good as what built it."""
    from importlib import metadata
    digest = hashlib.sha256()
    for rel in _KEY_FILES:
        path = REPO / rel
        digest.update(rel.encode() + b"\0")
        digest.update(path.read_bytes() if path.exists() else b"<missing>")
    for dist in _KEY_TOOLS:
        try:
            version = metadata.version(dist)
        except metadata.PackageNotFoundError:
            version = "<none>"
        digest.update(f"{dist}=={version}\0".encode())
    for m in all_missions:
        digest.update(m.path.read_bytes())
        if m.id == upto.id:
            break
    return digest.hexdigest()


def save_snapshot(all_missions, mission, tmp: Path) -> None:
    dest = SNAPSHOTS / mission.id
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    for part in ("home", "nimbus"):
        shutil.copytree(tmp / part, dest / part, symlinks=True, ignore=_snapshot_skip)
    (dest / "origin").write_text(str(tmp))
    # written last: a snapshot without a key is an interrupted one, never used
    (dest / "key").write_text(_campaign_key(all_missions, mission))


def restore_snapshot(all_missions, before, tmp: Path) -> bool:
    """Lay the snapshot taken after mission `before` into this run's tmp tree.
    False if there is none, or it was built from different mission files."""
    src = SNAPSHOTS / before.id
    key = src / "key"
    if not key.exists() or key.read_text() != _campaign_key(all_missions, before):
        return False
    origin = (src / "origin").read_text().encode()
    new = str(tmp).encode()
    for part in ("home", "nimbus"):
        shutil.copytree(src / part, tmp / part, symlinks=True, dirs_exist_ok=True)
        # anything that recorded the old run's absolute path must follow the
        # move. Bytes, not text: a decode/encode round trip would also rewrite
        # line endings and anything the locale cannot represent.
        for path in (tmp / part).rglob("*"):
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 1_000_000:
                continue
            try:
                data = path.read_bytes()
            except OSError:
                continue
            if origin in data:
                path.write_bytes(data.replace(origin, new))
    return True


def materialize_files(all_missions, target, workspace: Path) -> None:
    """Fallback for `--mission`: earlier missions' files, but not the side
    effects of their commands."""
    for m in all_missions:
        if m.id == target.id:
            break
        for rel, content in {**m.workspace_files,
                             **m.autoplay.get("files", {})}.items():
            p = workspace / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content)
            if content.startswith("#!"):
                # prior missions' commands (e.g. chmod +x on the act5
                # inventory script) are not replayed — restore the exec
                # bit or every later standalone mission loses inventory
                p.chmod(0o755)


def setup_isolated_env(tmp: Path) -> Path:
    # Missions hand the learner inventories that name the key by its real path,
    # `~/.ansible-quest/keys/id_ed25519`. So HOME has to move together with
    # QUEST_HOME: otherwise Ansible expands `~` to the developer's own home and
    # offers their real key to containers that only trust this throwaway one.
    home = tmp / "home"
    qhome = home / ".ansible-quest"
    (qhome / "keys").mkdir(parents=True)
    subprocess.run(
        ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "quest-autoplay",
         "-f", str(qhome / "keys" / "id_ed25519")],
        check=True)
    os.environ["HOME"] = str(home)
    os.environ["QUEST_HOME"] = str(qhome)
    workspace = tmp / "nimbus"
    workspace.mkdir()
    os.environ["QUEST_WORKSPACE"] = str(workspace)
    return workspace


def apply_autoplay(mission, workspace: Path) -> None:
    for rel, content in mission.autoplay.get("files", {}).items():
        target = workspace / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
    from ansible_quest import config
    from ansible_quest.checks import _local_env
    env = _local_env()
    env["QUEST_KEY"] = str(config.ssh_key())
    for cmd in mission.autoplay.get("commands", []):
        log(f"    $ {cmd}")
        proc = subprocess.run(cmd, shell=True, cwd=workspace, env=env,
                              capture_output=True, text=True, timeout=1200)
        if proc.returncode != 0:
            die(f"{mission.id}: reference-solution command failed ({proc.returncode}):\n"
                f"  $ {cmd}\n{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}")


def run_validators(mission, workspace: Path):
    from ansible_quest import checks
    return checks.run_all(mission, workspace)


def play(mission, workspace: Path, skip_negative: bool) -> None:
    from ansible_quest import docker_env

    log(f"=== {mission.id} — {mission.title} (hosts: {', '.join(mission.hosts)})")
    t0 = time.time()
    docker_env.provision(mission, workspace, on_progress=lambda m: log(f"    {m}"))

    if not skip_negative:
        results = run_validators(mission, workspace)
        failed = [r for r in results if not r.passed]
        if not failed:
            die(f"{mission.id}: ALL checks passed on an untouched fleet — "
                f"this mission validates nothing!")
        guards = {c["id"] for c in mission.checks if c.get("guard")}
        empty = [r.id for r in results if r.passed and r.id not in guards]
        if empty:
            die(f"{mission.id}: already pass on an untouched fleet: {', '.join(empty)}. "
                f"They prove nothing about the player's work. Fix them, or mark them "
                f"`guard: true` if they only watch for something breaking.")
        for r in failed:
            if r.id in guards:
                log(f"    note: {r.id} is marked as a guard but fails before the solution")
        log(f"    negative ok: {len(failed)}/{len(results)} checks correctly fail "
            f"pre-solution (e.g. {failed[0].id}), the rest are guards")

    apply_autoplay(mission, workspace)

    results = run_validators(mission, workspace)
    failed = [r for r in results if not r.passed]
    if failed:
        for r in failed:
            log(f"    ✗ {r.id}: {r.detail}")
        die(f"{mission.id}: {len(failed)} check(s) fail AFTER the reference solution")
    log(f"    positive ok: {len(results)}/{len(results)} checks pass "
        f"({time.time() - t0:.0f}s)")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--acts", default="1,2",
                        help="comma-separated act numbers, or 'all'")
    parser.add_argument("--mission", help="play a single mission id (plays all "
                        "earlier missions' files in first, but only checks this one)")
    parser.add_argument("--skip-negative", action="store_true")
    parser.add_argument("--keep", action="store_true",
                        help="keep temp workspace and containers afterwards")
    parser.add_argument("--force", action="store_true",
                        help="run even if your own campaign's fleet is up "
                             "(autoplay replaces it; `quest reset` rebuilds it)")
    args = parser.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="quest-autoplay-"))
    workspace = setup_isolated_env(tmp)
    log(f"isolated QUEST_HOME + workspace under {tmp}")

    from ansible_quest import docker_env, missions
    ok, msg = docker_env.docker_available()
    if not ok:
        die(f"docker unavailable: {msg}")
    if not docker_env.image_exists():
        die("base image missing — run ./setup.sh first")
    # Container names and ports are global, so the first provision below tears
    # down whatever fleet is running — including one somebody is mid-mission on.
    # A container without an owner label was built before the label existed —
    # by `quest`, since autoplay always labels — so it is the learner's too.
    try:
        mine = docker_env.running_hosts(home=REAL_QUEST_HOME, legacy=True)
    except docker_env.DockerError as e:
        shutil.rmtree(tmp, ignore_errors=True)
        die(f"cannot list running containers: {e}")
    if mine and not args.force:
        shutil.rmtree(tmp, ignore_errors=True)
        die(f"your own campaign's fleet is running ({', '.join(sorted(mine))}) and "
            f"autoplay would destroy it, along with anything you have done on those "
            f"servers.\n  Finish or `quest check` your mission first, or pass --force "
            f"(afterwards `quest reset` rebuilds the fleet from scratch).")

    all_missions = missions.load_all()
    if args.mission:
        target = missions.by_id(all_missions, args.mission)
        index = [m.id for m in all_missions].index(target.id)
        if index == 0:
            pass
        elif restore_snapshot(all_missions, all_missions[index - 1], tmp):
            log(f"workspace restored from the snapshot after {all_missions[index - 1].id}")
        else:
            log(f"no current snapshot after {all_missions[index - 1].id} — materializing "
                f"earlier missions' FILES only; their commands' side effects are missing. "
                f"A failure here may be the harness: `autoplay.py --acts all` rebuilds "
                f"the snapshots.")
            materialize_files(all_missions, target, workspace)
        selected = [target]
    elif args.acts == "all":
        selected = all_missions
    else:
        acts = {int(a) for a in args.acts.split(",")}
        selected = [m for m in all_missions if m.act in acts]

    t0 = time.time()
    full_campaign = selected == all_missions
    for mission in selected:
        play(mission, workspace, args.skip_negative)
        if full_campaign:
            save_snapshot(all_missions, mission, tmp)

    if not args.keep:
        docker_env.down()
        shutil.rmtree(tmp, ignore_errors=True)
    log(f"\033[1;32mALL {len(selected)} MISSIONS VERIFIED END-TO-END "
        f"({(time.time() - t0) / 60:.1f} min)\033[0m")


if __name__ == "__main__":
    main()
