"""Container orchestration for the Nimbus Labs 'fleet'.

Each mission declares which hosts it needs; we generate a docker compose file
with one systemd-enabled Debian container per host, publish each container's
sshd on a stable localhost port, and inject the learner's quest SSH key.
Containers are disposable; the learner's workspace is never touched here.
"""

from __future__ import annotations

import hashlib
import shlex
import subprocess
import time
from pathlib import Path

import yaml

from . import config
from .missions import Mission


class DockerError(Exception):
    pass


class DockerTimeout(DockerError):
    """A docker command, or a command inside a container, ran out of time."""


def _run(cmd: list[str], timeout: int = 180, check: bool = True) -> subprocess.CompletedProcess:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                              encoding="utf-8", errors="replace")
    except FileNotFoundError as e:
        raise DockerError(f"command not found: {cmd[0]} — is Docker installed?") from e
    except subprocess.TimeoutExpired as e:
        raise DockerTimeout(f"timed out: {' '.join(cmd)}") from e
    if check and proc.returncode != 0:
        raise DockerError(
            f"command failed ({proc.returncode}): {' '.join(cmd)}\n{proc.stderr.strip()}")
    return proc


def docker_available() -> tuple[bool, str]:
    try:
        proc = _run(["docker", "info", "--format", "{{.ServerVersion}}"], timeout=20, check=False)
    except DockerError as e:
        return False, str(e)
    if proc.returncode != 0:
        return False, proc.stderr.strip() or "docker info failed — is the daemon running?"
    return True, proc.stdout.strip()


def image_exists() -> bool:
    proc = _run(["docker", "image", "inspect", config.BASE_IMAGE], timeout=30, check=False)
    return proc.returncode == 0


def image_recipe() -> str:
    """Fingerprint of the files the base image is built from. setup.sh stores
    it on the image as a label. Empty if the files aren't there."""
    source = Path(__file__).resolve().parents[2] / "docker"
    files = sorted(p for p in source.glob("*") if p.is_file())
    if not files:
        return ""
    h = hashlib.sha256()
    for p in files:
        h.update(f"{p.name}\0{p.stat().st_size}\0".encode() + p.read_bytes())
    return h.hexdigest()


def image_outdated() -> bool:
    """True if the base image exists but was built from other files than the
    ones in this install: someone updated with git and skipped setup.sh."""
    proc = _run(["docker", "image", "inspect", "--format",
                 '{{index .Config.Labels "quest.recipe"}}', config.BASE_IMAGE],
                timeout=30, check=False)
    recipe = image_recipe()
    return proc.returncode == 0 and bool(recipe) and proc.stdout.strip() != recipe


def container_name(host: str) -> str:
    return config.CONTAINER_PREFIX + host


# Runs $2 for at most $1 seconds *inside* the container. Killing `docker exec`
# from outside only kills the client: the command would carry on and change the
# server underneath the checks that come after it.
#
# `timeout` asks nicely first, so a command can clean up in an EXIT trap, and
# kills its process group 5s later. What's left after that is in groups of its
# own (a nested `timeout`), hence the session sweep:
# every `docker exec` is its own session.
_LIMITED = """\
timeout -k 5 "$1" bash -c "$2"; rc=$?
if [ $SECONDS -ge "$1" ] && { [ $rc -eq 124 ] || [ $rc -eq 137 ]; }; then
    kill -KILL $(pgrep -s 0 | grep -vx $$) 2>/dev/null
    exit 124
fi
exit $rc
"""
_EXEC_GRACE = 20    # for the clean-up above, before giving up on docker itself


def docker_exec(host: str, cmd: str, timeout: int = 60,
                user: str = "root") -> subprocess.CompletedProcess:
    """Run a shell command inside a fleet container. Used by mission setup and
    by the validator, so checks never depend on the learner's SSH config.

    Raises DockerTimeout when `timeout` runs out, and DockerError if the server
    isn't there: a command that failed did run. After Ctrl-C the command is
    left to finish within that limit: some checks stop a service and put it
    back, and stopping them halfway would leave it off."""
    started = time.monotonic()
    too_slow = DockerTimeout(f"{host}: a command took longer than {timeout}s")
    try:
        proc = _run(
            ["docker", "exec", "-u", user, container_name(host),
             "bash", "-c", _LIMITED, "quest", str(timeout), cmd],
            timeout=timeout + _EXEC_GRACE, check=False,
        )
    except DockerTimeout:
        raise too_slow from None
    # 124 alone is not proof: the command may use `timeout` itself
    if proc.returncode == 124 and time.monotonic() - started >= timeout:
        raise too_slow
    # `docker exec` exits 1 when there is no such server, which looks like an
    # answer: "the file isn't there". Only believe a failure from a live one.
    if proc.returncode != 0 and not _is_up(host):
        raise DockerError(f"{host} is not running "
                          f"(try: docker logs {container_name(host)}, or `quest reset`)")
    return proc


def _is_up(host: str) -> bool:
    proc = _run(["docker", "inspect", "--format", "{{.State.Running}}",
                 container_name(host)], timeout=30, check=False)
    return proc.returncode == 0 and proc.stdout.strip() == "true"


def compose_spec(hosts: list[str]) -> dict:
    registry = config.host_registry()
    services: dict[str, dict] = {}
    for host in hosts:
        info = registry[host]
        ports = [f"127.0.0.1:{info['ssh_port']}:22"]
        if info.get("http_port"):
            ports.append(f"127.0.0.1:{info['http_port']}:80")
        services[host] = {
            "image": config.BASE_IMAGE,
            "container_name": container_name(host),
            "hostname": host,
            # systemd as PID 1 needs these; this is a learning fleet on your
            # own machine, so privileged is an acceptable trade.
            "privileged": True,
            "cgroup": "host",
            "tmpfs": ["/run", "/run/lock", "/tmp"],
            "stop_signal": "SIGRTMIN+3",
            "ports": ports,
            "networks": ["quest_net"],
            "labels": {
                "quest.managed": "true",
                "quest.host": host,
                "quest.groups": ",".join(info["groups"]),
                # whose fleet this is: container names and ports are global, so
                # this is the only way to tell a learner's live fleet from one
                # an autoplay run (different QUEST_HOME) left behind
                "quest.home": str(config.quest_home()),
            },
        }
    return {
        "name": config.COMPOSE_PROJECT,
        "services": services,
        "networks": {"quest_net": {"name": config.NETWORK_NAME}},
    }


def write_compose(hosts: list[str]) -> Path:
    path = config.compose_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(compose_spec(hosts), sort_keys=False))
    return path


_compose_base: list[str] | None = None


def _compose_cmd() -> list[str]:
    """Prefer the `docker compose` plugin; fall back to the standalone
    `docker-compose` binary (common on Debian hosts using distro packages)."""
    global _compose_base
    if _compose_base is None:
        probe = _run(["docker", "compose", "version"], timeout=20, check=False)
        if probe.returncode == 0:
            _compose_base = ["docker", "compose"]
        else:
            try:
                probe = _run(["docker-compose", "version"], timeout=20, check=False)
                ok = probe.returncode == 0
            except DockerError:
                ok = False
            if not ok:
                raise DockerError(
                    "neither `docker compose` (plugin) nor `docker-compose` works — "
                    "install docker-compose-plugin (Docker CE repo) or docker-compose")
            _compose_base = ["docker-compose"]
    return _compose_base


def _compose(args: list[str], timeout: int = 300) -> subprocess.CompletedProcess:
    return _run(
        _compose_cmd() + ["-p", config.COMPOSE_PROJECT,
                          "-f", str(config.compose_file())] + args,
        timeout=timeout,
    )


def down() -> None:
    if config.compose_file().exists():
        _compose(["down", "-v", "--remove-orphans"], timeout=300)
    # A crashed run — or one from a different QUEST_HOME, as under autoplay —
    # leaves containers behind that no compose file here describes. Their names
    # are fixed, so the next `up` would silently adopt them, dirty state and
    # all. Sweep by label so a fleet always starts from a clean slate.
    stale = _run(["docker", "ps", "-aq", "--filter", "label=quest.managed=true"],
                 timeout=30, check=False).stdout.split()
    if stale:
        _run(["docker", "rm", "-f", *stale], timeout=120, check=False)


def running_fleet() -> dict[str, str]:
    """Running quest hosts -> the QUEST_HOME that owns each ('' when the
    container predates the quest.home label). Raises DockerError if Docker
    cannot be asked: an empty answer must mean "nothing running", never
    "could not look" — callers rebuild fleets on an empty answer."""
    proc = _run(
        ["docker", "ps", "--filter", "label=quest.managed=true", "--format",
         "{{.Label \"quest.host\"}}\t{{.State}}\t{{.Label \"quest.home\"}}"],
        timeout=30,
    )
    fleet = {}
    for line in proc.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) == 3 and parts[1] == "running" and parts[0]:
            fleet[parts[0]] = parts[2]
    return fleet


def running_hosts(home: Path | None = None, legacy: bool = False) -> set[str]:
    """Hosts with a running container. With `home`, only that QUEST_HOME's —
    plus, with `legacy`, containers with no owner label at all (a fleet built
    before the label existed; autoplay always labels its own)."""
    fleet = running_fleet()
    if home is None:
        return set(fleet)
    owners = {str(home)} | ({""} if legacy else set())
    return {h for h, owner in fleet.items() if owner in owners}


def _wait_ready(host: str, timeout: int = 90) -> None:
    """Wait until systemd is up and sshd is answering inside the container."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        proc = docker_exec(host, "systemctl is-active ssh", timeout=15)
        if proc.returncode == 0 and proc.stdout.strip() == "active":
            return
        time.sleep(1.5)
    raise DockerError(
        f"{host}: sshd did not come up within {timeout}s "
        f"(try: docker logs {container_name(host)})")


def _inject_key(host: str) -> None:
    pub = config.ssh_key().with_suffix(".pub")
    if not pub.exists():
        raise DockerError(f"missing SSH key {pub} — run setup.sh first")
    key = pub.read_text().strip()
    user = config.MANAGED_USER
    cmd = (
        f"install -d -m 700 -o {user} -g {user} /home/{user}/.ssh && "
        f"printf '%s\\n' {shlex.quote(key)} > /home/{user}/.ssh/authorized_keys && "
        f"chown {user}:{user} /home/{user}/.ssh/authorized_keys && "
        f"chmod 600 /home/{user}/.ssh/authorized_keys"
    )
    proc = docker_exec(host, cmd)
    if proc.returncode != 0:
        raise DockerError(f"{host}: could not install SSH key: {proc.stderr.strip()}")


def provision(mission: Mission, workspace: Path, on_progress=None) -> None:
    """Bring up a clean fleet for `mission` and apply its setup steps.

    Always recreates the containers (clean slate per mission / per reset).
    Also materializes the mission's workspace story props, without ever
    overwriting a file the learner already has.
    """
    def progress(msg: str) -> None:
        if on_progress:
            on_progress(msg)

    if not image_exists():
        raise DockerError(
            f"base image {config.BASE_IMAGE} not found — run ./setup.sh first")

    progress("recreating the fleet…")
    down()
    if mission.hosts:
        write_compose(mission.hosts)
        _compose(["up", "-d"], timeout=300)
        for host in mission.hosts:
            progress(f"waiting for {host} (systemd + sshd)…")
            _wait_ready(host)
            _inject_key(host)
        for step in mission.setup:
            progress(f"seeding scenario on {step['host']}…")
            proc = docker_exec(step["host"], step["cmd"], timeout=180)
            if proc.returncode != 0:
                raise DockerError(
                    f"mission setup failed on {step['host']}: {step['cmd']}\n"
                    f"{proc.stderr.strip()}")

    workspace.mkdir(parents=True, exist_ok=True)
    for rel, content in mission.workspace_files.items():
        target = workspace / rel
        if not target.exists():  # never clobber the learner's work
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)


def nuke() -> None:
    """Remove all quest containers, network, and the base image."""
    down()
    # catch strays even if the compose file is gone
    proc = _run(["docker", "ps", "-aq", "--filter", "label=quest.managed=true"],
                timeout=30, check=False)
    ids = proc.stdout.split()
    if ids:
        _run(["docker", "rm", "-f"] + ids, timeout=120, check=False)
    _run(["docker", "network", "rm", config.NETWORK_NAME], timeout=30, check=False)
    _run(["docker", "rmi", config.BASE_IMAGE], timeout=60, check=False)
