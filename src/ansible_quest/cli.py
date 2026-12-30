"""The `quest` CLI — entry point for the whole game."""

from __future__ import annotations

import argparse
import sys
import time

from . import __version__, checks, config, docker_env, missions as missions_mod, ui, update
from .missions import Mission, MissionError
from .state import NewerStateError, State

INTRO = """\
**Welcome to Nimbus Labs.**

You're the new ops hire. Your predecessor, Gerald, left three weeks ago.
Nobody knows why, nobody knows how anything works, and the only documentation
is a sticky note that says *"DON'T TOUCH web01 ON THURSDAYS"*.

The infrastructure is a handful of Debian boxes held together with duct tape
and cron jobs. Your job: automate it before it automates you out of a job.

Your tools live in **~/nimbus/** (your workspace — resets never touch it).
The fleet is containers that behave like real servers: SSH, sudo, systemd.

Type `quest brief` any time to reread your current mission.
"""

FINALE = """\
**From:** Priya (CEO)
**To:** you

Remember when deploying meant Gerald SSH-ing into boxes at 2am with a
thermos of coffee and a prayer? Yeah. Me neither.

Inventory as data. Playbooks in git. Secrets in vault. Rolling updates that
don't page anyone. A fleet that hardens, patches and audits itself at night,
and a handover that fit in one command. Then you went further and made the
thing that fixes it at 3am not be a person: the boxes fetch their own policy,
repair what they're allowed to repair, escalate what they can't, and leave
alone whoever has their hands inside a machine.

You didn't just put out the fires — you built a company where the fires don't
start, then taught it to hold the extinguisher. Sam hasn't SSH'd into
anything. Sam never will. Sam slept through the whole weekend.

And then you did the thing that outlasts all of it: you packaged it. A
namespace, a version, a documented interface, and a company on the other side
of the country running your code on purpose because they trust the number on
it. Work that outlives the people who wrote it.

Every extension point Ansible has — module, filter, lookup, inventory, callback,
action — written, documented, unit-tested and shipped with a version number.
The sticky note is in a frame in the kitchen.

Gerald sent a postcard from a beach somewhere. It just says *"finally"*.

**You've completed Ansible Quest.** 🎓
"""


def _load_missions() -> list[Mission]:
    try:
        return missions_mod.load_all()
    except MissionError as e:
        ui.error(f"mission data is broken: {e}")
        sys.exit(2)


def _load_state() -> State:
    try:
        return State.load()
    except NewerStateError:
        ui.error(f"your progress ({config.state_file()}) was saved by a newer version "
                 "of Ansible Quest. Nothing was changed. Update the game to continue.")
        sys.exit(2)
    except (ValueError, OSError) as e:
        ui.error(f"cannot read progress from {config.state_file()}: {e}\n"
                 "  Fix or remove that file (removing it restarts the campaign; "
                 "your workspace is untouched).")
        sys.exit(2)


def _current(state: State, missions: list[Mission]) -> Mission | None:
    if state.current is None:
        # Finished — unless an update has added missions since.
        new = missions_mod.next_unplayed(missions, state.completed) if state.completed else None
        if new:
            state.current = new.id
        return new
    try:
        return missions_mod.by_id(missions, state.current)
    except MissionError:
        ui.error(f"your progress points at mission {state.current!r}, which no longer "
                 f"exists. Edit \"current\" in {config.state_file()} to a valid id, "
                 "such as act1-02.")
        sys.exit(2)


def _require_started(state: State) -> None:
    if state.current is None and not state.completed:
        ui.error("campaign not started yet — run `quest start`")
        sys.exit(1)


def _provision(mission: Mission, state: State) -> None:
    # Disown the fleet until it is completely built. If setup fails (or is
    # interrupted) halfway, the containers are up but the scenario is not
    # staged; still claiming them would let `quest check` grade that wreck.
    state.env_mission = None
    state.save()
    try:
        if docker_env.image_outdated():
            ui.info("[yellow]The servers' base image was built by another version of the "
                    "game. Run ./setup.sh in your ansible-quest folder to rebuild it, "
                    "then `quest reset`.[/]")
        docker_env.provision(mission, state.workspace_path, on_progress=ui.progress)
    except docker_env.DockerError as e:
        ui.error(str(e))
        sys.exit(1)
    state.env_mission = mission.id
    state.env_fingerprint = mission.fleet_fingerprint()
    state.save()


def _ensure_env(mission: Mission, state: State) -> None:
    """Make sure the running fleet belongs to `mission` — without silently
    wiping containers the learner has already been working on."""
    try:
        fleet = docker_env.running_fleet()
    except docker_env.DockerError as e:
        ui.error(f"cannot talk to Docker: {e}")
        sys.exit(1)
    # Only our own containers count. Names are global, so a fleet another
    # QUEST_HOME (an autoplay run) left up looks identical — and its servers
    # have the reference solution applied, so checking them would pass the
    # mission for the learner. Unlabelled containers predate the owner label
    # and can only be ours: autoplay always labels its fleets.
    mine = {"", str(config.quest_home())}
    running = {h for h, owner in fleet.items() if owner in mine}
    foreign = set(fleet) - running
    if state.env_mission == mission.id and running >= set(mission.hosts):
        # No fingerprint: built by a release that didn't record one.
        if state.env_fingerprint in (None, mission.fleet_fingerprint()):
            return
        ui.error("an update changed how this mission's servers are set up, so the ones "
                 "you have no longer match its checks. Run `quest reset` to rebuild them, "
                 "then re-run your playbooks. Your progress and your workspace are untouched.")
        sys.exit(1)
    if state.env_mission == mission.id and running:
        ui.error(
            f"some fleet containers are gone (running: {sorted(running) or 'none'}, "
            f"needed: {mission.hosts}). Run `quest reset` to rebuild this mission's fleet.")
        sys.exit(1)
    if state.env_mission == mission.id and foreign:
        ui.info("[yellow]The running fleet belongs to another QUEST_HOME (an autoplay "
                "run?), not to your campaign. Rebuilding yours from scratch — changes "
                "you had made on your servers are gone; your workspace is untouched.[/]")
    elif state.env_mission == mission.id and mission.hosts:
        # Nothing is running at all — `quest stop`, or a reboot. The rebuild is
        # the right move, but say so: anything already done on the old
        # containers is gone, and a silent wipe looks like a broken check.
        ui.info("[yellow]This mission's fleet isn't running (stopped, or a reboot). "
                "Rebuilding it from scratch — changes you had already made on "
                "those servers are gone; your workspace is untouched.[/]")
    _provision(mission, state)


# ------------------------------------------------------------ subcommands

def cmd_start(args) -> None:
    state = _load_state()
    missions = _load_missions()
    ok, msg = docker_env.docker_available()
    if not ok:
        ui.error(f"Docker is not usable: {msg}")
        sys.exit(1)
    ui.banner()
    if state.current is None and not state.completed:
        state.current = missions[0].id
        state.started_at = time.time()
        state.workspace_path.mkdir(parents=True, exist_ok=True)
        state.save()
        from rich.markdown import Markdown
        from rich.panel import Panel
        ui.console.print(Panel(Markdown(INTRO), title="[bold]Day one[/]",
                               border_style="bright_blue", padding=(1, 2)))
    finished = state.current is None
    mission = _current(state, missions)
    if mission is None:
        ui.status(missions, state, None)
        return
    if finished:
        ui.info("[green]New missions have been added since you finished the campaign.[/]")
    ui.info(f"[dim]Resuming at mission {mission.label}[/]"
            if state.completed else "[dim]Preparing your first mission…[/]")
    _ensure_env(mission, state)
    ui.briefing(mission)
    ui.fleet_table(mission.hosts)


def cmd_brief(args) -> None:
    state = _load_state()
    _require_started(state)
    missions = _load_missions()
    mission = _current(state, missions)
    if mission is None:
        ui.status(missions, state, None)
        return
    ui.briefing(mission)
    ui.fleet_table(mission.hosts)


def cmd_check(args) -> None:
    state = _load_state()
    _require_started(state)
    missions = _load_missions()
    mission = _current(state, missions)
    if mission is None:
        ui.info("[green]Campaign already complete — nothing left to check.[/]")
        return
    _ensure_env(mission, state)
    ui.check_header(mission)
    total = len(mission.checks)
    with ui.console.status("") as spinner:
        def on_start(check: dict) -> None:
            n = mission.checks.index(check) + 1
            spinner.update(f"[bold]checking {n}/{total}[/] [dim]{ui.escape(check['desc'])}[/]")
        results = checks.run_all(mission, state.workspace_path,
                                 on_result=ui.check_result, on_start=on_start)
    passed = ui.check_summary(results)
    if not passed:
        ui.info("[dim]Fix it and run `quest check` again. `quest hint` if you're stuck.[/]")
        sys.exit(1)
    state.mark_complete(mission.id)
    nxt = missions_mod.next_unplayed(missions, state.completed, after=mission.id)
    state.current = nxt.id if nxt else None
    state.save()    # before the story: Ctrl-C there must not cost the pass
    ui.debrief(mission)
    if nxt:
        ui.info(f"[bold]Next up:[/] mission {nxt.label} — {nxt.title}")
        ui.info("[dim]Preparing the fleet for the next mission…[/]")
        _provision(nxt, state)
        ui.info("Run [bold]quest brief[/] when you're ready.")
    else:
        from rich.markdown import Markdown
        from rich.panel import Panel
        ui.console.print(Panel(Markdown(FINALE), border_style="green", padding=(1, 2)))


def cmd_hint(args) -> None:
    state = _load_state()
    _require_started(state)
    missions = _load_missions()
    mission = _current(state, missions)
    if mission is None:
        ui.info("Campaign complete — no more hints needed, apparently.")
        return
    level = state.hints_revealed(mission.id)
    if level < len(mission.hints):
        level = state.reveal_hint(mission.id)
        state.save()
    ui.hint(mission, level)


def cmd_status(args) -> None:
    state = _load_state()
    _require_started(state)
    missions = _load_missions()
    ui.status(missions, state, _current(state, missions))


def cmd_map(args) -> None:
    state = _load_state()
    _require_started(state)
    missions = _load_missions()
    ui.campaign_map(missions, state)


def cmd_reset(args) -> None:
    state = _load_state()
    _require_started(state)
    missions = _load_missions()
    mission = _current(state, missions)
    if mission is None:
        ui.info("Campaign complete — nothing to reset.")
        return
    ui.info(f"Rebuilding a clean fleet for mission {mission.label} "
            "[dim](your workspace is untouched)[/]…")
    _provision(mission, state)
    ui.info("[green]Fleet reset.[/]")


def cmd_stop(args) -> None:
    # Deliberately leaves state.json alone: with env_mission still set, the
    # next start/check takes _ensure_env's "isn't running" path, which rebuilds
    # the fleet and says so.
    try:
        owners = set(docker_env.running_fleet().values())
        if owners - {"", str(config.quest_home())}:
            ui.error("the running fleet belongs to another QUEST_HOME (an autoplay "
                     "run?), not to your campaign — leaving it alone.")
            sys.exit(1)
        if owners:
            ui.info("[dim]Stopping the fleet…[/]")
        docker_env.down()   # even if nothing runs: clears stopped leftovers
    except docker_env.DockerError as e:
        ui.error(f"could not stop the fleet: {e}")
        sys.exit(1)
    if not owners:
        ui.info("No fleet is running.")
        return
    ui.info("[green]Fleet stopped.[/] Your progress and your workspace are safe.")
    ui.info("`quest start` brings back fresh servers for your current mission; "
            "re-run your playbooks to redo any work on them.")


def cmd_solution(args) -> None:
    state = _load_state()
    _require_started(state)
    missions = _load_missions()
    if args.mission:
        try:
            mission = missions_mod.by_id(missions, args.mission)
        except MissionError:
            ui.error(f"no mission called {args.mission!r} — ids look like act1-02 "
                     "(act number, then the mission's number within it)")
            sys.exit(1)
    else:
        done = [m for m in missions if state.is_complete(m.id)]
        if not done:
            ui.error("no completed missions yet — solutions unlock after you pass a mission")
            sys.exit(1)
        # by time, not place: updates can add missions to acts already played
        mission = max(reversed(done), key=lambda m: state.completed[m.id].get("passed_at", 0))
    if not state.is_complete(mission.id):
        ui.error(f"mission {mission.label} isn't passed yet — no spoilers. "
                 "(`quest hint` is the sanctioned way to get unstuck.)")
        sys.exit(1)
    ui.solution(mission)


def cmd_env(args) -> None:
    state = _load_state()
    _require_started(state)
    missions = _load_missions()
    mission = _current(state, missions)
    hosts = mission.hosts if mission else []
    if hosts:
        ui.fleet_table(hosts)
    else:
        ui.info("no fleet for the current mission")


def cmd_doctor(args) -> None:
    ui.info(f"Ansible Quest {__version__}")
    ok, msg = docker_env.docker_available()
    ui.info(f"{'✓' if ok else '✗'} docker daemon: {msg}")
    try:
        img = docker_env.image_exists()
        old = docker_env.image_outdated()
    except docker_env.DockerError:
        img = old = False
    ui.info(f"{'✓' if img and not old else '✗'} base image {config.BASE_IMAGE}"
            + (" — built by another version, run ./setup.sh" if old
               else "" if img else " — run ./setup.sh"))
    key = config.ssh_key().exists()
    ui.info(f"{'✓' if key else '✗'} SSH key {config.ssh_key()}"
            + ("" if key else " — run ./setup.sh"))
    import shutil
    for tool in ("ansible", "ansible-playbook", "ansible-doc", "ansible-lint"):
        found = shutil.which(tool)
        ui.info(f"{'✓' if found else '✗'} {tool}: {found or 'not on PATH'}")
    try:
        n = len(_load_missions())
        ui.info(f"✓ mission data: {n} missions load cleanly")
    except SystemExit:
        pass
    if not (ok and img and key):
        sys.exit(1)


def cmd_update(args) -> None:
    sys.exit(update.run(update.install_root()))


def cmd_nuke(args) -> None:
    if not args.yes:
        answer = input("This removes all quest containers, the network, the base image "
                       "and your progress (NOT your ~/nimbus workspace). Type 'nuke' to confirm: ")
        if answer.strip() != "nuke":
            ui.info("aborted")
            return
    try:
        ok, msg = docker_env.docker_available()
        if not ok:
            raise docker_env.DockerError(msg)
        docker_env.nuke()
    except docker_env.DockerError as e:
        ui.error(f"could not remove the servers, so your progress was kept too: {e}")
        sys.exit(1)
    state_path = config.state_file()
    if state_path.exists():
        state_path.unlink()
    ui.info("[green]All quest infrastructure removed. Your workspace was left alone.[/]")
    ui.info("Run ./setup.sh then `quest start` to begin again.")


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="quest",
        description="Ansible Quest — learn Ansible by keeping Nimbus Labs alive.")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("start", help="begin or resume the campaign").set_defaults(fn=cmd_start)
    sub.add_parser("brief", help="reshow the current mission briefing").set_defaults(fn=cmd_brief)
    sub.add_parser("check", help="validate the current mission").set_defaults(fn=cmd_check)
    sub.add_parser("hint", help="progressive hints (never the full answer)").set_defaults(fn=cmd_hint)
    sub.add_parser("status", help="progress overview").set_defaults(fn=cmd_status)
    sub.add_parser("map", help="campaign map").set_defaults(fn=cmd_map)
    sub.add_parser("reset", help="rebuild the current mission's fleet").set_defaults(fn=cmd_reset)
    sub.add_parser("stop", help="shut the fleet down, keep your progress").set_defaults(fn=cmd_stop)
    p_sol = sub.add_parser("solution", help="reference solution (after passing)")
    p_sol.add_argument("mission", nargs="?", help="mission id, e.g. act1-02 (default: last passed)")
    p_sol.set_defaults(fn=cmd_solution)
    sub.add_parser("env", help="show fleet connection details").set_defaults(fn=cmd_env)
    sub.add_parser("doctor", help="diagnose the installation").set_defaults(fn=cmd_doctor)
    sub.add_parser("update", help="install the newest release").set_defaults(fn=cmd_update)
    p_nuke = sub.add_parser("nuke", help="remove everything except your workspace")
    p_nuke.add_argument("--yes", action="store_true")
    p_nuke.set_defaults(fn=cmd_nuke)

    args = parser.parse_args()
    if not getattr(args, "fn", None):
        parser.print_help()
        sys.exit(0)
    try:
        args.fn(args)
    except KeyboardInterrupt:
        ui.info("\n[dim]interrupted[/]")
        sys.exit(130)


if __name__ == "__main__":
    main()
