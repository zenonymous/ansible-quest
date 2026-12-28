# Security

## Reporting a problem

Please report security problems privately, not in a public issue:
[report a vulnerability](https://github.com/zenonymous/ansible-quest/security/advisories/new).
You need a GitHub account, and only the maintainer can see the report.

Say what an attacker could do, how to reproduce it, and which version you have
(run `git describe --tags` in your `ansible-quest` folder). This is a spare-time
project, so there is no guaranteed response time.

Fixes go into the newest release only. Run `quest update` to get it.

## What to expect from the game

Some things look alarming but are part of the design:

- **The servers run as privileged containers**, because they need systemd. Anyone
  who gains root in one can probably reach the machine it runs on. Use a VM if that
  matters to you, and don't run the game on a machine that does something important.
- **Some missions contain passwords and insecure settings on purpose.** They are
  fictional, and fixing them is the exercise.

Worth reporting, for example: the servers can be reached from outside your machine,
the game changes files it shouldn't, or `quest update` can be made to install
something other than a release from this repository.
