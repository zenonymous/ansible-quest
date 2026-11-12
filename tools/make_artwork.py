#!/usr/bin/env python3
"""Generate the decorative artwork under docs/.

    python tools/make_artwork.py

Writes docs/boxart-front.txt, docs/boxart-back.txt and docs/campaign-map.txt.
The map enumerates every mission, so re-run this after adding or renaming one.
Everything is laid out on a padded character canvas rather than typed by hand,
so frames and island columns stay aligned.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from ansible_quest import missions as M  # noqa: E402
from ansible_quest.ui import ACT_NAMES  # noqa: E402

DOCS = ROOT / "docs"


# --------------------------------------------------------------------------
# a character canvas, so nothing has to be aligned by counting spaces
# --------------------------------------------------------------------------
class Canvas:
    def __init__(self) -> None:
        self.rows: list[list[str]] = []

    def _ensure(self, y: int, x: int) -> None:
        while len(self.rows) <= y:
            self.rows.append([])
        row = self.rows[y]
        while len(row) < x:
            row.append(" ")

    def put(self, y: int, x: int, text: str) -> None:
        for i, ch in enumerate(text):
            self._ensure(y, x + i)
            row = self.rows[y]
            if len(row) == x + i:
                row.append(ch)
            else:
                row[x + i] = ch

    def block(self, y: int, x: int, lines: list[str], transparent: bool = False) -> None:
        for dy, line in enumerate(lines):
            if not transparent:
                self.put(y + dy, x, line)
                continue
            for dx, ch in enumerate(line):      # spaces don't punch holes in the sea
                if ch != " ":
                    self.put(y + dy, x + dx, ch)

    def at(self, y: int, x: int) -> str:
        if y >= len(self.rows) or x >= len(self.rows[y]):
            return " "
        return self.rows[y][x]

    def free(self, y: int, x: int, n: int) -> bool:
        if y >= len(self.rows):
            return True
        row = self.rows[y]
        return all(x + i >= len(row) or row[x + i] == " " for i in range(n))

    def render(self) -> str:
        return "\n".join("".join(r).rstrip() for r in self.rows) + "\n"


def frame(lines: list[str], width: int, top: str = "=", side: str = "|") -> list[str]:
    """Wrap content in a fixed-width box; content is padded, never truncated."""
    over = [ln for ln in lines if len(ln) > width]
    if over:
        raise SystemExit(f"content too wide for {width}: {over[0]!r} ({len(over[0])})")
    bar = "+" + top * (width + 2) + "+"
    return [bar] + [f"{side} {ln:<{width}} {side}" for ln in lines] + [bar]


# --------------------------------------------------------------------------
# front cover
# --------------------------------------------------------------------------
FRONT_W = 72

TITLE = r"""
    _     _  _  ___  ___  ___   _     ___
   /_\   | \| |/ __||_ _|| _ ) | |   | __|
  / _ \  | .` |\__ \ | | | _ \ | |__ | _|
 /_/ \_\ |_|\_||___/|___||___/ |____||___|

          ___   _   _  ___  ___  _____
         / _ \ | | | || __|/ __||_   _|
        | (_) || |_| || _| \__ \  | |
         \__\_\ \___/ |___||___/  |_|
"""

KEY_ART = r"""
      .---------.  .---------.  .---------.        )   (   )
      | o ===== |  | o ===== |  | o ===== |      (   )   (   )
      | o ===== |  | o ===== |  | o ===== |    ___(___)___(_)__
      | o ===== |  | o ===== |  | o ===== |   |  N I M B U S   |
      '---------'  '---------'  '---------'   |________________|
        web01        web02         db01        (O)          (O)

                           .-------.
                          (  o   o  )
                           '---v---'
                       _____/     \_____
                      |   .-----------.   |
                      |   | $ _       |   |
                      |   '-----------'   |
                      '-------------------'
"""


def front_cover() -> str:
    body: list[str] = [""]
    body.append("  N I M B U S   I N T E R A C T I V E   presents")
    body.append("")
    body += TITLE.strip("\n").split("\n")
    body.append("")
    body.append("      ~ ~ ~   T H E   S E R V E R   G U Y   H A S   L E F T   ~ ~ ~")
    body += KEY_ART.rstrip().split("\n")
    body.append("")

    badge = [
        " .-------------.",
        " |     OPS     |",
        " |-------------|",
        " |  SUITABLE   |",
        " |    FOR      |",
        " |  ALL SYS-   |",
        " |   ADMINS    |",
        " '-------------'",
    ]
    blurb = [
        "  12 ACTS  ·  68 MISSIONS",
        "",
        "  Graded against REAL state on",
        "  REAL servers. No multiple",
        "  choice. No participation",
        "  trophies for a playbook that",
        "  never ran.",
        "",
        "  ** CD-ROM · TERMINAL ONLY **",
    ]
    for left, right in zip(blurb + [""] * len(badge), badge + [""] * len(blurb)):
        if not left and not right:
            break
        body.append(f"{left:<48}{right}".rstrip())
    body.append("")
    return "\n".join(frame(body, FRONT_W)) + "\n"


# --------------------------------------------------------------------------
# back cover
# --------------------------------------------------------------------------
BACK_W = 72

BLURB = """
Gerald is gone.  Gerald was "the server guy".  Everything
Gerald knew left with Gerald.

You are Nimbus Labs' new ops hire.  web01 is making a beeping
noise, the production database password is on a Post-It facing
a window, and the CEO has just sold a status-page platform to a
bank.  There is no runbook.  There is a text file that says
"start it again HARDER".

Twelve acts.  Sixty-eight missions.  One fleet that has never
once been correct at the same time.
"""

FEATURES = """
 * 68 hand-built missions, from `ansible --version` to shipping a
   semantically versioned collection with a deprecation path
 * Every objective validated against REAL state on REAL containerised
   servers -- your playbook text is never graded, only what it DID
 * A workspace that persists: the inventory you write in Act 1 still
   resolves in Act 12, and Act 3 can break Act 9 from a distance
 * Write a module.  Write a filter.  Write an inventory plugin.  Inherit
   somebody else's broken repo and fix it at 2 a.m.
 * Full supporting cast: dana, carol, priya, marcus, bob, sam, and the
   ghost of Gerald, who still has root
"""

SHOTS = [
    [
        ".------------------.",
        "| quest check 4.2  |",
        "|                  |",
        "| + role installed |",
        "| + defaults kept  |",
        "| x motto not set  |",
        "'------------------'",
    ],
    [
        ".------------------.",
        "| 03:47   web02    |",
        "|                  |",
        "|  agent: FAILED   |",
        "|  healer: armed   |",
        "|  pager: silent   |",
        "'------------------'",
    ],
    [
        ".------------------.",
        "| ACT 7  8 of 8    |",
        "|                  |",
        "| ##############   |",
        "| monitor01 joined |",
        "| zero edits       |",
        "'------------------'",
    ],
]

REQS = """
 SYSTEM REQUIREMENTS
   Debian 13 (trixie) or similar  ·  Docker, with systemd-capable
   containers  ·  Python 3.11+  ·  4 GB RAM  ·  ~3 GB disk for images
   Proxmox LXC: privileged, nesting=1, keyctl=1
   NOT COMPATIBLE WITH: guessing
"""


def back_cover() -> str:
    body: list[str] = [""]
    body.append("  A N S I B L E   Q U E S T")
    body.append("  " + "-" * 30)
    body.append("")
    body += [" " + ln for ln in BLURB.strip("\n").split("\n")]
    body.append("")
    body += FEATURES.strip("\n").split("\n")
    body.append("")

    gap = "   "
    for i in range(len(SHOTS[0])):
        body.append(" " + gap.join(s[i] for s in SHOTS))
    body.append("")
    body += REQS.strip("\n").split("\n")
    body.append("")
    body.append(" |||| | ||| |||| || | |||| ||| |     (c) 2026 Nimbus Interactive")
    body.append(" ||| ||| | || ||| |||| | || ||||     All rights reserved.")
    body.append(" 0 12345 67890 5                     Gerald is not a real person.")
    body.append("                                     Probably.")
    body.append("")
    return "\n".join(frame(body, BACK_W)) + "\n"


# --------------------------------------------------------------------------
# campaign map
# --------------------------------------------------------------------------
# --------------------------------------------------------------------------
# the chart: twelve isles, one per act, every mission a named place on one
# --------------------------------------------------------------------------
# No numbers anywhere -- a place name is the only thing that marks a mission.
# glyph: /\ peak  ^ wood  n dwelling  A tower  o water  # ruin
#        = span   T mast  % works     x wreck  * fire

ISLE_NAMES = {
    1: "THE FIRST SHORE",   2: "RUNBOOK REACH",    3: "THE TWINS",
    4: "GUILDSTONE",        5: "THE KEYS",         6: "HARDENING HEAD",
    7: "THE LONG WATCH",    8: "NOBODY'S WATCH",   9: "THE SILT BANKS",
    10: "THE FORENSIC ISLES", 11: "SHIPWRIGHT ISLE", 12: "THE DEEP WORKS",
}

# One landmark per mission -- drawn, never named. The number of landmarks on an
# isle is the number of missions in that act, which is the only thing tying this
# chart to the data.
SIGHTS = {
    "volcano": ["  ~  ",      " /^\\ ",       "/___\\"],
    "peak":    ["  /\\  ",     " /  \\ ",      "/____\\"],
    "twins":   ["  /\\  /\\  ", " /  \\/  \\ ", "/________\\"],
    "wood":    [" ^   ^ ",    "/|\\ /|\\",     " |   | "],
    "village": ["  /\\  /\\ ",  " /__\\/__\\",   " |n| |n| "],
    "tower":   ["  ___  ",    "  |A|  ",      " /___\\ "],
    "ruin":    [" ,--. ",     " |  # ",       "_|__|_"],
    "graves":  [" + + + ",    " | | | ",      "  ...  "],
    "stones":  [" | | | ",    " | | | ",      "_|_|_|_"],
    "mill":    [" \\ | / ",    "  (%)  ",      " _/_\\_ "],
    "wreck":   ["   \\    ",   " ~~x~~  ",     "~~~~~~~~"],
    "span":    ["  _---_  ",  " /     \\ ",    "=|=====|="],
    "lake":    [" .----. ",   "( ~~~~ )",     " '----' "],
    "spring":  ["  (o)  ",    " ~ ~ ~ ",      "  ...  "],
    "mooring": ["   |\\  ",    "   | \\ ",     " ~~~~~~"],
    "beacon":  ["  \\*/  ",    "  (*)  ",      " /___\\ "],
}

LANDMARK = {
    "act1-01": "volcano", "act1-02": "village", "act1-03": "stones",
    "act1-04": "wood",    "act1-05": "tower",

    "act2-01": "ruin",    "act2-02": "mill",    "act2-03": "village",
    "act2-04": "tower",   "act2-05": "peak",

    "act3-01": "twins",   "act3-02": "stones",  "act3-03": "beacon",
    "act3-04": "tower",   "act3-05": "mill",    "act3-06": "village",

    "act4-01": "ruin",    "act4-02": "wood",    "act4-03": "tower",
    "act4-04": "village",

    "act5-01": "ruin",    "act5-02": "tower",   "act5-03": "lake",
    "act5-04": "mooring", "act5-05": "span",

    "act6-01": "wreck",   "act6-02": "tower",   "act6-03": "wood",
    "act6-04": "village", "act6-05": "ruin",

    "act7-01": "village", "act7-02": "graves",  "act7-03": "tower",
    "act7-04": "village", "act7-05": "lake",    "act7-06": "mill",
    "act7-07": "span",    "act7-08": "mooring",

    "act8-01": "beacon",  "act8-02": "village", "act8-03": "ruin",
    "act8-04": "tower",   "act8-05": "mooring", "act8-06": "wood",

    "act9-01": "wreck",   "act9-02": "span",    "act9-03": "mill",
    "act9-04": "ruin",    "act9-05": "peak",    "act9-06": "tower",

    "act10-01": "ruin",   "act10-02": "village", "act10-03": "spring",
    "act10-04": "wreck",  "act10-05": "mooring", "act10-06": "peak",

    "act11-01": "stones", "act11-02": "mill",   "act11-03": "village",
    "act11-04": "mooring", "act11-05": "tower", "act11-06": "span",

    "act12-01": "tower",  "act12-02": "ruin",   "act12-03": "village",
    "act12-04": "span",   "act12-05": "mill",   "act12-06": "peak",
}


def _hash(*parts: int) -> int:
    h = 2166136261
    for v in parts:
        h = ((h ^ (v & 0xFFFFFFFF)) * 16777619) & 0xFFFFFFFF
    return h


def _scrub(width: int, seed: int, row: int) -> list[str]:
    """A line of vegetation: trees with trunks, bushes, tussocks of grass."""
    top, bot = [" "] * width, [" "] * width
    x, i = 1, 0
    while x < width - 4:
        h = _hash(seed, row, i)
        x += 2 + h % 4
        if x >= width - 4:
            break
        kind = (h >> 7) % 5
        if kind <= 1:                       # a tree
            top[x] = "^"
            bot[x] = "|"
        elif kind == 2:                     # a pair of bushes
            top[x], top[x + 1] = ",", ","
        elif kind == 3:
            bot[x], bot[x + 1] = ".", ","
        else:
            bot[x] = ","
        i += 1
    return ["".join(top).rstrip(), "".join(bot).rstrip()]


def _terrain(keys: list[str], seed: int) -> list[str]:
    """Lay an act's landmarks over the island, three to a band, with a run of
    vegetation above, below and between the bands so it reads as country."""
    bands: list[list[str]] = []
    for start in range(0, len(keys), 3):
        row = ["", "", ""]
        for j, key in enumerate(keys[start:start + 3]):
            art = SIGHTS[key]
            gap = " " * (3 + _hash(seed, start, j) % 4)
            width = max(len(ln) for ln in art)
            for k in range(3):
                row[k] += gap + art[k].ljust(width)
        bands.append(row)

    width = max(len(ln) for b in bands for ln in b) + 4

    def grass(row: int) -> list[str]:
        line = [" "] * width
        x, i = 1, 0
        while x < width - 3:
            x += 2 + _hash(seed, row, i) % 5
            if x < width - 3:
                line[x] = ",.,"[(_hash(seed, row, i) >> 9) % 3]
            i += 1
        return ["".join(line).rstrip()]

    out = grass(0)                           # a strip of grass at the shore
    for i, band in enumerate(bands):
        out += [ln.ljust(width) for ln in band]
        out += _scrub(width, seed, i + 1) if i + 1 < len(bands) else grass(99)
    return [ln.ljust(width) for ln in out]


# top-left of each isle. Deliberately uneven -- real archipelagos do not
# arrive in rows, so sizes, spacing and latitudes all vary.
ANCHOR = {1: (4, 9), 2: (64, 6), 3: (128, 12),
          5: (66, 28), 4: (130, 32), 6: (2, 30),
          7: (0, 52), 8: (62, 50), 9: (128, 55),
          12: (4, 76), 11: (66, 78), 10: (130, 76)}

# unnamed rocks and skerries, because an archipelago is mostly small change
ISLETS = [(57, 24), (121, 30), (58, 45), (120, 45), (36, 47), (58, 70),
          (118, 72), (14, 47), (56, 92), (100, 71), (28, 25), (57, 36)]


DECOR = [
    (60, 66, r"""
     .-.
    ( o )~~-.
     '-'     '~-.
  HERE   BE   LEGACY
"""),
    (12, 94, r"""
    |
   /|\
  / | \
 ~~~^~~~
"""),
]


def _coast(rows: list[str], seed: int) -> list[str]:
    """Wrap text rows in an organic coastline. Bulges in the middle, and the
    two sides wobble independently, so no two isles come out the same shape."""
    n = len(rows) + 4                       # two shoulder rows top and bottom
    body = ["", ""] + rows + ["", ""]
    amp = 3 + seed % 3

    def side(salt: int) -> list[int]:
        """Indent per row, moving at most one column at a time -- otherwise
        the '/' and '\\' of the coastline cannot meet and the isle looks torn."""
        out, cur = [], amp
        for i in range(n):
            want = max(0, amp - min(i, n - 1 - i))
            h = ((i + 1) * 2654435761 ^ (seed + salt) * 40503) >> 8
            if h % 4 and cur != want:       # sometimes hold, for a ragged coast
                cur += 1 if want > cur else -1
            out.append(cur)
        return out

    left, right = side(0), side(7)
    width = max(left[i] + right[i] + len(body[i]) + 8 for i in range(n))

    def edge(cur: int, prev: int, mirrored: bool) -> str:
        if cur < prev:
            return "\\" if mirrored else "/"
        if cur > prev:
            return "/" if mirrored else "\\"
        return "|"

    out = []
    for i in range(n):
        inner = width - left[i] - right[i] - 2
        if i in (0, n - 1):
            cap = ".-" if i == 0 else "'-"
            end = "-." if i == 0 else "-'"
            out.append(" " * left[i] + cap + "~" * (inner - 2) + end)
            continue
        lc = edge(left[i], left[i - 1], False)
        rc = edge(right[i], right[i - 1], True)
        out.append(" " * left[i] + lc + f"  {body[i]}".ljust(inner) + rc)
    return out


def _route(c: "Canvas", a: tuple[int, int], b: tuple[int, int], ashore) -> None:
    """A dotted crossing from one isle to the next, drawn only over open sea."""
    (ax, ay), (bx, by) = a, b
    step = lambda p, q: 1 if q > p else -1
    path = [(ay, x) for x in range(ax, bx, step(ax, bx))]
    path += [(y, bx) for y in range(ay, by, step(ay, by))]
    wet = [(y, x) for i, (y, x) in enumerate(path)
           if i % 2 == 0 and not ashore(y, x, 1) and c.at(y, x) == " "]
    for y, x in wet[:-1]:
        c.put(y, x, "·")
    if wet:
        y, x = wet[-1]
        horizontal = any(py == y and px != x for py, px in wet[-3:-1]) or y == ay
        if horizontal:
            head = "▶" if bx > ax else "◀"
        else:
            head = "▼" if by > ay else "▲"
        c.put(y, x, head)


def campaign_map() -> str:
    all_missions = M.load_all()
    if {m.id for m in all_missions} != set(LANDMARK):
        missing = {m.id for m in all_missions} - set(LANDMARK)
        raise SystemExit(f"no landmark on the chart for: {sorted(missing)}")

    by_act: dict[int, list] = {}
    for m in all_missions:
        by_act.setdefault(m.act, []).append(m)

    c = Canvas()
    c.block(0, 3, [
        ",-----------------------------------------------------------.",
        "|   T H E   N I M B U S   A R C H I P E L A G O               |",
        "|                                                             |",
        "|   twelve isles, sixty-eight landfalls, one fleet            |",
        "|   soundings by the ops dept., who would rather not          |",
        "'-----------------------------------------------------------'",
    ])
    c.block(1, 128, [
        "         . N .",
        "      '.   |   .'",
        "   W -------+------- E",
        "      .'   |   '.",
        "         ' S '",
    ])

    land: list[tuple[int, int, int, int]] = []
    centre: dict[int, tuple[int, int]] = {}
    for act in range(1, 13):
        x, y = ANCHOR[act]
        rows = _terrain([LANDMARK[m.id] for m in by_act[act]], seed=act * 31)
        block = _coast(rows, seed=act * 31)
        h, w = len(block), max(len(ln) for ln in block)
        c.block(y, x, block, transparent=True)
        caption = ISLE_NAMES[act]
        c.put(y + h, x + max(0, (w - len(caption)) // 2), caption)
        land.append((y - 1, y + h + 2, x - 1, x + w + 1))
        centre[act] = (x + w // 2, y + h // 2)

    rects = list(land)
    for x, y in ISLETS:
        c.block(y, x, [" .-.", "( o )", " '-'"], transparent=True)
        land.append((y, y + 3, x, x + 6))
        rects.append((y, y + 3, x, x + 6))
    for i, r in enumerate(rects):           # no isle may sit on another
        for q in rects[i + 1:]:
            if r[0] < q[1] and q[0] < r[1] and r[2] < q[3] and q[2] < r[3]:
                raise SystemExit(f"isles overlap: {r} and {q}")

    def ashore(row: int, col: int, n: int) -> bool:
        return any(y0 <= row < y1 and col < x1 and col + n > x0
                   for y0, y1, x0, x1 in land)

    for a, b in zip(range(1, 12), range(2, 13)):
        _route(c, centre[a], centre[b], ashore)

    for row in range(7, len(c.rows)):
        for col in range(0, 186):
            h = (row * 73856093) ^ (col * 19349663)
            if h % 47 or col % 3:
                continue
            swell = "~ ~" if h % 94 == 0 else "~"
            if not ashore(row, col, len(swell)) and c.free(row, col, len(swell) + 2):
                c.put(row, col, swell)

    for dx, dy, art in DECOR:               # serpent and sail, in open water
        lines = art.strip("\n").split("\n")
        dh, dw = len(lines), max(len(ln) for ln in lines)
        for y0, y1, x0, x1 in rects:
            if dy < y1 and y0 < dy + dh and dx < x1 and x0 < dx + dw:
                raise SystemExit(f"decoration at {dx},{dy} runs aground on {y0},{x0}")
        c.block(dy, dx, lines, transparent=True)

    y = len(c.rows) + 1
    key = [("volcano", "a mountain that smokes"), ("peak", "a peak"),
           ("twins", "two crowns"), ("wood", "wood"),
           ("village", "a settlement"), ("tower", "a tower, or a light"),
           ("ruin", "a ruin"), ("graves", "graves"),
           ("stones", "standing stones"), ("mill", "a mill"),
           ("wreck", "a wreck"), ("span", "a span"),
           ("lake", "still water"), ("spring", "a spring"),
           ("mooring", "a mooring"), ("beacon", "a fire kept lit")]
    c.put(y, 3, "T H E   K E Y   T O   T H E   L A N D M A R K S")
    cell = 24
    for row in range(0, len(key), 4):
        top = y + 2 + (row // 4) * 5
        for line in range(3):
            c.put(top + line, 5, "".join(
                SIGHTS[k][line].ljust(cell) for k, _ in key[row:row + 4]).rstrip())
        c.put(top + 3, 5, "".join(d.ljust(cell) for _, d in key[row:row + 4]).rstrip())
    y = top + 5
    c.put(y, 3, "Every mark on these isles is a place you will stand in.")
    c.put(y + 1, 3, "The dotted crossing is the only order the sea allows.")
    c.put(y + 2, 3, "What happens ashore is not the chart's business.")

    return c.render()

# --------------------------------------------------------------------------
def main() -> None:
    DOCS.mkdir(exist_ok=True)
    for name, text in (("boxart-front.txt", front_cover()),
                       ("boxart-back.txt", back_cover()),
                       ("campaign-map.txt", campaign_map())):
        (DOCS / name).write_text(text)
        w = max(len(ln) for ln in text.split("\n"))
        print(f"docs/{name}: {len(text.splitlines())} lines, {w} cols")


if __name__ == "__main__":
    main()
