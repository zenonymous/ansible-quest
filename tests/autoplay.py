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

State is fully isolated: a temp HOME containing a temp QUEST_HOME (fresh SSH
key), plus a temp workspace. Your own quest progress and ~/nimbus are
untouched. HOME moves too because mission inventories name the key by its
real path, `~/.ansible-quest/keys/id_ed25519`.
"""

from __future__ import annotations

import argparse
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
        log(f"    negative ok: {len(failed)}/{len(results)} checks correctly fail "
            f"pre-solution (e.g. {failed[0].id})")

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

    all_missions = missions.load_all()
    if args.mission:
        target = missions.by_id(all_missions, args.mission)
        # materialize prior missions' artifacts (workspace accumulates in real play)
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
        selected = [target]
    elif args.acts == "all":
        selected = all_missions
    else:
        acts = {int(a) for a in args.acts.split(",")}
        selected = [m for m in all_missions if m.act in acts]

    t0 = time.time()
    for mission in selected:
        play(mission, workspace, args.skip_negative)

    if not args.keep:
        docker_env.down()
        shutil.rmtree(tmp, ignore_errors=True)
    log(f"\033[1;32mALL {len(selected)} MISSIONS VERIFIED END-TO-END "
        f"({(time.time() - t0) / 60:.1f} min)\033[0m")


if __name__ == "__main__":
    main()
