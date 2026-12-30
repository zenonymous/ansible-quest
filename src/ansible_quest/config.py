"""Paths and constants for Ansible Quest.

Everything the engine writes lives under QUEST_HOME (default ~/.ansible-quest).
That variable is internal, for the tests: the missions name the default path.
The learner's playbook workspace (default ~/nimbus) is sacred: the engine
creates it and drops story props into it, but resets never delete anything
the learner wrote.
"""

from __future__ import annotations

import os
from pathlib import Path

import yaml


def quest_home() -> Path:
    return Path(os.environ.get("QUEST_HOME", str(Path.home() / ".ansible-quest")))


def state_file() -> Path:
    return quest_home() / "state.json"


def keys_dir() -> Path:
    return quest_home() / "keys"


def ssh_key() -> Path:
    return keys_dir() / "id_ed25519"


def env_dir() -> Path:
    """Where the generated docker-compose file for the current mission lives."""
    return quest_home() / "env"


def compose_file() -> Path:
    return env_dir() / "docker-compose.yml"


def default_workspace() -> Path:
    return Path(os.environ.get("QUEST_WORKSPACE", str(Path.home() / "nimbus")))


def data_dir() -> Path:
    return Path(__file__).parent / "data"


COMPOSE_PROJECT = "ansible-quest"
BASE_IMAGE = "ansible-quest-base:latest"
CONTAINER_PREFIX = "quest-"
NETWORK_NAME = "quest_net"
MANAGED_USER = "deploy"

_hosts_cache: dict | None = None


def host_registry() -> dict[str, dict]:
    """Global host registry: stable name -> {ssh_port, http_port?, groups}.

    Ports are stable for the whole campaign so inventories written in Act 1
    keep working in Act 6.
    """
    global _hosts_cache
    if _hosts_cache is None:
        with open(data_dir() / "hosts.yaml") as f:
            _hosts_cache = yaml.safe_load(f)
    return _hosts_cache
