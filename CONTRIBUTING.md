# Contributing to Ansible Quest

Thanks for helping. The most useful thing you can send is a report from actually
playing: where you got stuck, what confused you, what broke. You don't need to
write any code for that.

## Reporting something

[Open an issue](https://github.com/zenonymous/ansible-quest/issues/new/choose) and
pick the form that fits:

- **I'm stuck on a mission**: you can't get past a check, or a story or hint
  doesn't make sense. Being stuck is worth reporting even if you suspect the
  mistake is yours, because it shows where the game explains things badly.
- **Something is broken**: setup fails, a command crashes, or a check rejects
  work that is correct.

Issues are public. Command output often contains your username, home folder or
hostname, so read it through before you paste it.

Found a security problem? Please don't open an issue. See [SECURITY.md](SECURITY.md).

## Changing something

Small fixes can go straight to a pull request. For a new mission or a change in
how the game works, open an issue first, so you don't spend an evening on
something that doesn't fit the [roadmap](ROADMAP.md).

### Set up

You need the same things as a player: Linux with Docker, and Python 3.13 or newer.
Only Debian 13 is tested. The game's servers are **privileged containers**, so use
a VM if you'd rather keep that isolated.

Fork the repository, then:

```bash
git clone https://github.com/<your-username>/ansible-quest.git
cd ansible-quest
./setup.sh
~/.ansible-quest/venv/bin/python -m pip install pytest
```

The installed `quest` command runs from this folder, so your edits take effect
right away. If you change something in `docker/`, run `./setup.sh` again.

If you also play on this machine, be aware that `setup.sh` switches your `quest`
command to this copy. Your progress stays where it is.

### Test

| You changed | Run | Needs Docker |
|---|---|---|
| Anything | `~/.ansible-quest/venv/bin/python -m pytest tests -q` | No |
| A mission | `~/.ansible-quest/venv/bin/python tests/autoplay.py --mission act5-05` | Yes |
| The engine, `docker/`, or something later missions build on | `tests/e2e.sh all` (about 30 minutes) | Yes |

Autoplay plays a mission the way a player would, on real servers. It uses the same
container names and ports as the game, so run `quest stop` first.

Playing a single mission from a later act works best after one full
`tests/e2e.sh all`, which saves the workspace each mission starts from. Without
that, the first line of output warns you, and a failure may not be your fault.

The code reads two variables, `QUEST_HOME` and `QUEST_WORKSPACE`, so that tests can
run apart from your own game. They are internal. Playing with a different
`QUEST_HOME` doesn't work, because the missions point to the SSH key in
`~/.ansible-quest`.

Can't run the long test? Say so in the pull request. GitHub plays acts 1 and 2 on
every pull request, and the full campaign is run before each release.

### Missions

Missions are YAML files, and changing one needs no Python. The README explains
[the format and the traps](README.md#adding-or-tweaking-missions). These rules
matter most:

- **Check the result, not the wording.** Any correct solution should pass, not only
  the one you had in mind.
- **Every check must fail before the player starts.** If it's there to catch
  something being broken along the way, mark it `guard: true`.
- **Never rename, renumber or remove a published mission.** Progress is saved by
  mission id. Add new ones at the end of an act.

### Pull requests

- Keep each one to a single change, and say what a player will notice.
- List what you tested and what you didn't.
- Your commits show the name and email set in git, permanently and publicly.
  GitHub offers a private `noreply` address if you prefer.

By contributing, you agree that your work is released under this project's
[licence](LICENSE), version 3 of the GNU General Public License.

This is a spare-time project, so a reply can take a while.
