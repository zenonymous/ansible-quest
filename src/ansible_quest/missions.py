"""Mission loading and schema validation.

Missions are pure data: one YAML file per mission under data/missions/act<N>/.
The engine never needs code changes to add or tweak a mission.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import config

REQUIRED_FIELDS = [
    "id", "act", "n", "title", "concept", "hosts",
    "briefing", "explainer", "objectives", "hints", "checks",
    "solution", "debrief",
]

CHECK_TYPES = {
    # state on managed hosts (via docker exec — independent of the learner's SSH setup)
    "pkg", "service_active", "service_enabled", "user", "user_in_group",
    "file_exists", "file_absent", "file_contains", "file_not_contains",
    "file_stat", "port", "http", "command", "dynamic_file_contains",
    # state / process on the control node (run in the learner's workspace)
    "local_file_exists", "local_file_contains", "local_command",
    "workspace_scan_absent",
    # process checks
    "ansible_ping", "playbook_idempotent",
}

# checks that address a managed host and therefore need host/hosts
HOST_CHECKS = {
    "pkg", "service_active", "service_enabled", "user", "user_in_group",
    "file_exists", "file_absent", "file_contains", "file_not_contains",
    "file_stat", "port", "http", "command", "dynamic_file_contains",
}


class MissionError(Exception):
    pass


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
        if c["type"] in HOST_CHECKS:
            hosts = c.get("hosts") or ([c["host"]] if c.get("host") else None)
            if not hosts:
                raise MissionError(f"{path}: check {c['id']}: needs host: or hosts:")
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


def next_after(missions: list[Mission], mission_id: str) -> Mission | None:
    ids = [m.id for m in missions]
    i = ids.index(mission_id)
    return missions[i + 1] if i + 1 < len(missions) else None
