"""Scheduling logic.

Everything here is pure computation over model objects so it can be unit-tested
without a request context. The blueprints and API are thin wrappers around it.

Canopy records what the grower did, when they did it. It does not propose flip dates or
find slots, and it does not raise alerts about what the grower should fix: there are no
openings, suggestions or conflict checks here by design. The one exception is
`veg_projection()`, a what-if the grower asked for: it is drawn on demand, never stored,
and never told to anyone as a date to act on.

Key concepts
------------
* An **event** is a dated "start flower" or "end flower" milestone for a group.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from flask import current_app

from ..models import (
    Group,
    GroupStatus,
    Plant,
    PlantStatus,
    Space,
    SpaceStage,
    _spun_color,
)


# ---------------------------------------------------------------------------
# "Today" — overridable for demos and tests
# ---------------------------------------------------------------------------
def today() -> date:
    override = current_app.config.get("TODAY_OVERRIDE") if current_app else None
    if override:
        return date.fromisoformat(override)
    return date.today()


# ---------------------------------------------------------------------------
# Scheduled units: a group, or a plant standing on its own
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class LonePlant:
    """A scheduled plant with no group, presented to the calendar as a group of one.

    Groups are containers. A plant outside one is still a thing with a flip date and a
    harvest, so it belongs on the timeline and in the event table exactly like a group.
    """

    plant: Plant

    @property
    def id(self) -> int:
        return self.plant.id

    @property
    def number(self) -> float:
        # Sorts after real groups without colliding with their integer numbers.
        return 10_000 + (self.plant.id or 0)

    @property
    def label(self) -> str:
        return self.plant.label

    @property
    def color(self) -> str:
        """Its own colour, deterministic from the plant id.

        Every lone plant used to be the same grey, which is the same misread as two groups
        sharing a colour: the timeline tells rows apart by colour. The offset keeps these
        clear of the handful of generated colours groups draw from.
        """
        return _spun_color(1000 + (self.plant.id or 0))

    @property
    def href(self) -> str:
        return f"/plants/{self.plant.id}"

    @property
    def status(self) -> GroupStatus:
        # The plant's own state, not whether it has a flip date: one harvested is drying.
        return {
            PlantStatus.flowering: GroupStatus.flowering,
            PlantStatus.harvested: GroupStatus.drying,
        }.get(self.plant.status, GroupStatus.vegetative)

    @property
    def space(self) -> Space | None:
        return self.plant.space

    @property
    def space_id(self) -> int | None:
        return self.plant.space_id

    @property
    def flower_start(self) -> date | None:
        return self.plant.flower_start

    @property
    def flower_end(self) -> date | None:
        return self.plant.flower_end

    @property
    def flower_days(self) -> int:
        # The run as it happened, like Group.flower_days: a plant chopped early reads its
        # real length, not the plan it was projected from.
        return self.plant.run_days or self.plant.flower_days

    @property
    def living_plants(self) -> list[Plant]:
        return [self.plant] if self.plant.is_alive else []

    def strain_labels(self, plants: Iterable[Plant] | None = None) -> list[str]:
        return [self.plant.strain.name]

    def strain_summary(self) -> str:
        return ", ".join(self.strain_labels())

    @property
    def run_plants(self) -> list[Plant]:
        return self.living_plants

    def run_labels(self) -> list[str]:
        return self.strain_labels()

    def run_summary(self) -> str:
        return self.strain_summary()

    run_note = ""

    def is_flowering_on(self, day: date) -> bool:
        # A culled plant is not flowering, whatever its dates still say. Group answers
        # this the same way — its span is read off living_plants — but Plant.is_flowering_on
        # is pure date arithmetic, so the check has to happen here.
        return self.plant.is_alive and self.plant.is_flowering_on(day)

    def day_of_flower(self, day: date) -> int | None:
        return self.plant.day_of_flower(day)

    def progress(self, day: date) -> float:
        return self.plant.progress(day)


def scheduled_units(groups: Iterable[Group], plants: Iterable[Plant] = ()) -> list:
    """Everything the calendar should show: groups, plus scheduled plants without one.

    A culled plant is left out, as Group.scheduled_plants leaves it out of a group's span.
    """
    units = list(groups)
    units += [
        LonePlant(p)
        for p in plants
        if p.group_id is None and p.is_alive and p.flower_start is not None
    ]
    return units


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Event:
    on: date
    kind: str  # "start" | "end"
    group: Group

    @property
    def label(self) -> str:
        if self.kind == "start":
            return f"{self.group.label} start flower"
        return f"{self.group.label} end flower ({self.group.flower_days} days)"


def events(groups: Iterable[Group]) -> list[Event]:
    out: list[Event] = []
    for g in groups:
        if g.flower_start is None:
            continue
        out.append(Event(g.flower_start, "start", g))
        out.append(Event(g.flower_end, "end", g))
    # Ends before starts on the same day so "X ends / Y starts" reads naturally.
    return sorted(out, key=lambda e: (e.on, 0 if e.kind == "end" else 1, e.group.number))


def upcoming(groups: Iterable[Group], *, days: int = 30, ref: date | None = None) -> list[Event]:
    ref = ref or today()
    horizon = ref + timedelta(days=days)
    return [e for e in events(groups) if ref <= e.on <= horizon]


# ---------------------------------------------------------------------------
# Timeline rows (consumed by the JS Gantt and the ASCII renderer)
# ---------------------------------------------------------------------------
def pre_flower_start(unit: Group) -> date | None:
    """The earliest date we know a unit existed, before it flipped.

    Deliberately "before flower" rather than strictly vegetative. A strict veg-start would
    read the first `vegetative` event, and almost nothing has one: when this was written,
    2 of 34 scheduled units did, against 25 that have a usable start date. So this takes
    the first lifecycle event that is not the flip, and falls back to the plant's own
    `started_on`. The bar it draws is "alive but not yet flowering", which is the thing
    worth seeing on a calendar, and it sharpens on its own as more events get logged.
    """
    out: list[date] = []
    for p in unit.living_plants:
        before = [e.on for e in p.events if e.to_status != PlantStatus.flowering]
        if before:
            out.append(min(before))
        elif p.started_on:
            out.append(p.started_on)
    if not out:
        return None
    first = min(out)
    # A start date recorded after the fact can land on or after the flip — Jack Herer was
    # entered as starting Sep 7 and flipped Sep 4. There is no pre-flower span to draw
    # there, and drawing one gives a 1px sliver that reads as real data.
    if unit.flower_start is not None and first >= unit.flower_start:
        return None
    return first


def timeline_rows(groups: Iterable[Group], *, ref: date | None = None) -> list[dict]:
    """One bar per unit that has flipped. A unit still in veg or on the clone shelf is on
    the Veg and Clone tabs and in the projections, not here: Full cycle used to bring in
    unflipped groups, but only groups, so Pineapple Thai ×6 and Chillmatic ×9 showed
    while every lone plant in the same tent did not.
    """
    ref = ref or today()
    rows = []
    for g in sorted(groups, key=lambda g: (g.flower_start or date.max, g.number)):
        if g.flower_start is None:
            continue
        pre = pre_flower_start(g)
        rows.append(
            {
                "id": g.id,
                # A lone plant is not a group, so it cannot be linked as one. Callers used
                # to build "/groups/<id>" from the id above and 404 on every lone plant.
                "href": getattr(g, "href", None) or f"/groups/{g.id}",
                "number": g.number,
                "label": g.label,
                "start": g.flower_start.isoformat(),
                "end": g.flower_end.isoformat(),
                # Where the bar for "alive but not yet flowering" begins. None when we have
                # no date at all for the unit before its flip.
                "pre_start": pre.isoformat() if pre else None,
                "days": g.flower_days,
                "color": g.color,
                "status": g.status.value,
                "space": g.space.name if g.space else None,
                "strains": g.run_labels(),
                "plant_count": len(g.run_plants),
                "progress": round(g.progress(ref), 3),
                "day_of_flower": g.day_of_flower(ref),
            }
        )
    return rows


def space_stay(plant: Plant, space_id: int) -> tuple[date, date | None] | None:
    """When a plant first came into a space and when it last left, read off its events.

    None if it was never there. The end is None while it is still there. Each event puts
    the plant in the event's space; harvested and killed put it nowhere.
    """
    gone = (PlantStatus.harvested, PlantStatus.killed)
    first = last_out = None
    inside = False
    for e in sorted(plant.events, key=lambda e: (e.on, e.id or 0)):
        here = e.space_id == space_id and e.to_status not in gone
        if here and not inside:
            first = first or e.on
        elif inside and not here:
            last_out = e.on
        inside = here
    if first is None:
        return None
    if inside and plant.status in gone:
        # Rows entered before the event log carry only ended_on.
        return first, plant.ended_on or first
    return first, None if inside else last_out


def life_span(plant: Plant) -> tuple[date | None, date | None]:
    """The first day we know of a plant, and the day it was cut or culled (None if alive)."""
    gone = (PlantStatus.harvested, PlantStatus.killed)
    days = [e.on for e in plant.events]
    if plant.started_on:
        days.append(plant.started_on)
    ends = [e.on for e in plant.events if e.to_status in gone]
    end = max(ends) if ends else (plant.ended_on if plant.status in gone else None)
    return (min(days) if days else None), end


def space_rows(plants: Iterable[Plant], space: Space, *, ref: date | None = None) -> list[dict]:
    """Timeline rows for the time plants spent in one space, a row per group or lone plant.

    The same shape as timeline_rows(), so the Gantt draws it unchanged. A bar runs from the
    first plant in to the last plant out, or to today with `open` set while any is still
    there. Culled plants are left out, as they are from the flowering timeline.

    For the Full cycle view, `pre_start` is the first day of the plants' lives when that is
    before they came in, and `post_end` how far their lives ran after they all left: the
    last cut, or today with `post_open` set while any is still alive somewhere else.
    """
    ref = ref or today()
    units: dict[tuple[str, int], tuple[Group | LonePlant, list[Plant], list]] = {}
    for p in plants:
        if not p.is_alive:
            continue
        stay = space_stay(p, space.id)
        # In and out on the same day is a move taken back, not a stay.
        if stay is None or stay[0] == stay[1]:
            continue
        key = ("g", p.group_id) if p.group_id else ("p", p.id)
        unit = p.group if p.group_id else LonePlant(p)
        units.setdefault(key, (unit, [], []))
        units[key][1].append(p)
        units[key][2].append(stay)

    rows = []
    for unit, members, stays in units.values():
        start = min(s for s, _ in stays)
        still = any(e is None for _, e in stays)
        end = ref if still else max(e for _, e in stays)
        days = max((end - start).days, 0)
        lives = [life_span(p) for p in members]
        born = [b for b, _ in lives if b is not None]
        pre = min(born) if born and min(born) < start else None
        post_end, post_open = None, False
        if not still:
            post_open = any(d is None for _, d in lives)
            last = ref if post_open else max(d for _, d in lives)
            post_end = last if last > end else None
            post_open = post_open and post_end is not None
        rows.append(
            {
                "id": unit.id,
                "href": unit.href,
                "number": unit.number,
                "label": unit.label,
                "start": start.isoformat(),
                "end": end.isoformat(),
                "open": still,
                "pre_start": pre.isoformat() if pre else None,
                "post_end": post_end.isoformat() if post_end else None,
                "post_open": post_open,
                "days": days,
                "color": unit.color,
                "status": unit.status.value,
                "space": space.name,
                "strains": unit.strain_labels(members),
                "plant_count": len(members),
                "progress": 0,
                "day_of_flower": None,
            }
        )
    rows.sort(key=lambda r: (r["start"], r["number"]))
    return rows


def plants_here(plants: Iterable[Plant], space: Space) -> dict[str, list[Plant]]:
    """The plants still in *space*, keyed by the href of the space_rows() row they sit in."""
    out: dict[str, list[Plant]] = {}
    for p in plants:
        if not p.is_alive:
            continue
        stay = space_stay(p, space.id)
        if stay is None or stay[1] is not None:
            continue
        unit = p.group if p.group_id else LonePlant(p)
        out.setdefault(unit.href, []).append(p)
    return out


VEG_WEEKS = 5
# How long a cutting sits on the clone shelf before veg: Dan's own middle, 20 days over the
# 44 clones on file that moved to veg by 2026-12-15, rounded to three weeks.
SHELF_WEEKS = 3


def veg_since(plant: Plant) -> date | None:
    """The day *plant* last became vegetative: a seed's first day, a clone's move out of
    the clone stage. A move between veg spaces is not a new start."""
    return _became(plant, PlantStatus.vegetative)


def clone_since(plant: Plant) -> date | None:
    """The day *plant* last became a clone: the day it was cut, for a cutting."""
    return _became(plant, PlantStatus.clone)


def _became(plant: Plant, status: PlantStatus) -> date | None:
    log = sorted(plant.events, key=lambda e: (e.on, e.id or 0))
    starts = [e.on for e in log if e.to_status == status and e.from_status != status]
    return starts[-1] if starts else plant.started_on


def veg_projection(
    plants: Iterable[Plant],
    *,
    ref: date | None = None,
    veg_weeks: int = VEG_WEEKS,
    clones: bool = False,
    shelf_weeks: int = SHELF_WEEKS,
) -> list[dict]:
    """What the flower room would look like if everything now in a veg space flipped
    after *veg_weeks* in veg, and nothing new went in. A plant already past that flips
    today. Room space is ignored on purpose: this is a bird's-eye view, not a plan.

    With *clones*, everything on a clone shelf comes too: *shelf_weeks* after it was cut
    it moves to veg (today, if already past that), then *veg_weeks* in veg, then flower.

    Plants of one group that would flip together on the same run length share a bar.
    Rows have the timeline_rows() shape plus `projected`, `veg_since` and, for clones,
    `cut_on`. `pre_start` is where the projected life before the flip begins: the veg
    date, or the cut date for a clone.
    """
    ref = ref or today()
    runs: dict[tuple, list[Plant]] = {}
    for p in plants:
        stage = p.space.stage if p.space else None
        if p.status == PlantStatus.vegetative and stage == SpaceStage.vegetative:
            cut, veg = None, veg_since(p) or ref
        elif clones and p.status == PlantStatus.clone and stage == SpaceStage.clone:
            cut = clone_since(p) or ref
            veg = max(cut + timedelta(weeks=shelf_weeks), ref)
        else:
            continue
        flip = max(veg + timedelta(weeks=veg_weeks), ref)
        key = (p.group_id or f"p{p.id}", flip, p.flower_days, cut is not None)
        runs.setdefault(key, []).append((p, cut, veg))

    rows = []
    for (_, flip, days, _), members in sorted(
        runs.items(), key=lambda kv: (kv[0][1], str(kv[0][0]))
    ):
        members.sort(key=lambda m: m[0].label)
        ps = [m[0] for m in members]
        first = ps[0]
        unit = first.group if first.group_id else LonePlant(first)
        veg = min(m[2] for m in members)
        cuts = [m[1] for m in members if m[1]]
        cut = min(cuts) if cuts else None
        rows.append(
            {
                "id": first.id,
                "href": f"/plants/{first.id}" if len(ps) == 1 else unit.href,
                "number": unit.number,
                "label": first.label if len(ps) == 1 else f"{unit.label} ×{len(ps)}",
                "start": flip.isoformat(),
                "end": (flip + timedelta(days=days)).isoformat(),
                "pre_start": (cut or veg).isoformat(),
                "days": days,
                "color": unit.color,
                "status": "projected",
                "space": None,
                "strains": sorted({p.strain.name for p in ps}),
                "plant_count": len(ps),
                "progress": 0,
                "day_of_flower": None,
                "projected": True,
                "veg_since": veg.isoformat(),
                "cut_on": cut.isoformat() if cut else None,
                "plants": [p.label for p in ps],
            }
        )
    return rows


def recent_rows(rows: list[dict], *, ref: date | None = None, limit: int = 33) -> list[dict]:
    """Every current row, plus the latest finished ones from the last year, up to `limit`
    rows in all. Rows come oldest first, as timeline_rows() and space_rows() return them,
    and keep that order.

    Current means still going: a run not yet ended, or a stay still open. Those always
    show, however many there are and however early they started. The cap used to keep the
    33 latest by start, which dropped Green Crack c1 c1, on the clone shelf since Oct 13,
    from the Clone Shelf chart while its card still showed it.
    """
    ref = ref or today()
    since = (ref - timedelta(days=365)).isoformat()

    def current(r: dict) -> bool:
        return bool(r.get("open")) or r["end"] > ref.isoformat()

    dated = [r for r in rows if r["end"] and r["end"] >= since]
    finished = [r for r in dated if not current(r)]
    room = max(limit - (len(dated) - len(finished)), 0)
    keep = {id(r) for r in finished[len(finished) - room :]} if room else set()
    return [r for r in dated if current(r) or id(r) in keep]


def history_rows(plants: Iterable[Plant], *, ref: date | None = None) -> list[dict]:
    """Every plant ever recorded, a row each, made of the stretches it spent in each stage.

    The plant page's life strip laid on a calendar. Harvested and killed are where a row
    ends, not stages, so they are not drawn as sections: `ended` says which, on `end`.
    Back-to-back stretches in one stage (a flowering plant moved rooms) are one section.
    A plant from before the event log has no stages, only its start and end dates, and
    is drawn as one unrecorded section, unless its first event says what it was before.
    """
    from .lifecycle import stage_spans

    ref = ref or today()
    gone = (PlantStatus.harvested, PlantStatus.killed)
    rows = []
    for p in plants:
        segments: list[dict] = []
        spans = stage_spans(p, ref=ref)
        log = sorted(p.events, key=lambda e: (e.on, e.id or 0))
        # The first event can say what the plant was before it ("vegetative -> killed"),
        # which is all some plants logged. That stage runs from the start date, or is a
        # single day where there is none.
        if log and log[0].from_status and log[0].from_status not in gone:
            first = log[0].on
            begin = p.started_on if p.started_on and p.started_on < first else first
            spans.insert(
                0,
                {
                    "status": log[0].from_status,
                    "start": begin,
                    "end": first,
                    "days": (first - begin).days,
                },
            )
        for sp in spans:
            if sp["status"] in gone:
                continue
            if segments and segments[-1]["status"] == sp["status"].value:
                segments[-1]["end"] = sp["end"].isoformat()
                segments[-1]["days"] += sp["days"]
                continue
            segments.append(
                {
                    "status": sp["status"].value,
                    "start": sp["start"].isoformat(),
                    "end": sp["end"].isoformat(),
                    "days": sp["days"],
                }
            )
        born, died = life_span(p)
        if not segments and born:
            end = died or ref
            segments.append(
                {
                    "status": "unrecorded",
                    "start": born.isoformat(),
                    "end": end.isoformat(),
                    "days": (end - born).days,
                }
            )
        if not segments:
            continue
        ended = p.status.value if p.status in gone else None
        rows.append(
            {
                "id": p.id,
                "href": f"/plants/{p.id}",
                "label": p.label,
                "strains": [p.strain.name],
                "start": segments[0]["start"],
                "end": segments[-1]["end"],
                "segments": segments,
                "ended": ended,
                "end_reason": p.end_reason if ended else None,
                "days": sum(sg["days"] for sg in segments),
            }
        )
    rows.sort(key=lambda r: (r["start"], r["id"]))
    return rows


def timeline_bounds(rows: list[dict], *, pad_days: int = 7) -> tuple[date, date]:
    if not rows:
        t = today()
        return t.replace(day=1), t + timedelta(days=90)
    # Flower spans only. The pre-flower span is deliberately excluded: including it would
    # stretch the axis back months and squash the flower bars in the default view, which is
    # the one view that must not change. The renderer widens the axis itself when a view
    # actually draws pre-flower bars.
    starts = [date.fromisoformat(r["start"]) for r in rows if r.get("start")]
    ends = [date.fromisoformat(r["end"]) for r in rows if r.get("end")]
    if not starts or not ends:
        t = today()
        return t.replace(day=1), t + timedelta(days=90)
    return min(starts) - timedelta(days=pad_days), max(ends) + timedelta(days=pad_days)


# ---------------------------------------------------------------------------
# Text exports (Markdown for note apps such as Joplin, plus an ASCII Gantt)
# ---------------------------------------------------------------------------
def _next_month(d: date) -> date:
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1)


def ascii_timeline(rows: list[dict], *, width: int = 64, ref: date | None = None) -> str:
    """Plain-ASCII Gantt that survives any monospace renderer (Joplin, GitHub, terminals)."""
    if not rows:
        return "(no scheduled groups)"
    ref = ref or today()
    t0, t1 = timeline_bounds(rows, pad_days=0)
    t0 = t0.replace(day=1)
    total = max((t1 - t0).days, 1)

    def pos(d: date) -> int:
        return round((d - t0).days * width / total)

    label_w = max(len(r["label"]) for r in rows) + 1
    hdr = [" "] * width
    tick = ["-"] * width
    m = t0
    while m <= t1:
        p = pos(m)
        for i, ch in enumerate(m.strftime("%b").upper()):
            if p + i < width:
                hdr[p + i] = ch
        if p < width:
            tick[p] = "+"
        m = _next_month(m)
    tp = pos(ref)
    if 0 <= tp < width:
        tick[tp] = "*"

    lines = [" " * label_w + "|" + "".join(hdr), " " * label_w + "|" + "".join(tick)]
    for r in rows:
        s, e = pos(date.fromisoformat(r["start"])), pos(date.fromisoformat(r["end"]))
        bar = [" "] * width
        for i in range(s, min(max(e, s + 1), width)):
            bar[i] = "="
        lines.append(f"{r['label']:<{label_w}}|{''.join(bar)} {r['days']}d")
    lines.append(" " * label_w + "|" + "".join(tick))
    lines.append(f"{'':<{label_w}} * = today ({ref:%b %d})")
    return "\n".join(lines)


def markdown_export(groups: Iterable[Group], *, ref: date | None = None) -> str:
    """The bulleted-groups + schedule-table format used in grow notes."""
    ref = ref or today()
    groups = sorted(groups, key=lambda g: g.number)
    out = ["# Cultivation schedule", "", f"_Generated {ref:%b %d, %Y}_", "", "## Groups", ""]
    for g in groups:
        alive = ", ".join(p.label for p in g.living_plants) or "_(empty)_"
        dead = ", ".join(f"~~{p.label}~~" for p in g.killed_plants)
        line = f"- **{g.label}** — {alive}"
        if dead:
            line += f"  \n  killed: {dead}"
        out.append(line)
    out += ["", "## Schedule", "", "| date | event |", "| ---: | --- |"]
    for e in events(groups):
        out.append(f"| {e.on:%b %d} | {e.label} |")
    rows = timeline_rows(groups, ref=ref)
    out += ["", "## Timeline", "", "```", ascii_timeline(rows, ref=ref), "```", ""]
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Plant counts
# ---------------------------------------------------------------------------
def plant_counts(plants: Iterable[Plant]) -> dict[str, int]:
    counts = {s.value: 0 for s in PlantStatus}
    for p in plants:
        counts[p.status.value] += 1
    return counts
