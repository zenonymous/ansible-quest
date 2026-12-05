"""Campaign state: a single JSON file under QUEST_HOME, resumable across reboots."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import config

STATE_VERSION = 1


@dataclass
class State:
    current: str | None = None          # mission id, None = campaign not started
    completed: dict = field(default_factory=dict)   # mission id -> {passed_at, hints_used}
    hints: dict = field(default_factory=dict)       # mission id -> levels revealed (int)
    env_mission: str | None = None      # mission id the running containers belong to
    workspace: str = ""
    started_at: float = 0.0

    @classmethod
    def load(cls) -> "State":
        path = config.state_file()
        if not path.exists():
            return cls(workspace=str(config.default_workspace()))
        data = json.loads(path.read_text())
        if not isinstance(data, dict):
            raise ValueError(f"expected a JSON object, found {type(data).__name__}")
        return cls(
            current=data.get("current"),
            completed=data.get("completed", {}),
            hints=data.get("hints", {}),
            env_mission=data.get("env_mission"),
            workspace=data.get("workspace") or str(config.default_workspace()),
            started_at=data.get("started_at", 0.0),
        )

    def save(self) -> None:
        path = config.state_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": STATE_VERSION,
            "current": self.current,
            "completed": self.completed,
            "hints": self.hints,
            "env_mission": self.env_mission,
            "workspace": self.workspace,
            "started_at": self.started_at,
        }
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2))
        tmp.replace(path)

    # -- convenience -----------------------------------------------------

    @property
    def workspace_path(self) -> Path:
        return Path(self.workspace).expanduser()

    def is_complete(self, mission_id: str) -> bool:
        return mission_id in self.completed

    def mark_complete(self, mission_id: str) -> None:
        self.completed[mission_id] = {
            "passed_at": time.time(),
            "hints_used": self.hints.get(mission_id, 0),
        }

    def hints_revealed(self, mission_id: str) -> int:
        return self.hints.get(mission_id, 0)

    def reveal_hint(self, mission_id: str) -> int:
        n = self.hints.get(mission_id, 0) + 1
        self.hints[mission_id] = n
        return n
