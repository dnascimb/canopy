"""Plant lifecycle: recording what happened, and reading the schedule back off it.

A plant owns its own schedule. `plant_events` is the record of every step it took, and
`Plant.flower_start` is simply the last time it entered flower. Groups are containers —
their dates are the span of the plants inside them — so the same call flips one plant or
a hundred, and a plant with no group is scheduled exactly like one in a group.

Everything that changes a plant's status should come through here, so nothing slips into
a new state without leaving a trace.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from datetime import date

from sqlalchemy import event, inspect

from ..extensions import db
from ..models import GroupStatus, Plant, PlantEvent, PlantStatus, Space, SpaceStage


def record(
    plant: Plant,
    to_status: PlantStatus,
    *,
    on: date,
    space: Space | None = None,
    note: str | None = None,
) -> PlantEvent | None:
    """Move *plant* to *to_status* and log it. No-op when nothing would change."""
    if plant.status == to_status and (space is None or plant.space_id == space.id):
        return None
    event = PlantEvent(
        plant=plant,
        on=on,
        from_status=plant.status,
        to_status=to_status,
        space=space if space is not None else plant.space,
        note=note,
    )
    plant.status = to_status
    if space is not None:
        plant.space = space
    db.session.add(event)
    return event


def born(
    plant: Plant,
    *,
    on: date,
    space: Space | None = None,
    note: str | None = None,
) -> PlantEvent:
    """The first row in a plant's log.

    Not a transition — a plant arrives already in some state — so `record()` would see
    nothing changing and write nothing. `from_status` is None, which reads as
    "started as a clone" rather than "None to clone".
    """
    event = PlantEvent(
        plant=plant,
        on=on,
        from_status=None,
        to_status=plant.status,
        space=space if space is not None else plant.space,
        note=note,
    )
    db.session.add(event)
    return event


def _today() -> date:
    from . import scheduling

    return scheduling.today()


FUTURE_FLIP = "A flip date can't be in the future — record it on the day it goes into flower."


def set_flip(
    plants: Iterable[Plant],
    on: date,
    *,
    days: int | None = None,
    space: Space | None = None,
    note: str | None = None,
) -> int:
    """Record that *plants* went into flower on *on*, replacing any flip they already had.

    A flip is something that happened, so *on* cannot be after today — Canopy records what
    was done, it does not hold plans. Raises ValueError for a future date.

    Idempotent: re-flipping to the same date rewrites the one event rather than stacking
    duplicates, so correcting a date never leaves a trail of contradictory flips.
    """
    if on > _today():
        raise ValueError(FUTURE_FLIP)
    n = 0
    for p in plants:
        if p.status == PlantStatus.killed:
            continue
        for stale in [e for e in p.events if e.to_status == PlantStatus.flowering]:
            p.events.remove(stale)
            db.session.delete(stale)
        db.session.add(
            PlantEvent(
                plant=p,
                on=on,
                from_status=None if p.status == PlantStatus.flowering else p.status,
                to_status=PlantStatus.flowering,
                space=space if space is not None else p.space,
                note=note,
            )
        )
        p.status = PlantStatus.flowering
        if space is not None:
            p.space = space
        if days is not None:
            p.flower_days_override = days
        n += 1
    return n


def clear_flip(plants: Iterable[Plant]) -> int:
    """Un-schedule: drop the flowering events, so the plants read as never flipped."""
    n = 0
    for p in plants:
        stale = [e for e in p.events if e.to_status == PlantStatus.flowering]
        for e in stale:
            p.events.remove(e)
            db.session.delete(e)
        n += len(stale)
    return n


def history(plant: Plant) -> list[PlantEvent]:
    """Oldest first — what the plant page draws its lifecycle strip from."""
    return sorted(plant.events, key=lambda e: (e.on, e.id or 0))


def stage_spans(plant: Plant, *, ref: date | None = None) -> list[dict]:
    """Contiguous stretches the plant spent in each status.

    Returns `{status, start, end, days}` per stretch, the last one running to *ref*
    (or to the plant's end date if it is finished).
    """
    events = history(plant)
    if not events:
        return []
    stop = plant.ended_on or ref or date.today()
    spans = []
    for i, e in enumerate(events):
        later = events[i + 1] if i + 1 < len(events) else None
        end = later.on if later else stop
        if end < e.on:
            end = e.on
        spans.append(
            {
                "status": e.to_status,
                "start": e.on,
                "end": end,
                "days": (end - e.on).days,
                # A stretch is only a measurement once it has finished. The last one is
                # still running unless the plant itself has ended.
                "closed": later is not None or plant.ended_on is not None,
            }
        )
    return spans


def group_status(group):
    """What a group's plants say it is.

    Flowering while any living plant is in flower. Once a plant has been harvested and
    nothing is left in flower it is drying, or done if the grower already said so. Otherwise
    vegetative while anything is alive in it. A group with nothing alive and nothing
    harvested (every plant culled, or no plants yet) keeps whatever it was set to.
    """
    statuses = {p.status for p in group.plants}
    if PlantStatus.flowering in statuses:
        return GroupStatus.flowering
    if PlantStatus.harvested in statuses:
        return group.status if group.status == GroupStatus.done else GroupStatus.drying
    if statuses & {PlantStatus.clone, PlantStatus.vegetative}:
        return GroupStatus.vegetative
    return group.status


def sync_group(group):
    """Bring a group's status, and its flowering space, in line with its plants.

    The plants are the record; a group is a container, so when the two disagree the group
    is what changes. While it is flowering, its space is the flowering room its plants are
    in. Returns the new status if it changed, else None.
    """
    if group is None:
        return None
    if group.status == GroupStatus.flowering or group_status(group) == GroupStatus.flowering:
        rooms = Counter(
            p.space
            for p in group.plants
            if p.status == PlantStatus.flowering
            and p.space is not None
            and p.space.stage == SpaceStage.flowering
        )
        if rooms and group.space not in rooms:
            group.space = rooms.most_common(1)[0][0]
    status = group_status(group)
    if status == group.status:
        return None
    group.status = status
    return status


def watch() -> None:
    """Keep every group in line with its plants on each flush, whatever changed them.

    Registered ahead of the change log's hook, so a status this sets is logged with the
    plant change that caused it.
    """
    if not event.contains(db.session, "before_flush", _sync_on_flush):
        event.listen(db.session, "before_flush", _sync_on_flush)


def _sync_on_flush(session, _ctx, _instances) -> None:
    from ..models import Group

    touched = set()
    for obj in (*session.new, *session.dirty):
        if isinstance(obj, Plant):
            touched.add(obj.group)
            # A plant moved out of a group leaves the old one to settle too.
            old = inspect(obj).attrs.group.history.deleted
            touched.update(old or ())
        elif isinstance(obj, PlantEvent) and obj.plant is not None:
            touched.add(obj.plant.group)
        elif isinstance(obj, Group):
            touched.add(obj)
    for group in touched:
        if group is not None and group not in session.deleted:
            sync_group(group)


def settle_group(group) -> bool:
    """Bring the group in line with its plants; True if that left it drying.

    What the harvest and plant-status routes call so they can say so in their message. The
    flush hook would make the same change anyway.
    """
    return sync_group(group) == GroupStatus.drying
