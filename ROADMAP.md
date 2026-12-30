# Roadmap

Where Ansible Quest is heading after 0.3.1. This is a spare-time project, so
there are no dates: **Now** is what gets worked on first, and **Later** depends
on what players say. The order can change.

The campaign itself is complete, so the focus is on making it trustworthy and
easy to run for people who didn't build it. Found a bug, or got stuck on a
mission? [Open an issue](https://github.com/zenonymous/ansible-quest/issues).
Reports from real players outrank everything below.

## Now: listening

Everything planned so far is done. Next up are the problems real players run into,
so the best way to shape what happens here is to
[tell us where you got stuck](https://github.com/zenonymous/ansible-quest/issues/new/choose).

## Later: if players want it

- **More platforms.** Only Debian 13 is tested today. Ubuntu is the natural
  next one.
- **Replay a finished mission** without restarting the campaign.
- **Smoother difficulty**, based on where people get stuck. The game sends no
  usage data, so this relies on issues.
- **Promoting changes from staging to production**, the strongest idea for new
  missions. It overlaps with acts 5 and 9, so it has to earn its place.

## Done

**0.3.1**

- Checks no longer reject correct work when Ansible is set to show results as
  YAML.
- A check can't pass because its server is gone, and three smaller mistakes in
  the checks and commands are fixed.
- Unit tests now cover most of the engine, up from about half.

**0.3.0**

- Missions are now played with Ansible 15 and current versions of ansible-lint
  and Molecule. That needs Python 3.13, which Debian 13 has; older versions may
  still work, with older tools.
- The act 8 doorbell check could reject correct work if it ran while a server
  was already healing itself. It now waits for that to finish.

**0.2.2**

- A check that runs out of time now really stops on the server, so it can't
  disturb the checks after it.
- `quest doctor` shows the game's version, and the game tells you when the
  servers' base image is out of date.
- A contributor guide, issue forms (including "I'm stuck on a mission") and a
  private way to report security problems.

**0.2.1**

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
