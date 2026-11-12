"""Terminal presentation: colors and a few boxes, no heavy TUI."""

from __future__ import annotations

import re

from rich.console import Console, Group, RenderableType
from rich.markdown import Markdown
from rich.markup import escape
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

from .checks import CheckResult
from .missions import Mission

console = Console(highlight=False)

ACT_NAMES = {
    1: "ACT 1 — FIRST DAY",
    2: "ACT 2 — STOP DOING IT BY HAND",
    3: "ACT 3 — THE FLEET GROWS",
    4: "ACT 4 — GETTING PROFESSIONAL",
    5: "ACT 5 — SECRETS AND SCALE",
    6: "ACT 6 — PRODUCTION HARDENING",
    7: "ACT 7 — KEEPING THE LIGHTS ON",
    8: "ACT 8 — NOBODY GETS PAGED",
    9: "ACT 9 — GARBAGE IN",
    10: "ACT 10 — 2 A.M. FORENSICS",
    11: "ACT 11 — SHIP IT",
    12: "ACT 12 — ALL THE WAY DOWN",
}

ACT_COLORS = {1: "cyan", 2: "green", 3: "yellow", 4: "magenta", 5: "red", 6: "bright_blue",
              7: "bright_magenta", 8: "bright_cyan", 9: "bright_green", 10: "bright_red", 11: "blue", 12: "bright_yellow"}


def act_color(act: int) -> str:
    return ACT_COLORS.get(act, "white")


# A mission's `art:` is ascii, so it cannot be rich markup: art is full of
# backslashes and square brackets, which the markup parser eats. Missions use
# «style» ... «/» instead, and we build the spans by hand — nothing in the art
# itself is ever re-parsed.
_ART_TAG = re.compile(r"«(/|[a-z_0-9 ]+)»")


def render_art(art: str) -> Text:
    out, stack, pos = Text(), [], 0
    for m in _ART_TAG.finditer(art):
        out.append(art[pos:m.start()], style=stack[-1] if stack else None)
        if m.group(1) == "/":
            if stack:
                stack.pop()
        else:
            stack.append(m.group(1))
        pos = m.end()
    out.append(art[pos:], style=stack[-1] if stack else None)
    return out


def banner() -> None:
    console.print()
    console.print(Panel.fit(
        "[bold bright_white]⚡ ANSIBLE QUEST[/]\n"
        "[dim]Nimbus Labs Ops Onboarding Program — survive the fleet[/]",
        border_style="bright_blue", padding=(0, 4)))


def progress(msg: str) -> None:
    console.print(f"  [dim]• {msg}[/]")


def error(msg: str) -> None:
    console.print(f"[bold red]✗[/] {escape(msg)}")


def info(msg: str) -> None:
    console.print(msg)


def briefing(mission: Mission, objectives_only: bool = False) -> None:
    color = act_color(mission.act)
    console.print()
    console.print(Rule(f"[bold {color}]{ACT_NAMES[mission.act]}[/]", style=color))
    title = f"MISSION {mission.label} — {mission.title}"
    if not objectives_only:
        brief: RenderableType = Markdown(mission.briefing)
        if mission.art:
            brief = Group(render_art(mission.art.strip("\n")), Text(""), brief)
        console.print(Panel(brief, title=f"[bold]{title}[/]",
                            border_style=color, padding=(1, 2)))
        console.print(Panel(Markdown(mission.explainer),
                            title="[bold]📚 New on the syllabus[/]",
                            subtitle=f"[dim]{mission.concept}[/]",
                            border_style="dim", padding=(1, 2)))
    objectives = "\n".join(f"- {o}" for o in mission.objectives)
    hosts = ", ".join(mission.hosts) if mission.hosts else "none (control node only)"
    console.print(Panel(
        Group(Markdown(objectives), Text(f"\nFleet for this mission: {hosts}", style="dim")),
        title="[bold]🎯 Objectives[/]", border_style=color, padding=(1, 2)))
    console.print("[dim]  quest check — validate   quest hint — get unstuck   "
                  "quest brief — reread   quest reset — clean fleet[/]\n")


def check_header(mission: Mission) -> None:
    console.print()
    console.print(Rule(f"[bold]quest check — mission {mission.label}[/]", style="dim"))


def check_result(r: CheckResult) -> None:
    """One verdict, printed as it lands — a playbook check can take minutes,
    and a silent spinner for the whole audit looks like a hang."""
    if r.passed:
        console.print(f"  [bold green]✓[/] {escape(r.desc)}")
    else:
        console.print(f"  [bold red]✗[/] {escape(r.desc)}")
        console.print(f"    [red]{escape(r.fail_msg)}[/]")
        if r.detail:
            console.print(f"    [dim]observed: {escape(r.detail)}[/]")


def check_summary(results: list[CheckResult]) -> bool:
    passed = sum(1 for r in results if r.passed)
    console.print()
    all_ok = passed == len(results)
    style = "bold green" if all_ok else "bold red"
    console.print(f"[{style}]{passed}/{len(results)} objectives verified[/]")
    return all_ok


def debrief(mission: Mission) -> None:
    color = act_color(mission.act)
    console.print()
    console.print(Panel(Markdown(mission.debrief),
                        title=f"[bold green]✅ MISSION {mission.label} COMPLETE — debrief[/]",
                        border_style=color, padding=(1, 2)))


def hint(mission: Mission, level: int) -> None:
    total = len(mission.hints)
    label = ["a nudge", "the concept", "a partial example", "extra help"][min(level - 1, 3)]
    console.print(Panel(Markdown(mission.hints[level - 1]),
                        title=f"[bold yellow]💡 Hint {level}/{total} — {label}[/]",
                        border_style="yellow", padding=(1, 2)))
    if level < total:
        console.print("[dim]  Still stuck? `quest hint` again for more.[/]")
    else:
        console.print("[dim]  That's every hint there is. You've got this.[/]")


def solution(mission: Mission) -> None:
    console.print(Panel(Markdown(mission.solution),
                        title=f"[bold]📖 Reference solution — mission {mission.label}[/]",
                        border_style="green", padding=(1, 2)))


def campaign_map(missions: list[Mission], state) -> None:
    banner()
    current_act = None
    for m in missions:
        if m.act != current_act:
            current_act = m.act
            console.print(Rule(f"[bold {act_color(m.act)}]{ACT_NAMES[m.act]}[/]",
                               style=act_color(m.act)))
        if state.is_complete(m.id):
            mark, style = "✓", "green"
        elif m.id == state.current:
            mark, style = "▶", "bold bright_white"
        else:
            mark, style = "·", "dim"
        title = m.title if (state.is_complete(m.id) or m.id == state.current) else "???"
        console.print(f"  [{style}]{mark} {m.label}  {title}[/]")
    console.print()


def status(missions: list[Mission], state, current: Mission | None) -> None:
    done = len(state.completed)
    total = len(missions)
    bar_len = 30
    filled = int(bar_len * done / total)
    bar = "█" * filled + "░" * (bar_len - filled)
    console.print()
    console.print(f"  [bold]Campaign progress[/]  [{act_color(current.act if current else 1)}]{bar}[/] {done}/{total}")
    if current:
        hints = state.hints_revealed(current.id)
        console.print(f"  [bold]Current mission[/]    {current.label} — {current.title}"
                      f"  [dim](hints used: {hints}/{len(current.hints)})[/]")
        console.print(f"  [bold]Fleet[/]              {', '.join(current.hosts) or 'none'}")
    else:
        console.print("  [bold green]Campaign complete. Nimbus Labs has never been so boring. 🎓[/]")
    console.print(f"  [bold]Workspace[/]          {state.workspace}")
    console.print()


def fleet_table(hosts: list[str]) -> None:
    from . import config
    registry = config.host_registry()
    table = Table(title="Nimbus fleet (this mission)", border_style="dim")
    table.add_column("host")
    table.add_column("ssh")
    table.add_column("http")
    table.add_column("groups")
    for h in hosts:
        info = registry[h]
        table.add_row(
            h,
            f"ssh -p {info['ssh_port']} {config.MANAGED_USER}@127.0.0.1",
            f"http://127.0.0.1:{info['http_port']}" if info.get("http_port") else "—",
            ", ".join(info["groups"]),
        )
    console.print(table)
    console.print(f"[dim]  key: {config.ssh_key()}  (user {config.MANAGED_USER!r}, passwordless sudo)[/]")
