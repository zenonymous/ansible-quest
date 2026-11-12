"""Schema and consistency tests for all mission data (no Docker needed)."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from ansible_quest import config, missions  # noqa: E402
from ansible_quest.checks import _RECAP_RE  # noqa: E402

ALL = missions.load_all()


def test_mission_count_and_acts():
    assert len(ALL) == 68
    acts = sorted({m.act for m in ALL})
    assert acts == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]


def test_ids_match_act_and_number():
    for m in ALL:
        assert m.id == f"act{m.act}-{m.n:02d}", m.id


def test_ordering_is_dense():
    for act in range(1, max(m.act for m in ALL) + 1):
        ns = sorted(m.n for m in ALL if m.act == act)
        assert ns == list(range(1, len(ns) + 1)), f"act{act} numbering has gaps"


def test_every_mission_has_substance():
    for m in ALL:
        assert len(m.checks) >= 3, f"{m.id}: fewer than 3 checks"
        assert len(m.hints) == 3, f"{m.id}: expected exactly 3 progressive hints"
        assert len(m.objectives) >= 3, f"{m.id}: too few objectives"
        for field in ("briefing", "explainer", "solution", "debrief"):
            assert len(getattr(m, field).strip()) > 100, f"{m.id}: thin {field}"


def test_every_mission_has_autoplay():
    """Autoplay = executable reference solution; e2e depends on it."""
    for m in ALL:
        assert m.autoplay.get("commands") or m.autoplay.get("files"), \
            f"{m.id}: no autoplay reference solution"


def test_check_fail_messages_are_diagnostic():
    for m in ALL:
        for c in m.checks:
            assert len(c["fail"]) > 30, f"{m.id}/{c['id']}: fail message too terse"


def test_hosts_are_registered():
    registry = config.host_registry()
    for m in ALL:
        for h in m.hosts:
            assert h in registry


def _accumulated_files(upto_mission):
    """Workspace files that exist by the time a mission is played in order
    (autoplay files + workspace props of it and all earlier missions)."""
    files = set()
    for m in ALL:
        files.update(m.workspace_files.keys())
        files.update(m.autoplay.get("files", {}).keys())
        if m.id == upto_mission.id:
            break
    return files


def test_process_checks_reference_existing_artifacts():
    """playbook_idempotent / ansible_ping checks must point at files the
    reference solution actually creates — guards against typo'd paths."""
    for m in ALL:
        available = _accumulated_files(m)
        for c in m.checks:
            if c["type"] == "playbook_idempotent":
                assert c["playbook"] in available, \
                    f"{m.id}/{c['id']}: playbook {c['playbook']!r} never created by autoplay"
            if c["type"] == "ansible_ping" and c.get("inventory"):
                assert c["inventory"] in available, \
                    f"{m.id}/{c['id']}: inventory {c['inventory']!r} never created by autoplay"


def test_recap_regex_parses_real_output():
    recap = """
PLAY RECAP *********************************************************************
web01                      : ok=3    changed=0    unreachable=0    failed=0    skipped=0    rescued=0    ignored=0
db01                       : ok=3    changed=2    unreachable=0    failed=0    skipped=1    rescued=0    ignored=0
"""
    found = dict(_RECAP_RE.findall(recap))
    assert found == {"web01": "0", "db01": "2"}


def test_act_fleet_growth():
    """Escalation: act1 pets -> act5/6 full fleet -> act7/8 + monitoring -> act9 acquisition."""
    fleet_by_act = {act: set() for act in range(1, 13)}
    for m in ALL:
        fleet_by_act[m.act].update(m.hosts)
    assert fleet_by_act[1] == {"web01", "db01", "legacy-mail"}
    assert fleet_by_act[5] == {"web01", "web02", "web03", "db01", "lb01"}
    assert fleet_by_act[6] == fleet_by_act[5]
    assert fleet_by_act[7] == fleet_by_act[6] | {"monitor01"}
    assert fleet_by_act[8] == fleet_by_act[7]   # act 8 automates the fleet it inherited
    # act 9 acquires Silverpine: two boxes no earlier act ever touched
    acquired = {"cache01", "db02"}
    assert acquired <= fleet_by_act[9]
    assert acquired & fleet_by_act[8] == set()
    # act 10 debugs the estate it just acquired — no new hardware
    assert fleet_by_act[10] <= fleet_by_act[9] | fleet_by_act[8]
    # act 11 ships what the fleet already runs — still no new hardware
    assert fleet_by_act[11] <= fleet_by_act[9] | fleet_by_act[8]
    # act 12 extends Ansible itself — same hardware again
    assert fleet_by_act[12] <= fleet_by_act[9] | fleet_by_act[8]


def test_every_mission_has_renderable_art():
    """Art is decorative, but a malformed tag would corrupt the whole briefing."""
    from ansible_quest import ui

    for m in ALL:
        assert m.art, f"{m.id}: no art"
        plain = ui.render_art(m.art.strip("\n")).plain
        assert "«" not in plain and "»" not in plain, f"{m.id}: unparsed art tag"
        lines = plain.split("\n")
        # must fit the briefing panel on an 80-column terminal (2 border + 4 padding)
        assert max(len(ln) for ln in lines) <= 70, f"{m.id}: art too wide"
        assert not any(ln.rstrip() != ln for ln in lines), f"{m.id}: trailing whitespace"


def test_art_tags_are_balanced():
    from ansible_quest import ui

    for m in ALL:
        depth = 0
        for tag in ui._ART_TAG.findall(m.art):
            depth += -1 if tag == "/" else 1
            assert depth >= 0, f"{m.id}: art closes a style that was never opened"
        assert depth == 0, f"{m.id}: art leaves {depth} style(s) open"


def test_unknown_check_type_rejected(tmp_path):
    bad = tmp_path / "act1"
    bad.mkdir()
    (bad / "01_bad.yaml").write_text("""
id: act1-01
act: 1
n: 1
title: x
concept: x
hosts: [web01]
briefing: x
explainer: x
objectives: [a, b, c]
hints: [a, b, c]
checks:
  - {id: c1, desc: d, type: made_up, fail: nope}
solution: x
debrief: x
""")
    with pytest.raises(missions.MissionError, match="unknown type"):
        missions.load_all(tmp_path)
