# Roadmap

Where Ansible Quest is heading after 0.1.0. This is a spare-time project, so
there are no dates: **Now** is what gets worked on first, **Next** follows it,
and **Later** depends on what players say. The order can change.

The campaign itself is complete, so the focus is on making it trustworthy and
easy to run for people who didn't build it. Found a bug, or got stuck on a
mission? [Open an issue](https://github.com/zenonymous/ansible-quest/issues).
Reports from real players outrank everything below.

## Now: make every check count (0.1.x)

| Item | Why it matters |
|---|---|
| **Find checks that prove nothing** | Autoplay only confirms that *one* check per mission fails before you start. List every check that already passes, then fix it or mark it as an intentional guard. |
| **Stop timed-out commands inside the servers** | A check that times out may leave its command running in the container, where it could disturb the checks after it. |
| **Notice an outdated base image** | After an update, the game can silently keep using servers built from the old Dockerfile. It should tell you to re-run `setup.sh`. |
| **Make contributing easy** | A short contributor guide, issue templates (including "I'm stuck on a mission") and private vulnerability reporting. |

**Done in 0.1.1:** missions are now played in CI, acts 1 and 2 on every
change and the full campaign every week. That caught two bugs, both fixed: act 12
failed on Python 3.14, and a correct act 5 solution could occasionally fail.

## Next: safe to update (0.2.0)

| Item | Why it matters | Depends on |
|---|---|---|
| **Update mid-campaign without losing progress** | Players will pull new versions halfway through. Saved progress needs a tested upgrade path. | |
| **`quest stop`** | The servers keep running after you finish playing, and the only command that removes them also deletes your progress. This one would shut them down and keep it. | |
| **`quest update`** | One command to install the newest release, instead of the git steps and `setup.sh`. It should never change a mission while you're playing it. | `quest stop` and the upgrade path above |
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
