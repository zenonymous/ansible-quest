# Roadmap

Where Ansible Quest is heading after 0.2.0. This is a spare-time project, so
there are no dates: **Now** is what gets worked on first, **Next** follows it,
and **Later** depends on what players say. The order can change.

The campaign itself is complete, so the focus is on making it trustworthy and
easy to run for people who didn't build it. Found a bug, or got stuck on a
mission? [Open an issue](https://github.com/zenonymous/ansible-quest/issues).
Reports from real players outrank everything below.

## Now: make every check count (0.2.x)

| Item | Why it matters |
|---|---|
| **Stop timed-out commands inside the servers** | A check that times out may leave its command running in the container, where it could disturb the checks after it. |
| **Notice an outdated base image** | After an update, the game can silently keep using servers built from the old Dockerfile. It should tell you to re-run `setup.sh`. |
| **Make contributing easy** | A short contributor guide, issue templates (including "I'm stuck on a mission") and private vulnerability reporting. |

## Next: current tooling (0.3.0)

| Item | Why it matters | Depends on |
|---|---|---|
| **Move to Ansible 15 and current tooling** | The pinned versions are getting old, and players should learn on a current release. | A full campaign run |
| **Test the engine more deeply** | Unit tests cover about half of it. The `quest check` flow and the validators come first. | |
| **Tidy the loose ends** | One place for the version number, and a `QUEST_HOME` that either works everywhere or is documented as internal. | |

## Later: if players want it

- **More platforms.** Only Debian 13 is tested today. Ubuntu is the natural
  next one.
- **Replay a finished mission** without restarting the campaign.
- **Smoother difficulty**, based on where people get stuck. The game sends no
  usage data, so this relies on issues.
- **Promoting changes from staging to production**, the strongest idea for new
  missions. It overlaps with acts 5 and 9, so it has to earn its place.

## Done

**In the next release**

- Every check that passes before you start has been reviewed. The ones that
  proved nothing are fixed, act 12 no longer rejects a correct filter written in
  a different style, and three act 10 and 11 stories now match what Ansible
  really does. Autoplay stops new empty checks from slipping in.

**0.2.0**

- `quest stop` shuts the servers down and keeps your progress.
- `quest update` installs the newest release, and puts the old one back if that
  fails.
- Updating mid-campaign is safe: progress carries over, the game tells you when
  an update means your servers need a rebuild, and missions added to acts you've
  finished are waiting at the end.

**0.1.1**

- Missions are now played in CI, acts 1 and 2 on every
  change and the full campaign every week. That caught two bugs, both fixed: act 12
  failed on Python 3.14, and a correct act 5 solution could occasionally fail.
