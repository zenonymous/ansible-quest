"""Mission loading and schema validation.

Missions are pure data: one YAML file per mission under data/missions/act<N>/.
The engine never needs code changes to add or tweak a mission.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import config

REQUIRED_FIELDS = [
    "id", "act", "n", "title", "concept", "hosts",
    "briefing", "explainer", "objectives", "hints", "checks",
    "solution", "debrief",
]

# Every check type, with the keys its validator cannot run without. A tuple
# means "any one of these". This table is the source of truth: CHECK_TYPES is
# derived from it, and checks.py must provide exactly one handler per entry.
CHECK_REQUIRED: dict[str, tuple] = {
    # state on managed hosts (via docker exec — independent of the learner's SSH setup)
    "pkg": ("pkg",),
    "service_active": ("service",),
    "service_enabled": ("service",),
    "user": ("user",),
    "user_in_group": ("user", "group"),
    "file_exists": ("path",),
    "file_absent": ("path",),
    "file_contains": ("path", ("pattern", "patterns")),
    "file_not_contains": ("path", ("pattern", "patterns")),
    "file_stat": ("path", ("mode", "owner", "group")),
    "port": ("port",),
    "http": (("status", "contains", "header_regex", "header_not_regex"),),
    "command": ("cmd", "expect"),
    "dynamic_file_contains": ("path", "pairs"),
    # state / process on the control node (run in the learner's workspace)
    "local_file_exists": ("path",),
    "local_file_contains": ("path", ("pattern", "patterns")),
    "local_command": ("cmd",),
    "workspace_scan_absent": ("pattern",),
    # process checks
    "ansible_ping": (),
    "playbook_idempotent": ("playbook",),
}

CHECK_TYPES = set(CHECK_REQUIRED)

# Further keys a validator reads. Anything outside required + optional is
# rejected: validators ignore keys they don't know, so a typo would silently
# drop the assertion it was meant to make and the check could never fail.
CHECK_OPTIONAL: dict[str, set[str]] = {
    "user": {"shell"},
    "http": {"url"},
    "command": {"timeout", "user"},
    "local_command": {"expect", "timeout"},
    "workspace_scan_absent": {"exclude"},
    "ansible_ping": {"inventory", "pattern"},
    "playbook_idempotent": {"inventory", "extra_args", "timeout"},
}
# guard: true marks a check that is meant to pass before the player starts and
# only fails if they break something. Autoplay rejects any other early pass.
COMMON_KEYS = {"id", "desc", "type", "fail", "guard"}
EXPECT_KEYS = {"rc", "stdout_contains", "stdout_regex", "stdout_not_regex"}

# checks that address a managed host and therefore need host/hosts
HOST_CHECKS = {
    "pkg", "service_active", "service_enabled", "user", "user_in_group",
    "file_exists", "file_absent", "file_contains", "file_not_contains",
    "file_stat", "port", "http", "command", "dynamic_file_contains",
}


class MissionError(Exception):
    pass


def _allowed_keys(ctype: str) -> set[str]:
    keys = COMMON_KEYS | CHECK_OPTIONAL.get(ctype, set())
    for need in CHECK_REQUIRED[ctype]:
        keys |= set(need) if isinstance(need, tuple) else {need}
    return keys | ({"host", "hosts"} if ctype in HOST_CHECKS else set())


def _validate_assertions(c: dict, where: str) -> None:
    """Reject a check that loads but cannot do its job: misspelled keys, an
    `expect:` that expects nothing, a regex that does not compile."""
    unknown = set(c) - _allowed_keys(c["type"])
    if unknown:
        raise MissionError(f"{where}: unknown keys {sorted(unknown)}")
    if c.get("guard", True) is not True:
        raise MissionError(f"{where}: guard: can only be true (leave it out otherwise)")
    expect = c.get("expect", {})
    if "expect" in c:
        if not isinstance(expect, dict) or not expect:
            raise MissionError(f"{where}: expect: must be a non-empty mapping")
        if set(expect) - EXPECT_KEYS:
            raise MissionError(
                f"{where}: unknown expect keys {sorted(set(expect) - EXPECT_KEYS)}")
        for key, value in expect.items():
            if value in (None, "", []):
                raise MissionError(f"{where}: expect.{key} is empty")
    if "patterns" in c and not isinstance(c["patterns"], list):
        raise MissionError(f"{where}: patterns: must be a list (use pattern: for one)")
    regexes = [*c.get("patterns", []), expect.get("stdout_regex"),
               expect.get("stdout_not_regex"), c.get("header_regex"),
               c.get("header_not_regex"), c.get("contains")]
    if c["type"] != "ansible_ping":  # there, pattern: is an Ansible host pattern
        regexes.append(c.get("pattern"))
    for regex in regexes:
        if regex is None:
            continue
        try:
            re.compile(regex)
        except (re.error, TypeError) as e:
            raise MissionError(f"{where}: bad regex {regex!r}: {e}") from e


@dataclass
class Mission:
    id: str
    act: int
    n: int
    title: str
    concept: str
    hosts: list[str]
    briefing: str
    explainer: str
    objectives: list[str]
    hints: list[str]
    checks: list[dict]
    solution: str
    debrief: str
    art: str = ""                                            # decorative header (see ui.render_art)
    setup: list[dict] = field(default_factory=list)          # docker exec cmds after fresh env
    workspace_files: dict[str, str] = field(default_factory=dict)  # story props dropped in workspace
    autoplay: dict = field(default_factory=dict)             # executable reference solution (tests)
    path: Path | None = None

    @property
    def label(self) -> str:
        return f"{self.act}.{self.n}"

    def fleet_fingerprint(self) -> str:
        """Identifies how this mission's servers are staged. If an update
        changes it, servers built before the update no longer match the checks.
        Text, hints and checks are left out: changing those needs no rebuild."""
        registry = config.host_registry()
        staged = [{h: registry[h] for h in self.hosts}, self.setup,
                  sorted(self.workspace_files)]
        return hashlib.sha256(json.dumps(staged, sort_keys=True).encode()).hexdigest()[:16]


def _validate(data: dict, path: Path) -> None:
    missing = [f for f in REQUIRED_FIELDS if f not in data]
    if missing:
        raise MissionError(f"{path}: missing fields {missing}")
    if not isinstance(data["hosts"], list):
        raise MissionError(f"{path}: hosts must be a list")
    registry = config.host_registry()
    for h in data["hosts"]:
        if h not in registry:
            raise MissionError(f"{path}: unknown host {h!r} (not in hosts.yaml)")
    if not isinstance(data["hints"], list) or not (1 <= len(data["hints"]) <= 4):
        raise MissionError(f"{path}: hints must be a list of 1-4 progressive hints")
    if not isinstance(data["checks"], list) or not data["checks"]:
        raise MissionError(f"{path}: checks must be a non-empty list")
    seen_ids: set[str] = set()
    for c in data["checks"]:
        for f in ("id", "desc", "type", "fail"):
            if f not in c:
                raise MissionError(f"{path}: check {c.get('id', '?')} missing field {f!r}")
        if c["type"] not in CHECK_TYPES:
            raise MissionError(f"{path}: check {c['id']}: unknown type {c['type']!r}")
        if c["id"] in seen_ids:
            raise MissionError(f"{path}: duplicate check id {c['id']!r}")
        seen_ids.add(c["id"])
        # A missing key would otherwise only surface mid-game, as a
        # "validator error: 'pkg'" on a check the learner cannot fix.
        for need in CHECK_REQUIRED[c["type"]]:
            options = need if isinstance(need, tuple) else (need,)
            if not any(c.get(o) not in (None, "", []) for o in options):
                raise MissionError(
                    f"{path}: check {c['id']} ({c['type']}): needs "
                    + " or ".join(f"{o}:" for o in options))
        _validate_assertions(c, f"{path}: check {c['id']} ({c['type']})")
        if c["type"] == "dynamic_file_contains":
            for pair in c["pairs"]:
                if not isinstance(pair, dict) or not {"shell", "template"} <= set(pair):
                    raise MissionError(
                        f"{path}: check {c['id']}: each pair needs shell: and template:")
        if c["type"] in HOST_CHECKS:
            hosts = c.get("hosts") or ([c["host"]] if c.get("host") else None)
            if not hosts:
                raise MissionError(f"{path}: check {c['id']}: needs host: or hosts:")
            if not isinstance(hosts, list):
                raise MissionError(
                    f"{path}: check {c['id']}: hosts: must be a list (use host: for one)")
            for h in hosts:
                if h != "all" and h not in data["hosts"]:
                    raise MissionError(
                        f"{path}: check {c['id']}: host {h!r} not in mission hosts")
    for s in data.get("setup", []):
        if "host" not in s or "cmd" not in s:
            raise MissionError(f"{path}: setup entries need host: and cmd:")
        if s["host"] not in data["hosts"]:
            raise MissionError(f"{path}: setup host {s['host']!r} not in mission hosts")


def _load_file(path: Path) -> Mission:
    with open(path) as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise MissionError(f"{path}: not a mapping")
    _validate(data, path)
    return Mission(
        id=data["id"],
        act=int(data["act"]),
        n=int(data["n"]),
        title=data["title"],
        concept=data["concept"],
        hosts=list(data["hosts"]),
        briefing=data["briefing"],
        explainer=data["explainer"],
        objectives=list(data["objectives"]),
        hints=list(data["hints"]),
        checks=list(data["checks"]),
        solution=data["solution"],
        debrief=data["debrief"],
        art=data.get("art", ""),
        setup=list(data.get("setup", [])),
        workspace_files=dict(data.get("workspace_files", {})),
        autoplay=dict(data.get("autoplay", {})),
        path=path,
    )


def load_all(missions_dir: Path | None = None) -> list[Mission]:
    """All missions, ordered by (act, n). Raises MissionError on any bad file."""
    root = missions_dir or (config.data_dir() / "missions")
    missions: list[Mission] = []
    for path in sorted(root.glob("act*/*.yaml")):
        missions.append(_load_file(path))
    missions.sort(key=lambda m: (m.act, m.n))
    ids = [m.id for m in missions]
    if len(ids) != len(set(ids)):
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        raise MissionError(f"duplicate mission ids: {dupes}")
    if not missions:
        raise MissionError(f"no missions found under {root}")
    return missions


def by_id(missions: list[Mission], mission_id: str) -> Mission:
    for m in missions:
        if m.id == mission_id:
            return m
    raise MissionError(f"unknown mission id {mission_id!r}")


def next_unplayed(missions: list[Mission], completed, after: str | None = None) -> Mission | None:
    """The next mission not yet passed: first those following `after`, then any
    earlier one (an update may add a mission to an act the player finished)."""
    start = [m.id for m in missions].index(after) + 1 if after else 0
    for m in missions[start:] + missions[:start]:
        if m.id not in completed:
            return m
    return None
