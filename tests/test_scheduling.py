from datetime import date, timedelta

from canopy.extensions import db
from canopy.models import Group, Plant, Space, Strain
from canopy.services import scheduling as sched

REF = date(2026, 9, 7)


def groups():
    return db.session.query(Group).all()


def test_today_uses_override(app):
    assert sched.today() == REF


def test_events_sorted_ends_before_starts(app):
    ev = sched.events(groups())
    dates = [e.on for e in ev]
    assert dates == sorted(dates)
    # Sep 22: Grp 6 ends and Grp 12 starts — end must come first.
    sep22 = [e for e in ev if e.on == date(2026, 9, 22)]
    assert [e.kind for e in sep22] == ["end", "start"]
    assert sep22[0].label == "Grp 6 end flower (70 days)"
    assert sep22[1].label == "Grp 12 start flower"


def test_upcoming_window(app):
    up = sched.upcoming(groups(), days=30, ref=REF)
    assert {(e.on, e.kind) for e in up} == {
        (date(2026, 9, 22), "end"),
        (date(2026, 9, 22), "start"),
    }


def test_timeline_rows_shape(app):
    rows = sched.timeline_rows(groups(), ref=REF)
    assert [r["label"] for r in rows][:3] == ["Goji 3x", "Grp 1", "Grp 2"]
    g7 = next(r for r in rows if r["number"] == 7)
    assert g7["days"] == 112 and g7["end"] == "2026-11-17"
    assert g7["day_of_flower"] == 42
    assert g7["strains"] == ["EQ Haze", "Durban Poison"]
    assert all("start" not in r or r["start"] for r in rows)
    assert not any(r["label"] == "Next up" for r in rows)  # unscheduled groups excluded


def test_timeline_bounds_pads(app):
    rows = sched.timeline_rows(groups(), ref=REF)
    t0, t1 = sched.timeline_bounds(rows, pad_days=7)
    assert t0 == date(2026, 5, 5)
    assert t1 == date(2026, 12, 27)


def _run(label, *, flip, days=70):
    """A plant of its own on a known run, flipped *flip* for *days*."""
    from canopy.services import lifecycle

    p = Plant(label=label, strain=db.session.query(Strain).first())
    db.session.add(p)
    lifecycle.set_flip([p], flip, days=days)
    db.session.commit()
    return p


def test_a_run_harvested_early_ends_the_day_it_came_down(app):
    """The Super Blue Haze case: flipped for 77 days, harvested on day 49.

    The group said "the calendar says this group should be flowering, but it is marked
    drying" — the projection overruling what happened. What happens to the plant rules:
    its run ends on the harvest, and everything built on the dates follows.
    """
    from canopy.models import GroupStatus, PlantStatus
    from canopy.services import lifecycle

    g = Group(number=901, name="Early harvest", color="#123456")
    db.session.add(g)
    a, b = (
        _run("Early A", flip=date(2026, 7, 20), days=77),
        _run("Early B", flip=date(2026, 7, 20), days=77),
    )
    a.group = b.group = g
    down = date(2026, 9, 6)
    for p in (a, b):
        lifecycle.record(p, PlantStatus.harvested, on=down)
    lifecycle.settle_group(g)
    db.session.commit()

    assert a.flower_end == down and g.flower_end == down
    assert not g.is_flowering_on(REF) and not a.is_flowering_on(down)
    assert a.is_flowering_on(down - timedelta(days=1))
    assert g.status == GroupStatus.drying, "harvesting its plants settled the group"
    row = next(r for r in sched.timeline_rows(groups(), ref=REF) if r["label"] == g.label)
    assert row["end"] == down.isoformat(), "the bar stops at the harvest"


def test_a_plant_still_flowering_past_its_projection_is_still_flowering(app):
    p = _run("Running long", flip=date(2026, 6, 1), days=63)  # projected to end Aug 3
    assert p.status.value == "flowering"
    assert p.is_flowering_on(REF), "not harvested, so still in flower today"
    assert p.flower_end == REF + timedelta(days=1)


def test_a_culled_plant_ends_its_run_on_the_cull(app):
    from canopy.models import PlantStatus
    from canopy.services import lifecycle

    p = _run("Culled mid-run", flip=date(2026, 8, 1))
    lifecycle.record(p, PlantStatus.killed, on=date(2026, 8, 20))
    db.session.commit()
    assert p.flower_end == date(2026, 8, 20)


def test_a_flip_cannot_be_dated_in_the_future(app):
    """Canopy records what happened; a flip dated ahead of time is a plan, and it has none."""
    import pytest

    from canopy.services import lifecycle

    p = Plant(label="Not yet", strain=db.session.query(Strain).first())
    db.session.add(p)
    with pytest.raises(ValueError, match="future"):
        lifecycle.set_flip([p], REF + timedelta(days=1))
    assert p.flower_start is None
    lifecycle.set_flip([p], REF)  # today is fine
    assert p.flower_start == REF


def test_ascii_timeline_is_plain_ascii(app):
    rows = sched.timeline_rows(groups(), ref=REF)
    art = sched.ascii_timeline(rows, ref=REF)
    assert art.isascii()
    lines = art.splitlines()
    assert lines[0].lstrip().startswith("|MAY")
    assert any(line.startswith("Grp 7 ") and line.rstrip().endswith("112d") for line in lines)
    assert "* = today (Sep 07)" in art
    assert sched.ascii_timeline([], ref=REF) == "(no scheduled groups)"


def test_markdown_export_contains_groups_table_and_timeline(app):
    md = sched.markdown_export(groups(), ref=REF)
    assert "## Groups" in md and "## Schedule" in md and "## Timeline" in md
    assert "- **Grp 1** — Swazipulco F2, Gorilla Snacks I" in md
    assert "~~Lemon Lime Haze 1~~" in md
    assert "| Nov 17 | Grp 7 end flower (112 days) |" in md
    assert "```" in md


def test_plant_counts(app):
    counts = sched.plant_counts(db.session.query(Plant).all())
    assert counts["killed"] == 6
    assert counts["flowering"] == 10
    assert counts["clone"] == 3


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def units():
    return sched.scheduled_units(groups(), db.session.query(Plant).all())


def test_timeline_rows_link_a_lone_plant_to_its_own_page(app):
    """A lone plant is not a group, so "/groups/<id>" was a 404 on every one of them."""
    p = Plant(
        label="solo",
        strain=db.session.query(Strain).first(),
        space=db.session.query(Space).filter_by(name="Flower Room").one(),
    )
    db.session.add(p)
    from canopy.services import lifecycle

    lifecycle.set_flip([p], date(2026, 8, 1), days=60)
    db.session.commit()

    rows = sched.timeline_rows(units(), ref=REF)
    solo = next(r for r in rows if r["label"] == "solo")
    assert solo["href"] == f"/plants/{p.id}"
    assert all(r["href"] == f"/groups/{r['id']}" for r in rows if r["label"] != "solo")
    # And it is not the same grey as every other lone plant.
    assert solo["color"] != "#9e9e9e"


def test_a_flip_moves_plants_into_flower(app):
    """Recording a flip puts the plants in flower, in the space it names."""
    from canopy.models import PlantStatus, Space
    from canopy.services import lifecycle

    shelf = db.session.query(Space).filter_by(name="Clone Shelf").one()
    flower = db.session.query(Space).filter_by(name="Flower Room").one()
    p = Plant(
        label="unrooted",
        strain=db.session.query(Strain).first(),
        status=PlantStatus.clone,
        space=shelf,
    )
    db.session.add(p)
    assert p.space is shelf
    lifecycle.set_flip([p], REF, space=flower)
    db.session.commit()
    assert p.status == PlantStatus.flowering and p.space_id == flower.id


def test_same_day_veg_then_flip_is_not_the_end_of_the_run(app):
    """PNG 1 and 2 went into veg and into flower on the same day, then were culled weeks on."""
    from canopy.models import PlantEvent, PlantStatus
    from canopy.services import lifecycle

    p = Plant(label="Same day", strain=db.session.query(Strain).first(), status=PlantStatus.clone)
    db.session.add(p)
    on = date(2026, 8, 1)
    db.session.add(PlantEvent(plant=p, on=on, to_status=PlantStatus.vegetative))
    db.session.flush()
    lifecycle.set_flip([p], on)
    db.session.flush()
    lifecycle.record(p, PlantStatus.killed, on=date(2026, 8, 25))
    db.session.commit()
    assert p.flower_start == on and p.flower_end == date(2026, 8, 25)


def test_moving_a_flowering_plant_does_not_restart_its_run(app):
    """A male parked on the clone shelf for pollen logs flowering -> flowering."""
    from canopy.models import PlantEvent, PlantStatus

    p = _run("Pollen male", flip=date(2026, 8, 20), days=60)
    db.session.add(
        PlantEvent(
            plant=p,
            on=date(2026, 9, 1),
            from_status=PlantStatus.flowering,
            to_status=PlantStatus.flowering,
            note="Moved to the clone shelf.",
        )
    )
    db.session.commit()
    assert p.flower_start == date(2026, 8, 20)
    assert p.flower_end == date(2026, 10, 19)


def test_a_lone_plant_reports_its_own_state(app):
    from canopy.models import GroupStatus, PlantStatus
    from canopy.services import lifecycle

    p = _run("Lone", flip=date(2026, 8, 1))
    assert sched.LonePlant(p).status == GroupStatus.flowering
    lifecycle.record(p, PlantStatus.harvested, on=date(2026, 9, 1))
    db.session.commit()
    assert sched.LonePlant(p).status == GroupStatus.drying


def test_a_group_run_names_only_the_plants_that_flipped(app):
    """A male moved into the flower room starts a run of one; his siblings stay in veg."""
    from canopy.services import lifecycle

    strains = db.session.query(Strain).limit(2).all()
    g = Group(number=900, name="Siblings")
    db.session.add(g)
    for i in range(3):
        db.session.add(Plant(label=f"sib {i}", strain=strains[0], group=g))
    male = Plant(label="sib male", strain=strains[1], group=g)
    db.session.add(male)
    db.session.flush()
    lifecycle.set_flip([male], REF)
    db.session.commit()

    row = next(r for r in sched.timeline_rows(groups(), ref=REF) if r["number"] == g.number)
    assert row["plant_count"] == 1
    assert row["strains"] == ["sib male"]
    assert (g.run_summary(), g.run_note) == ("sib male", "3 not in flower")
    assert len(g.living_plants) == 4  # the rest are still in the group


def _stage_space(stage: str) -> Space:
    return next(s for s in db.session.query(Space).all() if s.stage.value == stage)


def test_space_rows_draw_each_stay_from_the_event_log(app):
    """The Clone and Veg tabs: first in to last out, or to today while still there."""
    from canopy.models import PlantStatus
    from canopy.services import lifecycle

    shelf, veg = _stage_space("clone"), _stage_space("vegetative")
    strain = db.session.query(Strain).first()
    moved = Plant(label="Moved On", strain=strain)
    staying = Plant(label="Still Rooting", strain=strain)
    culled = Plant(label="Culled Cut", strain=strain)
    db.session.add_all([moved, staying, culled])
    for p in (moved, staying, culled):
        lifecycle.record(p, PlantStatus.clone, on=date(2026, 8, 1), space=shelf)
    lifecycle.record(moved, PlantStatus.vegetative, on=date(2026, 8, 15), space=veg)
    lifecycle.record(culled, PlantStatus.killed, on=date(2026, 8, 5), space=shelf)
    db.session.commit()

    rows = {r["label"]: r for r in sched.space_rows([moved, staying, culled], shelf, ref=REF)}
    assert (rows["Moved On"]["start"], rows["Moved On"]["end"]) == ("2026-08-01", "2026-08-15")
    assert rows["Moved On"]["open"] is False and rows["Moved On"]["days"] == 14
    assert rows["Still Rooting"]["end"] == REF.isoformat() and rows["Still Rooting"]["open"]
    assert "Culled Cut" not in rows, "culled plants leave the timeline, as in flower"

    veg_rows = sched.space_rows([moved, staying], veg, ref=REF)
    assert [(r["label"], r["start"], r["open"]) for r in veg_rows] == [
        ("Moved On", "2026-08-15", True)
    ]


def test_space_rows_skip_a_move_taken_back_the_same_day(app):
    from canopy.models import PlantStatus
    from canopy.services import lifecycle

    shelf, veg = _stage_space("clone"), _stage_space("vegetative")
    p = Plant(label="Wrong Tent", strain=db.session.query(Strain).first())
    db.session.add(p)
    lifecycle.record(p, PlantStatus.clone, on=date(2026, 8, 1), space=shelf)
    lifecycle.record(p, PlantStatus.vegetative, on=date(2026, 8, 20), space=veg)
    lifecycle.record(p, PlantStatus.clone, on=date(2026, 8, 20), space=shelf)
    db.session.commit()
    assert sched.space_rows([p], veg, ref=REF) == []


def test_space_rows_carry_the_life_around_a_stay_for_full_cycle(app):
    from canopy.models import PlantStatus
    from canopy.services import lifecycle

    shelf, veg = _stage_space("clone"), _stage_space("vegetative")
    p = Plant(label="Whole Life", strain=db.session.query(Strain).first())
    db.session.add(p)
    lifecycle.record(p, PlantStatus.clone, on=date(2026, 7, 1), space=shelf)
    lifecycle.record(p, PlantStatus.vegetative, on=date(2026, 7, 20), space=veg)
    lifecycle.record(p, PlantStatus.clone, on=date(2026, 8, 10), space=shelf)
    db.session.commit()

    (row,) = sched.space_rows([p], veg, ref=REF)
    assert row["pre_start"] == "2026-07-01", "life before it came in"
    assert row["post_end"] == REF.isoformat() and row["post_open"], "still alive elsewhere"
    (shelf_row,) = sched.space_rows([p], shelf, ref=REF)
    assert shelf_row["open"] and shelf_row["pre_start"] is None and shelf_row["post_end"] is None


def test_history_rows_lay_every_plant_out_by_stage(app):
    """One row per plant, killed and harvested included, no cap; stages are sections."""
    from canopy.models import PlantStatus
    from canopy.services import lifecycle

    shelf, veg = _stage_space("clone"), _stage_space("vegetative")
    p = Plant(label="Seed To Cull", strain=db.session.query(Strain).first())
    db.session.add(p)
    lifecycle.record(p, PlantStatus.clone, on=date(2026, 6, 1), space=shelf)
    lifecycle.record(p, PlantStatus.vegetative, on=date(2026, 6, 15), space=veg)
    lifecycle.record(p, PlantStatus.killed, on=date(2026, 7, 1), space=veg)
    p.ended_on, p.end_reason = date(2026, 7, 1), "Hermie"
    db.session.commit()

    plants = db.session.query(Plant).all()
    rows = sched.history_rows(plants, ref=REF)
    row = next(r for r in rows if r["id"] == p.id)
    assert [(s["status"], s["start"], s["end"]) for s in row["segments"]] == [
        ("clone", "2026-06-01", "2026-06-15"),
        ("vegetative", "2026-06-15", "2026-07-01"),
    ]
    assert (row["ended"], row["end_reason"]) == ("killed", "Hermie")
    assert len(rows) == len([q for q in plants if q.events or q.started_on])
    assert [r["start"] for r in rows] == sorted(r["start"] for r in rows)


def test_history_rows_read_the_stage_off_a_lone_kill_event(app):
    """A plant whose only event is "vegetative -> killed" was vegetative, not unrecorded."""
    from canopy.models import PlantEvent, PlantStatus

    p = Plant(
        label="Kill Only",
        strain=db.session.query(Strain).first(),
        status=PlantStatus.killed,
        started_on=date(2026, 8, 2),
        ended_on=date(2026, 9, 1),
    )
    db.session.add(p)
    db.session.add(
        PlantEvent(
            plant=p,
            on=date(2026, 9, 1),
            from_status=PlantStatus.vegetative,
            to_status=PlantStatus.killed,
        )
    )
    db.session.commit()
    row = next(r for r in sched.history_rows([p], ref=REF))
    assert [(s["status"], s["start"], s["end"]) for s in row["segments"]] == [
        ("vegetative", "2026-08-02", "2026-09-01")
    ]


def test_a_lone_plant_harvested_early_shows_the_days_it_ran(app):
    """Pacific Nepalese: planned for 70, chopped on day 61. Its bar said "70d" while
    drawing a 60-day bar, because a lone plant reported the plan, not the run."""
    from canopy.models import PlantStatus
    from canopy.services import lifecycle

    p = _run("Early chop", flip=date(2026, 7, 1))
    lifecycle.record(p, PlantStatus.harvested, on=date(2026, 8, 30))
    db.session.commit()
    assert sched.LonePlant(p).flower_days == 60
    row = next(r for r in sched.timeline_rows(units(), ref=REF) if r["label"] == "Early chop")
    assert row["days"] == 60
    # The plan is left as it was.
    assert p.flower_days == 70


def test_a_lone_plant_still_flowering_shows_its_plan(app):
    p = _run("Mid run", flip=date(2026, 9, 1), days=63)
    assert sched.LonePlant(p).flower_days == 63


def _vegging(label, *, cut_on, veg_on, group=None, days=None):
    """A cutting that rooted on the clone shelf and went into veg in the tent."""
    from canopy.models import PlantStatus
    from canopy.services import lifecycle

    shelf = db.session.query(Space).filter_by(name="Clone Shelf").one()
    tent = db.session.query(Space).filter_by(name="Veg Tent").one()
    p = Plant(
        label=label,
        strain=db.session.query(Strain).first(),
        status=PlantStatus.clone,
        space=shelf,
        group=group,
        flower_days_override=days,
    )
    db.session.add(p)
    db.session.flush()
    lifecycle.born(p, on=cut_on, space=shelf)
    lifecycle.record(p, PlantStatus.vegetative, on=veg_on, space=tent)
    db.session.commit()
    return p


def _projected(label):
    rows = sched.veg_projection(db.session.query(Plant).all(), ref=REF)
    return next(r for r in rows if label in r["plants"])


def test_projection_flips_five_weeks_after_entering_veg(app):
    """Counted from the day it went vegetative, not the day it was cut."""
    p = _vegging("Fresh veg", cut_on=date(2026, 8, 1), veg_on=date(2026, 8, 20), days=60)
    row = _projected("Fresh veg")
    assert sched.veg_since(p) == date(2026, 8, 20)
    assert row["start"] == "2026-09-24" and row["end"] == "2026-11-23"
    assert row["projected"] and row["pre_start"] == "2026-08-20"


def test_projection_flips_a_plant_past_five_weeks_today(app):
    _vegging("Old veg", cut_on=date(2026, 5, 1), veg_on=date(2026, 6, 1))
    assert _projected("Old veg")["start"] == REF.isoformat()


def test_a_move_between_veg_spaces_is_not_a_new_veg_start(app):
    from canopy.models import PlantStatus
    from canopy.services import lifecycle

    p = _vegging("Moved", cut_on=date(2026, 8, 1), veg_on=date(2026, 8, 10))
    shelf = db.session.query(Space).filter_by(name="Clone Shelf").one()
    tent = db.session.query(Space).filter_by(name="Veg Tent").one()
    lifecycle.record(p, PlantStatus.vegetative, on=date(2026, 8, 20), space=shelf)
    lifecycle.record(p, PlantStatus.vegetative, on=date(2026, 8, 25), space=tent)
    db.session.commit()
    assert sched.veg_since(p) == date(2026, 8, 10)


def test_projection_takes_only_the_veg_tent_and_shares_a_bar_per_group(app):
    g = Group(number=960, name="Pack", color="#123456")
    db.session.add(g)
    for i in range(3):
        _vegging(f"Pack {i}", cut_on=date(2026, 8, 1), veg_on=date(2026, 8, 15), group=g)
    rows = sched.veg_projection(db.session.query(Plant).all(), ref=REF)
    pack = [r for r in rows if r["label"].startswith("Pack")]
    assert len(pack) == 1 and pack[0]["label"] == "Pack ×3" and pack[0]["plant_count"] == 3
    assert pack[0]["href"] == f"/groups/{g.id}"
    # Nothing flowering or on the clone shelf is projected.
    projected = {name for r in rows for name in r["plants"]}
    for p in db.session.query(Plant):
        if p.label in projected:
            assert p.status.value == "vegetative" and p.space.name == "Veg Tent"


def test_dashboard_offers_the_projection(client):
    _vegging("Dash veg", cut_on=date(2026, 8, 1), veg_on=date(2026, 8, 20))
    html = client.get("/").get_data(as_text=True)
    assert "Project veg tent" in html and "data-projected" in html
    assert '"projected": true' in html and "Dash veg" in html


def _cutting(label, *, cut_on, group=None, days=None):
    from canopy.models import PlantStatus
    from canopy.services import lifecycle

    shelf = db.session.query(Space).filter_by(name="Clone Shelf").one()
    p = Plant(
        label=label,
        strain=db.session.query(Strain).first(),
        status=PlantStatus.clone,
        space=shelf,
        group=group,
        flower_days_override=days,
    )
    db.session.add(p)
    db.session.flush()
    lifecycle.born(p, on=cut_on, space=shelf)
    db.session.commit()
    return p


def test_clones_are_projected_only_when_asked(app):
    _cutting("Shelf cut", cut_on=date(2026, 9, 1))
    plants = db.session.query(Plant).all()
    assert not any("Shelf cut" in r["plants"] for r in sched.veg_projection(plants, ref=REF))
    row = next(
        r for r in sched.veg_projection(plants, ref=REF, clones=True) if "Shelf cut" in r["plants"]
    )
    assert row["cut_on"] == "2026-09-01" and row["pre_start"] == "2026-09-01"


def test_a_clone_goes_to_veg_three_weeks_after_the_cut_then_five_weeks_to_flip(app):
    _cutting("Young cut", cut_on=date(2026, 9, 1), days=60)
    row = next(
        r
        for r in sched.veg_projection(db.session.query(Plant).all(), ref=REF, clones=True)
        if "Young cut" in r["plants"]
    )
    assert row["veg_since"] == "2026-09-22"  # Sep 1 + 3 weeks
    assert row["start"] == "2026-10-27"  # + 5 weeks of veg
    assert row["end"] == "2026-12-26"


def test_a_clone_past_three_weeks_goes_to_veg_today(app):
    _cutting("Old cut", cut_on=date(2026, 7, 1))
    row = next(
        r
        for r in sched.veg_projection(db.session.query(Plant).all(), ref=REF, clones=True)
        if "Old cut" in r["plants"]
    )
    assert row["veg_since"] == REF.isoformat()
    assert row["start"] == (REF + timedelta(weeks=5)).isoformat()


def test_dashboard_offers_the_clone_projection(client):
    _cutting("Dash cut", cut_on=date(2026, 9, 1))
    html = client.get("/").get_data(as_text=True)
    assert "+ clones" in html and 'data-projected="all"' in html
    assert '"cut_on": "2026-09-01"' in html


def test_a_group_still_in_veg_is_not_on_the_flowering_chart(app):
    """Full cycle used to bring in unflipped groups, but never unflipped lone plants, so
    Pineapple Thai ×6 and Chillmatic ×9 showed while the rest of the veg tent did not."""
    g = Group(number=961, name="Still vegging", color="#123456")
    db.session.add(g)
    _vegging("Veg in group", cut_on=date(2026, 8, 1), veg_on=date(2026, 8, 15), group=g)
    _vegging("Veg alone", cut_on=date(2026, 8, 1), veg_on=date(2026, 8, 15))
    labels = [r["label"] for r in sched.timeline_rows(units(), ref=REF)]
    assert "Still vegging" not in labels and "Veg alone" not in labels
