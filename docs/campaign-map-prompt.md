# Prompt — the Nimbus Archipelago chart

This is the brief for generating `docs/campaign-map.txt`, the ASCII sea chart
that ships with Ansible Quest. It is written to be handed to a model whole.

The current chart is produced by `tools/make_artwork.py`; look at
`docs/campaign-map.txt` for the state of the art, and feel free to beat it.

---

## The task

Draw a single monospaced ASCII sea chart of a twelve-island archipelago.

Ansible Quest is a terminal game in which you play the new ops hire at Nimbus
Labs, a startup whose last sysadmin left without telling anyone anything. It
runs to twelve acts and sixty-eight missions. **Each act is one island. Each
mission is one landmark drawn on that island.**

The chart is a poster, not an index. A player who has just bought the game and
unfolds it should want to know what happens at the tower on the far isle. It is
the box-art map from a 2000s adventure game: hand-drawn, weathered, a little
fanciful.

## Hard requirements

1. **No numbers anywhere on the islands.** No act numbers, no mission numbers.
2. **No mission titles, and no invented place names, on the islands.** The
   landmark itself is the only thing that marks a mission. Island names are
   fine — they name the act, not a level.
3. **One landmark per mission, and the count must be exact.** Act 7 has eight
   missions, so The Long Watch carries eight structures. Nothing else on an
   island may look like a landmark.
4. **The islands must look like islands.** Irregular coastlines, no two the
   same shape, wider than they are tall, arranged at uneven latitudes like a
   real archipelago rather than in a grid. Scatter unnamed skerries between
   them.
5. **Landmarks are drawings, not glyphs.** Three lines tall, big enough to read
   as a windmill, a ruin, a village, a wreck.
6. **Vegetation everywhere.** Trees with trunks, bushes, tussocks of grass,
   between and around the landmarks, varying across the island so no two
   patches repeat.
7. A dotted crossing threads island 1 to island 12 in order, drawn only over
   open water, never across land.
8. Every line ends without trailing whitespace. Monospace throughout: assume
   every character is one column wide.

## Should be there

- A title cartouche and a compass rose.
- A key showing every landmark type drawn at full size with its name beneath,
  so shapes are identifiable without naming a single mission.
- Open sea: sparse, irregular swell. Not a regular wash of tildes -- that reads
  as wallpaper and kills the illusion.
- A ship under sail and a sea serpent, both in open water.
- A closing line or two of flavour. The current chart uses: *"Every mark on
  these isles is a place you will stand in. The dotted crossing is the only
  order the sea allows. What happens ashore is not the chart's business."*

## Pitfalls that have already bitten this chart

- **Coastlines tear.** If the indent of a coastline moves more than one column
  between adjacent rows, the `/` and `\` cannot meet and the island looks
  ripped. Limit the walk to one column per row.
- **Decorations run aground.** A sea serpent was once drawn straight across an
  island, destroying two landmarks. Check every decoration, skerry and island
  against every other before drawing.
- **Blank island interiors read as open water.** If islands are stamped
  transparently, their empty interiors look free to whatever draws next, so the
  swell and the crossing march right through them. Track island footprints,
  not just occupied cells.
- **Half a vegetation band leaves orphan trunks.** Trees drawn as a canopy row
  plus a trunk row must not be clipped; use a grass-only row at the shoreline.
- **Uniform filler.** Choosing scenery with a weak hash gave every island an
  identical row of shrubbery. Vary it per island and per band.

## Output

Plain UTF-8 text. Box-drawing characters and `·▶◀▼` are acceptable; the file is
read in a terminal and on GitHub. Roughly 120–190 columns is fine — it is a
poster, not terminal output.

Either emit the finished chart directly, or write a generator that emits it.
A generator is preferred: the island contents are derived from mission data
that changes, and hand-counting landmarks against sixty-eight missions is how
mistakes get in.

## Reference — what is on each island

**This list is context for choosing what to draw. None of these words may
appear in the output.** A mission about a fleet discovering itself might become
a lighthouse; one about a departed sysadmin's lingering root access might
become a graveyard.

**Act 1 — First Day** · isle: *THE FIRST SHORE* · 5 landmarks

- Welcome to the Dumpster Fire — What Ansible is — agentless automation over SSH; control node vs managed nodes
- The Address Book — Inventory (INI format), groups, connection variables, ansible.cfg
- Speak YAML — YAML inventory format; group hierarchies with children
- Poke, Don't Shell — Ad-hoc commands; modules vs raw shell; ansible-doc; the setup module (facts)
- With Great Power — Privilege escalation: become, become_user, when to escalate

**Act 2 — Stop Doing It By Hand** · isle: *RUNBOOK REACH* · 5 landmarks

- The Runbook Becomes a Playbook — Playbook anatomy: plays, tasks, modules, become; apt + service modules
- Rinse, Repeat — Idempotence as a discipline; copy/file modules in playbooks; why shell is the last resort
- The New Hire Gets a Login — user module, managed sudoers with validate=, file permissions as policy
- Silence the Pager — lineinfile — surgical edits to existing config; restarting services from playbooks
- Look Before You Leap — Check mode (--check, --diff) and tags — running slices, previewing changes

**Act 3 — The Fleet Grows** · isle: *THE TWINS* · 6 landmarks

- Two of Everything — Variables: group_vars/, host_vars/, precedence; {{ templating }} in tasks
- Know Your Fleet — Facts (ansible_facts), using them in tasks, and when: conditionals
- Feeding the Masses — Loops: loop over lists and dicts, loop variables, loops as data
- Don't Restart It Twice — Handlers and notify — reacting to change exactly once, at the end
- Mad Libs for Servers — Jinja2 templates and the template module — files computed per host
- Receipts, Please — register — capturing task results and acting on them

**Act 4 — Getting Professional** · isle: *GUILDSTONE* · 4 landmarks

- The Great Refactor — Roles: structure by convention (tasks/handlers/templates/defaults), reuse
- Defaults Are for Overriding — Role defaults vs vars; the override contract; one role, many configurations
- Standing on Shoulders — Collections and Galaxy: FQCNs, requirements.yml, installing shared code
- House Rules — ansible.cfg in depth; project layout as an interface; ansible-config

**Act 5 — Secrets And Scale** · isle: *THE KEYS* · 5 landmarks

- The Post-It Note Incident — Ansible Vault: encrypted variable files, vault_password_file, secrets hygiene
- The Fleet Finds Itself — Dynamic inventory: a script that asks the infrastructure what exists
- Group Therapy — Inventory plugins: constructed groups, inventory directories, composing sources
- The Long Arm — delegate_to and run_once — doing a task about one host, on another
- One at a Time — serial — rolling updates; pre_tasks/post_tasks; health gates

**Act 6 — Production Hardening** · isle: *HARDENING HEAD* · 5 landmarks

- When Things Go Sideways — block/rescue/always, failed_when, changed_when — engineering for failure
- Hurry Up and Wait — async/poll and async_status — long tasks in parallel; strategies
- The Lint Trap — ansible-lint: automated review, fixing legacy code, CI hygiene
- Trust but Verify — Molecule: test roles in disposable instances — converge, idempotence, verify
- Graduation Day — Capstone: roles + vault + templates + handlers + delegation + serial, end to end

**Act 7 — Keeping The Lights On** · isle: *THE LONG WATCH* · 8 landmarks

- Knock Knock — SSH hardening: sshd_config.d drop-ins, first-match-wins, validate:, auditing with sshd -T
- The Ghost of Gerald — Access review: removing users safely, sudoers with visudo validation, register+loop remediation
- The Midnight Jobs — Scheduled work as code: the cron module, cron_file, and retiring unmanaged crontabs safely
- Patch Me If You Can — Patch policy as code: unattended-upgrades, enabling systemd timers, apt hygiene
- Know Thyself — Custom facts (facts.d), ansible_local, and fact caching
- Module Operandi — Writing a custom module: library/, AnsibleModule, idempotence and check mode from the inside
- Full Throttle — Making Ansible fast — forks, pipelining, strategy: free, throttle, and measuring with profile_tasks
- The Handover — Capstone: import_playbook + tags compose the act into ops.yml — one command runs the night shift, even on a box that didn't exist yesterday

**Act 8 — Nobody Gets Paged** · isle: *NOBODY'S WATCH* · 6 landmarks

- Three in the Morning — Health as data: probing state, assert/fail_msg, and a machine-readable fleet verdict written before the failure
- The Robot Gets a Wrench — Conditional remediation: acting only where the probe says to, a centralised audit trail, and why a healing loop must be idempotent
- No Laptop in the Loop — Pull mode: ansible-pull, a config repo the fleet serves to itself, and inverting who runs Ansible
- The Clock and the Doorbell — Unattended convergence: systemd timers for the baseline, socket activation as an event trigger, and where Event-Driven Ansible fits
- Brakes — Guardrails: maintenance windows with meta end_host, block/rescue escalation, and degrading gracefully instead of fighting forever
- The Quiet Night — Capstone: one entry point deploys the loop, heals what's broken, and files the night report — then the fleet keeps itself correct with nobody watching

**Act 9 — Garbage In** · isle: *THE SILT BANKS* · 6 landmarks

- The Spreadsheet of Truth — Data-driven configuration: loading an external export, filtering and normalising it with selectattr/map, and letting data decide which hosts get touched
- Lookups Run Here — Where code executes: lookups evaluate on the control node, slurp reads the target — and query() vs lookup(), env, pipe
- One Fact, Many Names — Shaping data at the point of capture: register projections, regex_findall, type coercion and default() for the rows that aren't there
- The Contract — Role input validation: meta/argument_specs.yml as a typed, documented, self-enforcing interface that fails before task one
- Whose Value Wins — Merging two sources of truth: combine(recursive=True), layered defaults vs per-host overrides, and proving what a host actually resolved
- One Source of Truth — Capstone: a gate that validates the data before it can reach a host, then one entry point that turns the export into a configured estate

**Act 10 — 2 A.M. Forensics** · isle: *THE FORENSIC ISLES* · 6 landmarks

- Read the Error — An Ansible failure is a document: Origin file:line:column, the source excerpt, the caused-by chain, and -vvv for what the module actually received
- It Said It Was Fine — Where --check lies: skipped commands, check_mode: false on read-only probes, and --diff for seeing content before it lands
- Where Did That Value Come From? — Variable archaeology: which group_vars a playbook can actually see, and using ansible-inventory --host instead of guessing
- It Can't Even Connect — Connection forensics: UNREACHABLE versus FAILED, -vvvv, and the three connection variables that break a fleet three different ways
- Stop the Line — Not re-running everything: --start-at-task, --limit and tags as scalpels, plus the interactive debugger and why it must never be committed
- Make It Converge — Capstone: six faults of six different species in one playbook, and an entry point that must pass a dry run, a re-run and the linter

**Act 11 — Ship It** · isle: *SHIPWRIGHT ISLE* · 6 landmarks

- A Namespace of Our Own — Collections: namespace.name layout, galaxy.yml, collections_path, and a role addressed by its fully-qualified name
- Bring Your Own Filter — Writing a filter plugin: FilterModule, the documentation block ansible-doc reads, and raising AnsibleFilterError on bad input
- A Lookup of Our Own — Writing a lookup plugin: LookupBase.run, terms, resolving files the Ansible way, and packaging a data source as part of the language
- Version It — Distribution: semantic versioning in galaxy.yml, building a tarball, installing it somewhere clean, and pinning it in requirements.yml
- Sanity — ansible-test sanity: the checks Galaxy runs on everything it hosts, and what they catch that a working playbook never will
- The Handover Package — Capstone: build, install into a clean room, and configure the fleet using only the artifact — role, filter and lookup, with the source tree off the path

**Act 12 — All The Way Down** · isle: *THE DEEP WORKS* · 6 landmarks

- The Last Script — Writing an inventory plugin: DOCUMENTATION, verify_file and parse — promoting a hand-rolled script into something the collection ships
- Nothing You Import Is Trusted — ansible-core 2.19's trust model: why data your plugin imports is inert in templates, and the one API that deliberately opts out
- The Receipt — Writing a callback plugin: CallbackBase, the v2_ event hooks, CALLBACK_NEEDS_ENABLED, and options fed from ini or the environment
- Before It Leaves the Building — Writing an action plugin: controller-side validation, delegating to a module with _execute_module, and the companion module that documents it
- Tests That Don't Need a Fleet — ansible-test units: pytest against your plugins, importing through ansible_collections, and catching in milliseconds what a fleet test would never see
- Two Point Oh — Capstone: shipping a major version — a real breaking change, a migration path, and every gate green from a clean-room install
