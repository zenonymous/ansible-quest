#!/usr/bin/env bash
# Ansible Quest one-command installer.
#   ./setup.sh            install everything + smoke test
#   ./setup.sh --no-smoke skip the smoke test
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Only the tests move QUEST_HOME: the missions tell players to use the SSH key
# under ~/.ansible-quest. See CONTRIBUTING.md.
QUEST_HOME="${QUEST_HOME:-$HOME/.ansible-quest}"
VENV="$QUEST_HOME/venv"
BIN_DIR="${QUEST_BIN_DIR:-$HOME/.local/bin}"
IMAGE="ansible-quest-base:latest"
SMOKE=1
[[ "${1:-}" == "--no-smoke" ]] && SMOKE=0

say()  { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
fail() { printf '\033[1;31mERROR:\033[0m %s\n' "$*" >&2; exit 1; }

# --- prerequisites ---------------------------------------------------------

say "Checking prerequisites"

if ! command -v docker >/dev/null 2>&1; then
    cat >&2 <<'EOF'
Docker is not installed. Install it with (requires sudo):

  Debian 13:  sudo apt-get update && sudo apt-get install -y docker.io docker-compose
              (or Docker's official repo: docker-ce + docker-compose-plugin)
  Ubuntu:     sudo apt-get update && sudo apt-get install -y docker.io docker-compose-v2

Then:         sudo usermod -aG docker "$USER"    # and log out and back in

If this host is a Proxmox LXC container: the container needs
features: nesting=1 (and the fleet's privileged systemd containers work
best in a privileged LXC) — see README "Running inside a Proxmox LXC".

Re-run ./setup.sh afterwards.
EOF
    exit 1
fi
docker info >/dev/null 2>&1 || fail "docker is installed but the daemon is unreachable.
If you just added yourself to the docker group, log out and back in.
If this is an LXC container, check nesting is enabled (see README).
(Check: docker info)"
if docker compose version >/dev/null 2>&1; then
    :
elif command -v docker-compose >/dev/null 2>&1 && docker-compose version >/dev/null 2>&1; then
    say "Using standalone docker-compose (no 'docker compose' plugin found)"
else
    fail "no compose available. Debian 13: sudo apt-get install -y docker-compose
Ubuntu: sudo apt-get install -y docker-compose-v2"
fi

PYTHON=""
for candidate in python3.14 python3.13 python3.12 python3.11 python3.10 python3; do
    if command -v "$candidate" >/dev/null 2>&1; then
        if "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)'; then
            PYTHON="$(command -v "$candidate")"
            break
        fi
    fi
done
[[ -n "$PYTHON" ]] || fail "need Python >= 3.10 (found none). On Ubuntu: sudo apt-get install -y python3 python3-venv"
"$PYTHON" -m venv --help >/dev/null 2>&1 || fail "python venv module missing. On Ubuntu: sudo apt-get install -y python3-venv"
# Debian/Ubuntu split ensurepip out of the stdlib; without it 'venv' still runs
# but produces a venv with no pip in it.
"$PYTHON" -c 'import ensurepip' >/dev/null 2>&1 || fail "python ensurepip module missing, so the venv would have no pip.
Debian 13:  sudo apt-get install -y python3-venv
Ubuntu:     sudo apt-get install -y python3-venv"
say "Using $PYTHON"
TESTED_PYTHON=1
if ! "$PYTHON" -c 'import sys; sys.exit(0 if sys.version_info >= (3,13) else 1)'; then
    TESTED_PYTHON=0
    say "Note: this is $("$PYTHON" --version). The tools the missions are tested with need Python 3.13,
    so you will get older ones. Most of the game should work, but some missions may not."
fi

# --- venv: quest CLI + ansible + tooling ------------------------------------

say "Creating venv at $VENV (quest CLI, Ansible, ansible-lint, molecule)"
mkdir -p "$QUEST_HOME"
# An interrupted run leaves the venv directory in place but half-built (python
# symlinks, no pip). Key off pip, not the directory, and rebuild if it's absent.
if [[ ! -x "$VENV/bin/pip" ]]; then
    if [[ -d "$VENV" ]]; then
        [[ -f "$VENV/pyvenv.cfg" ]] || fail "$VENV exists but is not a venv (no pyvenv.cfg).
Move it aside and re-run ./setup.sh"
        say "Found an incomplete venv at $VENV — rebuilding it"
        rm -rf "$VENV"
    fi
    "$PYTHON" -m venv "$VENV" || fail "could not create the venv at $VENV (see the error above)"
    [[ -x "$VENV/bin/pip" ]] || fail "venv was created at $VENV but has no pip.
Debian 13:  sudo apt-get install -y python3-venv"
fi
"$VENV/bin/pip" install --quiet --upgrade pip
# constraints.txt is the toolchain the full campaign was last verified against.
# It can only be honoured where those releases exist for this Python, so an
# install that cannot satisfy it falls back to whatever pip resolves — loudly,
# because that is exactly the situation in which a late-act mission may break.
if [[ "${QUEST_UNPINNED:-0}" == 1 ]]; then
    say "QUEST_UNPINNED=1 — installing the newest tool versions pip resolves"
    "$VENV/bin/pip" install --quiet --upgrade -e "$HERE[tooling]"
elif [[ "$TESTED_PYTHON" == 0 ]]; then
    "$VENV/bin/pip" install --quiet -e "$HERE[tooling]"    # constraints.txt cannot fit; said so above
elif ! "$VENV/bin/pip" install --quiet -c "$HERE/constraints.txt" -e "$HERE[tooling]"; then
    say "Could not install the verified tool versions (constraints.txt) on $("$PYTHON" --version)"
    say "Falling back to unpinned versions — run tests/e2e.sh all to check the campaign still passes"
    "$VENV/bin/pip" install --quiet -e "$HERE[tooling]"
fi

say "Linking CLI tools into $BIN_DIR"
mkdir -p "$BIN_DIR"
for tool in quest ansible ansible-playbook ansible-galaxy ansible-doc \
            ansible-vault ansible-inventory ansible-config ansible-console \
            ansible-lint molecule; do
    [[ -x "$VENV/bin/$tool" ]] && ln -sf "$VENV/bin/$tool" "$BIN_DIR/$tool"
done
# Reported at the very end, next to `quest start`, where it cannot scroll away.
ON_PATH=1
case ":$PATH:" in *":$BIN_DIR:"*) ;; *) ON_PATH=0;; esac

# --- SSH key the fleet trusts ------------------------------------------------

if [[ ! -f "$QUEST_HOME/keys/id_ed25519" ]]; then
    say "Generating fleet SSH key"
    mkdir -p "$QUEST_HOME/keys"
    ssh-keygen -q -t ed25519 -N '' -C 'ansible-quest' -f "$QUEST_HOME/keys/id_ed25519"
fi

# --- base image --------------------------------------------------------------

say "Building base image $IMAGE (Debian 13 + systemd + sshd)"
# The label lets the game notice an image built from another version's files.
RECIPE="$("$VENV/bin/python" -c 'from ansible_quest import docker_env; print(docker_env.image_recipe())')"
BUILD=(docker build -q -t "$IMAGE" --label "quest.recipe=$RECIPE" -f "$HERE/docker/Dockerfile.base" "$HERE/docker")
if ! "${BUILD[@]}" >/dev/null 2>&1; then
    # BuildKit copies the host's /etc/resolv.conf into the build sandbox as-is.
    # If the host's only nameserver is IPv6 (common on Proxmox/LXC), the sandbox
    # can't reach it and apt fails to resolve deb.debian.org -- even though
    # `docker run` works, because there Docker substitutes its own resolvers.
    # The host network gives the build the resolvers the host itself uses.
    say "Isolated build failed (likely DNS) — retrying on the host network"
    "${BUILD[@]}" --network=host >/dev/null || fail "could not build $IMAGE.
Re-run without -q to see the underlying error:
  docker build --network=host -t $IMAGE -f $HERE/docker/Dockerfile.base $HERE/docker"
fi

# --- smoke test --------------------------------------------------------------

if [[ "$SMOKE" == 1 ]]; then
    say "Smoke test: booting a throwaway server and pinging it with Ansible"
    NAME=quest-smoke
    docker rm -f "$NAME" >/dev/null 2>&1 || true
    # --cgroupns=host is `docker run`'s spelling of the compose fleet's
    # `cgroup: host` (docker_env.compose_spec) — same nested-systemd chain.
    docker run -d --name "$NAME" --privileged --cgroupns=host \
        --tmpfs /run --tmpfs /run/lock --tmpfs /tmp \
        -p 127.0.0.1:2299:22 "$IMAGE" >/dev/null
    cleanup() { docker rm -f "$NAME" >/dev/null 2>&1 || true; }
    trap cleanup EXIT

    for i in $(seq 1 60); do
        if docker exec "$NAME" systemctl is-active ssh >/dev/null 2>&1; then break; fi
        sleep 1
        [[ $i == 60 ]] && fail "smoke container's sshd never came up (docker logs $NAME)"
    done
    PUB="$(cat "$QUEST_HOME/keys/id_ed25519.pub")"
    docker exec "$NAME" bash -c "install -d -m700 -o deploy -g deploy /home/deploy/.ssh \
        && echo '$PUB' > /home/deploy/.ssh/authorized_keys \
        && chown deploy:deploy /home/deploy/.ssh/authorized_keys && chmod 600 /home/deploy/.ssh/authorized_keys"

    # Ansible's deprecation and interpreter warnings look like a problem in an
    # installer, so its output is only shown when the ping fails.
    if ! PING="$(ANSIBLE_HOST_KEY_CHECKING=False "$VENV/bin/ansible" all \
        -i '127.0.0.1,' -e 'ansible_port=2299 ansible_user=deploy' \
        --private-key "$QUEST_HOME/keys/id_ed25519" -m ping 2>&1)"; then
        printf '%s\n' "$PING" >&2
        fail "Ansible could not ping the smoke-test server over SSH (output above)"
    fi
    cleanup; trap - EXIT
    say "Smoke test passed: SSH + Ansible + systemd container all working"
fi

say "Verifying installation"
PATH="$BIN_DIR:$PATH" "$VENV/bin/quest" doctor || true

# `quest update` prints its own closing message.
[[ -z "${QUEST_UPDATING:-}" ]] || exit 0

printf '\n  ⚡ Ansible Quest is installed.\n\n'
if [[ "$ON_PATH" == 0 ]]; then
    cat <<EOF
     One step left: $BIN_DIR is not on your PATH yet, so your shell
     cannot find \`quest\` or \`ansible\`. Fix that with (bash):

         echo 'export PATH="$BIN_DIR:\$PATH"' >> ~/.bashrc && source ~/.bashrc

     Then start your first day at Nimbus Labs:
EOF
else
    echo "     Start your first day at Nimbus Labs:"
fi
printf '\n         quest start\n\n'
