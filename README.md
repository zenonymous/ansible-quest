# ⚡ Ansible Quest

A terminal-native, story-driven game that teaches Ansible from zero to
production-grade. You play the new ops hire at **Nimbus Labs**, a startup
whose infrastructure is held together with duct tape and the undocumented
cron jobs of a departed sysadmin. Twelve acts, 68 missions, every one validated
against **real state on real (containerized) servers** — never by grading
your playbook text.

```
Act 1  First Day                 what Ansible is, inventory, ad-hoc, become
Act 2  Stop Doing It by Hand     playbooks, idempotence, core modules, check mode, tags
Act 3  The Fleet Grows           variables, facts, loops, handlers, templates, register
Act 4  Getting Professional      roles, defaults vs vars, collections, ansible.cfg
Act 5  Secrets and Scale         vault, dynamic inventory, plugins, delegation, serial
Act 6  Production Hardening      block/rescue, async, lint, molecule, capstone
Act 7  Keeping the Lights On     hardening, day-2 ops, custom facts/modules, performance
Act 8  Nobody Gets Paged         health as data, remediation, ansible-pull, timers/socket triggers
Act 9  Garbage In                data-driven config, lookups vs slurp, argument specs, merging, gates
Act 10 2 A.M. Forensics          reading errors, check mode, variable archaeology, connection triage
Act 11 Ship It                   collections, filter/lookup plugins, versioning, ansible-test sanity
Act 12 All the Way Down          inventory/callback/action plugins, the trust model, unit tests, 2.0.0
```

## Requirements

- **Debian 13** with Docker. That is the only platform the game is tested on;
  other Linux distributions may work but are unverified
- Compose: either the `docker compose` plugin or the standalone
  `docker-compose` binary (Debian's `docker-compose` package is fine —
  the engine auto-detects which is available)
- Docker usable without sudo (`sudo usermod -aG docker $USER`, then re-login)
- **Python 3.13 or newer** (Debian 13 has it), with `venv` (Debian/Ubuntu split
  the stdlib's `ensurepip` into a separate `python3-venv` package; without it a
  venv gets created with no `pip` inside it). Python 3.10 to 3.12 may work, but
  Ansible 15 doesn't support it, so you get older tools that the missions aren't
  tested with
- ~2 GB disk for the base image and containers

`setup.sh` checks all of this and prints the exact `apt` commands for
anything missing.

### Running inside a Proxmox LXC

The platform can live in a Debian 13 LXC, but note the fleet runs
**privileged systemd containers** inside Docker, so the LXC needs to allow
nested container shenanigans:

- on the Proxmox host, give the container `features: nesting=1,keyctl=1`
  (GUI: Options → Features → Nesting + keyctl);
- use a **privileged** LXC (`unprivileged: 0`) — the fleet's
  `privileged: true` + `cgroup: host` systemd containers are unreliable
  under a nested user namespace;
- cgroup v2 (Proxmox default) is fine.

Proxmox hosts also tend to hand out an IPv6-only resolver, which breaks the
base-image build — see [Troubleshooting](#troubleshooting).

If that trade bothers you, a small Debian 13 **VM** runs everything with
zero caveats. `setup.sh`'s smoke test will tell you immediately whether the
nested-systemd chain works — it boots a throwaway server and Ansible-pings
it before anything else depends on it.

## Install

```bash
git clone https://github.com/zenonymous/ansible-quest.git
cd ansible-quest
./setup.sh
```

One command: creates a venv at `~/.ansible-quest/venv` with the `quest` CLI
+ Ansible + ansible-lint + molecule, links them into `~/.local/bin`,
generates the fleet SSH key, builds the Debian-with-systemd base image, and
smoke-tests the whole chain (boots a throwaway server, pings it with
Ansible over SSH, tears it down).

`setup.sh` is safe to re-run at any point; it repairs what it finds.

### Troubleshooting

**The base-image build can't resolve `deb.debian.org`** (`apt` reports
`Unable to locate package systemd`), even though `docker run … apt-get
update` works. BuildKit copies the host's `/etc/resolv.conf` into a build
sandbox verbatim, so if the host's only nameserver is IPv6 — common on
Proxmox — the sandbox has no route to it. Plain `docker run` escapes this
because Docker quietly substitutes its own resolvers. `setup.sh` detects the
failure and retries the build on the host network. To fix it for every
build, give the daemon IPv4 resolvers in `/etc/docker/daemon.json`:

```json
{"dns": ["1.1.1.1", "8.8.8.8"]}
```

then `sudo systemctl restart docker`.

**`~/.ansible-quest/venv/bin/pip: No such file or directory`.** A venv whose
creation was interrupted keeps its directory but has no `pip` (CPython
installs pip before writing the activate scripts, so a venv missing both is
the signature). Current `setup.sh` detects and rebuilds it; older copies
keyed off the directory alone and stayed wedged forever. Clear it by hand
with `rm -rf ~/.ansible-quest/venv` and re-run `./setup.sh`.

## Play

```bash
quest start      # begin (or resume) the campaign
quest brief      # reread the current mission: story, concepts, objectives
quest check      # validate — real state on the servers decides, not vibes
quest hint       # progressive: nudge -> concept -> partial example
quest status     # progress bar; quest map = the full campaign map
quest reset      # rebuild the current mission's containers, clean slate
quest stop       # done for today: shut the servers down, keep your progress
quest solution   # idiomatic reference + commentary (after you pass)
quest env        # SSH ports/user/key for the current fleet
quest doctor     # diagnose the installation
quest update     # install the newest release
```

You do all real work in **`~/nimbus/`** — your inventories, playbooks,
roles. It's yours: `quest reset` rebuilds containers, never touches your
files. Progress lives in `~/.ansible-quest/state.json` and survives reboots.

The servers keep running until you stop them. After `quest stop` (or a
reboot), `quest start` rebuilds them fresh for your current mission, so
re-run your playbooks to redo any work you had done on them.

`quest update` keeps your progress and your workspace. It won't change anything
while your servers are running, so `quest stop` first. If the new release fails
to install, it puts the old one back. The game never looks for updates by itself.

The "servers" (`web01`, `db01`, `legacy-mail`, …) are Docker containers
running Debian 13 with systemd + sshd, published on stable localhost
ports (web01 → 2201, db01 → 2211, …) — Ansible treats them exactly like
real machines. They also serve as the *live data source* for Act 5's
dynamic-inventory missions (labels `quest.host` / `quest.groups`). They ship
with `ansible-core` and `git` installed, because Act 8 runs Ansible *on* the
fleet: the boxes pull their healing policy from a git repo the fleet itself
serves, with no control node in the loop.

### How validation works

`quest check` never reads your playbook prose to decide. It:

- inspects **actual state** in the containers via `docker exec`
  (packages, services, file contents/modes, HTTP responses, effective
  `sshd -T` config — so it can't be fooled and doesn't depend on your SSH
  setup being healthy);
- runs **process checks** with your real artifacts: your playbook is run
  twice and the second run must report `changed=0` (idempotence missions),
  your workspace is grepped to prove a secret exists nowhere in plaintext
  (vault missions), your rollout's witness log is parsed to prove updates
  never overlapped (serial missions);
- on failure, tells you **what state is wrong and what was observed** —
  in character.

The story only advances on a passing check.

## Testing the platform itself

```bash
tests/e2e.sh            # fresh setup + unit tests + auto-play Acts 1-2
tests/e2e.sh all        # auto-play all missions (~30 min)
```

The autoplayer provisions each mission's fleet, first asserts the checks
**fail** on the untouched state (except those marked `guard: true`, which only
watch for something breaking), then applies the mission's built-in reference
solution and asserts every check **passes**.
Unit tests (`pytest tests/`, no Docker needed) validate all mission
schemas, the state machine, compose generation, and the check runners.

The autoplayer uses the same container names and ports as the game, so it
refuses to start while your own campaign's fleet is running (`--force`
overrides; `quest reset` rebuilds your fleet afterwards).

## Adding or tweaking missions

Missions are pure data — one YAML file per mission under
`src/ansible_quest/data/missions/act<N>/`, no engine changes needed:

```yaml
id: act2-06            # act + zero-padded number; filename orders the act
act: 2
n: 6
title: "..."
concept: "what this teaches"
hosts: [web01, db01]   # containers to provision (see data/hosts.yaml)
setup:                 # optional: docker-exec commands to stage the scenario
  - {host: web01, cmd: "..."}
workspace_files:       # optional: story props dropped into ~/nimbus (never clobbers)
  legacy/old-script.sh: |
    ...
art: |2                # optional: decorative ascii above the briefing.
                       # NOT rich markup — colour it with «style»...«/»
                       # (ascii is full of \ and [, which markup eats).
                       # Keep it under 70 columns. Use the literal `|2`:
                       # plain `|` infers the block indent from line one and
                       # chokes when a later line is less indented.
briefing: |            # the story (markdown; rendered in terminal)
explainer: |           # teach the new concept, with examples
objectives: [...]      # what state, which hosts
hints: [nudge, concept, partial-example]   # exactly 3
checks:                # see CHECK_REQUIRED in src/ansible_quest/missions.py
  - id: unique-id
    desc: "shown in the checklist"
    type: pkg | service_active | file_contains | http | command |
          playbook_idempotent | workspace_scan_absent | ...
    host: web01        # or hosts: [web01, db01] or [all]
    fail: "in-character diagnostic shown on failure"
solution: |            # idiomatic solution + commentary (quest solution)
debrief: |             # in-character wrap-up reinforcing the concept
autoplay:              # executable reference solution (powers tests/e2e.sh)
  files: {path: content, ...}
  commands: [...]
```

Run `pytest tests/` after editing — it schema-checks every mission and
cross-checks that process-check paths match what the reference solution
creates. Then `tests/autoplay.py --mission act2-06` plays just your mission.

Six traps the autoplayer exists to catch — none of them visible by reading
the mission YAML:

- **A check that Debian already satisfies proves nothing.** The autoplayer
  rejects any check that passes *before* the solution runs, unless it carries
  `guard: true`. Use that label only for checks that are meant to pass from the
  start and fail if the player breaks something ("sshd survived the change").
  If the objective is "turn X off" and Debian ships X off, stage the opposite
  so the learner's change is what flips it: per mission in `setup:`, or for
  the whole fleet in the base image. (Debian 13's nginx sets `server_tokens
  off;` in the same http block that includes the missions' `conf.d` drop-ins,
  which both made `version-hidden` vacuous and made `nginx -t` fail on a
  duplicate directive. `docker/apt-99-nimbus-nginx` strips it on install.)
- **Probe the same source the fact does.** A `dynamic_file_contains` check
  compares a file against a shell probe. If the playbook writes
  `ansible_facts.processor_vcpus` (which counts `/proc/cpuinfo`), the probe
  must count `/proc/cpuinfo` too — `nproc` reports the CPU *affinity mask*,
  and the two disagree inside a Proxmox LXC.
- **The campaign is stateful.** Each mission inherits `~/nimbus` from the
  ones before it — roles, `ansible.cfg`, `inventory/`. So a mission can only
  be replayed in order. `autoplay.py --mission act5-05` handles that by
  starting from a workspace snapshot that the last full run (`e2e.sh all`)
  saved just before that mission; without a current snapshot it can only
  recreate earlier missions' files, not what their commands did, and a
  failure may then be the harness rather than the mission. It also means an earlier
  mission can break a later one from a distance (act5-03 makes `inventory` a
  directory, which moves where `group_vars` must live for act5-05).
- **A second code path silently undoes the first.** Act 8 ships the healing
  policy twice: pushed from the control node, and pulled by every box on a
  30-second timer. A guardrail added to one and forgotten in the other passes
  every check that just runs a playbook — and then the timer reverts it
  seconds later. Any mission with an unattended loop needs at least one check
  that *waits* instead of running something.
- **Staged breakage that isn't broken.** systemd calls a `Type=simple` unit
  "started" the instant it forks, so a service whose binary you deleted still
  reports a successful start (and only fails a moment later) — staging an
  unfixable service needs `Type=exec`. Similarly `systemctl mask` does nothing
  at all when the unit file physically lives in `/etc/systemd/system`, which
  is where the mask symlink itself would go.
- **Tooling drifts out from under the missions.** `ansible-lint` and
  `molecule` change behaviour between releases: Molecule ≥ 6 stopped
  injecting `ANSIBLE_ROLES_PATH`, so act6-04's scenario has to set it or
  `molecule test` dies in the `syntax` step. `constraints.txt` records the
  versions the whole campaign last passed against, and `setup.sh` installs
  those. `QUEST_UNPINNED=1 ./setup.sh` takes the newest instead; only
  `tests/e2e.sh all` tells you whether that worked.

**Never rename, renumber or remove a published mission.** Players' progress is
stored by mission id. Add new missions at the end of an act and append them to
`tests/published_missions.txt`; players who are already past that act get them
once they reach the end of the campaign.

New hosts go in `src/ansible_quest/data/hosts.yaml` (stable SSH/HTTP ports
and group labels).

## Nuke and reinstall

```bash
quest nuke        # removes containers, network, image, progress
                  # (your ~/nimbus workspace is never touched)
./setup.sh        # reinstall
rm -rf ~/.ansible-quest ~/.local/bin/quest   # scorched earth, if you must
```

## Layout

```
setup.sh                     one-command installer + smoke test
docker/Dockerfile.base       Debian 13 + systemd + sshd + deploy user + ansible-core/git
docker/apt-99-nimbus-nginx   apt hook: drop nginx.conf's stock server_tokens
src/ansible_quest/
  cli.py                     the `quest` command
  update.py                  `quest update`: newest release tag + setup.sh, with rollback
  missions.py                mission loading + schema validation
  docker_env.py              per-mission fleet lifecycle (compose)
  checks.py                  the validators (docker exec + local process checks)
  state.py, ui.py, config.py
  data/hosts.yaml            the host registry (stable ports, groups)
  data/missions/act*/        68 missions, pure YAML
tests/                       unit tests + autoplay E2E harness
tools/make_artwork.py        regenerates the files in docs/
docs/boxart-front.txt        cover art, if this had shipped on a CD-ROM
docs/boxart-back.txt         ...and the back of the box
docs/campaign-map.txt        a sea chart: one isle per act, one landmark per mission
docs/campaign-map-prompt.md  the brief the chart is drawn from, for regenerating it
```

The chart draws one landmark per mission, so re-run `python tools/make_artwork.py`
after adding or removing one.

## Roadmap

See [ROADMAP.md](ROADMAP.md) for what's planned. Bug reports and "I'm stuck"
reports are welcome as [issues](https://github.com/zenonymous/ansible-quest/issues/new/choose).
[CONTRIBUTING.md](CONTRIBUTING.md) explains how to send a change, and
[SECURITY.md](SECURITY.md) how to report a security problem privately.

## License

Copyright (C) 2026 zenonymous

Ansible Quest is free software: you can redistribute it and/or modify it under
the terms of version 3 of the GNU General Public License, as published by the
Free Software Foundation. It comes with no warranty. See [LICENSE](LICENSE).
