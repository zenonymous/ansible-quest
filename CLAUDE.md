# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Ansible Quest is a terminal-native, story-driven game that teaches Ansible. The
learner plays an ops hire at "Nimbus Labs" across 12 acts / 68 missions. Every
mission is validated against **real state on real (containerized) servers** —
never by grading playbook text. The "servers" are Docker containers running
Debian 13 with systemd + sshd, published on stable localhost ports.

The target host is **Debian 13 (trixie)**, commonly a Proxmox LXC. That
environment is load-bearing, not incidental — see "Environment gotchas".

## Commands

```bash
./setup.sh                       # install: venv + CLI + base image + smoke test (idempotent, self-repairing)
./setup.sh --no-smoke            # skip the smoke test

tests/e2e.sh                     # fresh setup + unit tests + autoplay acts 1-2
tests/e2e.sh all                 # ... + autoplay ALL 68 missions (~30 min; the only full check)

# Unit tests (no Docker needed): schema, state machine, compose gen, check runners
~/.ansible-quest/venv/bin/python -m pytest tests -q
~/.ansible-quest/venv/bin/python -m pytest tests/test_engine.py::test_run_check_never_raises -q   # single test

# Autoplay a single mission (needs Docker): provision fleet, assert checks fail
# pre-solution, apply reference solution, assert all pass
~/.ansible-quest/venv/bin/python tests/autoplay.py --mission act5-05
~/.ansible-quest/venv/bin/python tests/autoplay.py --mission act3-02 --keep   # leave workspace+containers up to inspect
```

Use the venv interpreter at `~/.ansible-quest/venv/bin/python` for anything
that imports `ansible_quest` or drives Ansible — it has Ansible, ansible-lint,
and molecule installed. `QUEST_HOME` defaults to `~/.ansible-quest`.

## Architecture

**Missions are pure data.** One YAML file per mission under
`src/ansible_quest/data/missions/act<N>/NN_slug.yaml`. Filename orders the act.
The engine never changes to add a mission. Each file carries the story
(`briefing`/`explainer`/`debrief`), `objectives`, exactly 3 `hints`, the
`setup` (docker-exec commands to stage the scenario), `checks` (see below), a
decorative `art` header, a
human `solution`, and an **`autoplay`** block (`files:` + `commands:`) that is
the executable reference solution `tests/autoplay.py` runs. `missions.py`
loads and schema-validates all of these; `CHECK_REQUIRED` there is the source of
truth for valid check types and the keys each one needs; `checks._HANDLERS`
must have exactly one handler per entry. Keys a validator reads but does not
require go in `CHECK_OPTIONAL` — any other key is rejected, so a typo cannot
silently drop an assertion.

**The engine (`src/ansible_quest/`):**
- `cli.py` — the `quest` command: `start brief check hint status map reset
  stop solution env doctor update nuke` (+ internal advance). Story only advances on a
  passing `quest check`.
- `update.py` — `quest update`: checks out the newest `v*` tag and re-runs
  `setup.sh`, rolling back if that fails. It runs while its own files are being
  replaced, so it must not import anything after the checkout.
- `docker_env.py` — per-mission fleet lifecycle. Generates a docker-compose
  file from `data/hosts.yaml`, brings up one **privileged, systemd-PID-1**
  container per host, injects the quest SSH key, applies `setup`. `provision()`
  always recreates from a clean slate. Container names are `quest-<host>`,
  labeled `quest.managed=true`.
- `checks.py` — the validators. Two families: **remote** checks inspect
  container state via `docker exec` (`pkg`, `service_active`, `file_contains`,
  `http`, `command`, `dynamic_file_contains`, ...) so they can't be fooled and
  don't depend on the learner's SSH working; their time limit is enforced
  inside the container, with SIGTERM first so an `EXIT` trap can clean up, but a
  nested `timeout` then needs `--foreground`; **local/process** checks run
  against the learner's real artifacts in the workspace (`playbook_idempotent`
  runs their playbook twice and requires `changed=0`; `workspace_scan_absent`
  greps for a plaintext secret; `local_command`/`local_file_*`).
  They always get Ansible's results as JSON, whatever the learner's config says.
- `config.py` — constants (`BASE_IMAGE`, `CONTAINER_PREFIX`, `NETWORK_NAME`,
  `MANAGED_USER=deploy`) and all path resolution (keys off `QUEST_HOME` /
  `QUEST_WORKSPACE`; both env-overridable, but only for the tests: missions
  name `~/.ansible-quest/keys/id_ed25519`, so a moved `QUEST_HOME` needs a moved
  `HOME`, as autoplay does).
- `state.py` — progress in `$QUEST_HOME/state.json`. `data/hosts.yaml` — the
  host registry (stable SSH/HTTP ports + group labels, constant across the
  whole campaign so an Act 1 inventory still resolves in Act 6).

**The learner's workspace is `~/nimbus/`** (or `$QUEST_WORKSPACE`) and it is
**stateful across the campaign**: each mission inherits the inventories,
`ansible.cfg`, roles, and `group_vars` the previous ones built. `quest reset`
rebuilds containers but never touches workspace files.

**`docker/`** — `Dockerfile.base` (Debian 13 + systemd + sshd + `deploy` user
+ **`ansible-core` and `git`**, because Act 8 runs `ansible-pull` *on* the
fleet) and `apt-99-nimbus-nginx`, an apt hook baked into the image (see
gotchas).

## Verifying changes

`pytest tests/` is fast and Docker-free but only covers the engine/schema.
**Mission-content correctness is only caught by `tests/autoplay.py`**, because
a check that "looks right" can still be vacuous or wrong against real Debian 13
state. After editing a mission, run its autoplay. After anything that could
ripple across the campaign, run `tests/e2e.sh all`.

`autoplay.py --acts N` starts from an **empty** workspace — it plays only the
selected acts, so a late act run that way has no `ansible.cfg` and no
`inventory/` and every playbook silently targets no hosts. Use `--mission X`
(or `e2e.sh all`) to check anything past act 2.

A full run (`autoplay.py --acts all`, which `e2e.sh all` does) saves a
**snapshot** of the workspace after every mission under
`~/.cache/ansible-quest/autoplay-snapshots/`. `--mission X` starts from the
snapshot taken just before X, so it inherits what earlier missions *did*
(`chmod +x` on the inventory script, `ansible-galaxy install`, vault setup),
not just the files they wrote. A snapshot is keyed on every mission file up to
that point: edit an earlier mission and later snapshots go stale. With no
current snapshot, `--mission` falls back to materializing prior missions'
**files** only and says so in its first log line — a standalone failure in
that mode is often the harness, not the mission. `e2e.sh all` stays the
arbiter, and is what rebuilds the snapshots.

Autoplay refuses to start while your own campaign's fleet is running
(container names and ports are global, so it would replace it); `--force`
overrides.

## Environment gotchas (Debian 13 / Proxmox LXC)

These are real and have bitten this repo; they're documented at length in
README's Troubleshooting and mission-author sections.

- **Base-image build DNS:** if the host's only nameserver is IPv6 (common on
  Proxmox), BuildKit copies that unreachable resolver into the build sandbox
  and apt can't reach deb.debian.org — even though `docker run` works, because
  Docker substitutes its own resolvers. `setup.sh` retries the build with
  `--network=host`. Permanent fix: IPv4 resolvers in `/etc/docker/daemon.json`.
- **nginx `server_tokens`:** Debian 13 ships it *on* in `nginx.conf`'s http
  block, which also includes the missions' `conf.d` drop-ins — so a drop-in
  setting it again is a duplicate directive and `nginx -t` fails.
  `docker/apt-99-nimbus-nginx` strips the stock line whenever nginx is
  installed. Do not "fix" this per-mission.
- **`nproc` vs `/proc/cpuinfo`:** Ansible's `processor_vcpus` fact counts
  `/proc/cpuinfo`; `nproc` reports the CPU affinity mask, and the two disagree
  inside an LXC. Any check probing CPU count must count `/proc/cpuinfo` to
  match what a playbook using the fact writes.
- **The fleet needs a privileged LXC with `nesting=1,keyctl=1`.** systemd as
  PID 1 in the containers is why. `setup.sh`'s smoke test verifies the whole
  nested chain before anything depends on it.

## Seven traps mission content falls into (none visible in the YAML)

1. **A check Debian already satisfies proves nothing.** If the objective is
   "turn X off" and Debian ships X off, stage the opposite (in `setup:` or the
   base image). Autoplay fails on any check that passes before the solution,
   unless it carries `guard: true`: meant to pass from the start and only fail
   if the player breaks something ("sshd survived", "web03 was left alone").
   Never add the label just to silence autoplay.
2. **Probe the same source the fact does** (the `nproc` case above).
3. **The campaign is stateful.** An earlier mission can break a later one from
   a distance — e.g. once an `ansible.cfg` makes `inventory` a *directory*,
   `group_vars` must live beside the inventory (not the repo root) to be seen
   by playbooks in subdirectories, and `roles_path = roles` becomes required
   for playbooks outside the repo root.
4. **Two code paths, one policy.** Act 8 ships the healing logic twice — pushed
   (`act8/heal.yml`) and pulled (`act8/selfheal/local.yml`, run by a 30s timer
   on every box). A guardrail added to one and not the other is invisible to
   every check that only runs a playbook: the clock quietly undoes it seconds
   later. Mission act8-06 exists partly to make that failure mode visible.
5. **`Type=simple` starts always "succeed".** systemd considers a
   `Type=simple` unit started as soon as it forks, so a unit whose ExecStart
   binary is missing reports success and fails a moment later — a staged
   "unfixable service" needs `Type=exec` (act 8 uses it) or the `block/rescue`
   it's meant to exercise never triggers. Likewise `systemctl mask` silently
   does nothing when the unit file physically lives in `/etc/systemd/system`
   (the mask symlink's own path), so act 8 stages units in
   `/usr/lib/systemd/system`.
6. **A check that runs the learner's playbook can wreck its own scenario.** Any
   check invoking `ansible-playbook` mutates the fleet, and it runs during the
   *negative* pass too — with the PREVIOUS mission's version of that file. Act
   8-05 staged a maintenance box that an older brake-less `heal.yml` would
   "heal"; act 9-04's first draft rendered an empty port and then failed its
   own positive check. Stage scenarios so a wrong playbook cannot destroy
   them, and order positive checks before negative ones.
7. **Tooling drifts.** `pyproject.toml` only sets floors; `constraints.txt`
   records the versions the full campaign last passed against and `setup.sh`
   installs with it (falling back, loudly, if this Python can't satisfy it).
   `QUEST_UNPINNED=1 ./setup.sh` takes whatever pip resolves — after which
   only `e2e.sh all` tells you whether the campaign survived; if it did,
   refresh `constraints.txt`. Molecule ≥ 6 dropped auto-injection of
   `ANSIBLE_ROLES_PATH`, so role scenarios must set it.

## Conventions

- Do not commit `.claude/` (local Claude Code config).
- Mission YAML: `become: true` not `yes`; every `template`/`copy` gets an
  explicit `mode:`; FQCN module names; role vars use short domain names
  (`app_port`, `motd_text`) by house convention — the capstone ships a
  `.ansible-lint` that skips `var-naming[no-role-prefix]` to record that.
- Never rename, renumber or remove a published mission: progress is stored by id
  (`tests/published_missions.txt` guards this). Append new ones to an act.
- Adding a field to `State` means bumping `STATE_VERSION`, so older releases
  refuse the file instead of dropping the field.
- New hosts go in `data/hosts.yaml` (assign a stable unused SSH port).
