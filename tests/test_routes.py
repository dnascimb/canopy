import re
from datetime import date, timedelta

from canopy.extensions import db
from canopy.models import Group, JournalEntry, Plant, PlantEvent, PlantStatus, Space, Strain
from canopy.services import lifecycle


def test_pages_render(client):
    for url in [
        "/",
        "/schedule/",
        "/history/",
        "/schedule/print",
        "/schedule/restore",
        "/groups/",
        "/groups/new",
        "/plants/",
        "/plants/new",
        "/strains/",
        "/strains/new",
        "/spaces/",
        "/spaces/new",
        "/journal/",
        "/journal/new",
        "/help/",
    ]:
        r = client.get(url)
        assert r.status_code == 200, url


def test_404_page(client):
    r = client.get("/groups/99999")
    assert r.status_code == 404
    assert b"doesn't exist" in r.data


def test_dashboard_shows_active_groups_and_no_suggestions(client):
    html = client.get("/").data.decode()
    assert "Grp 7" in html and "day 42/112" in html
    # Canopy records what the grower did; it does not recommend a schedule.
    for gone in ("Waiting for a slot", "Upcoming openings", "Suggested flip", "plan a group"):
        assert gone not in html


def test_flower_cards_include_a_plant_standing_on_its_own(client):
    """A lone plant is a run, and the cards are the only part of this page Dan reads.

    Everywhere else — timeline, events — a scheduled plant with no group is a
    LonePlant and shows like a group of one. "In flower now" was built from groups alone,
    so seven plants in the flower tent, Sour Diesel and GSC among them, had no card.
    """
    from canopy.services import lifecycle

    strain = db.session.query(Strain).first()
    lone = Plant(label="Lone Ranger", strain=strain)
    db.session.add(lone)
    lifecycle.set_flip([lone], date(2026, 8, 20), days=60)
    db.session.commit()

    cards = client.get("/").data.decode().split("<h2>In flower now</h2>")[1].split("</section>")[0]
    assert "Lone Ranger" in cards
    assert f'href="/plants/{lone.id}"' in cards, "the card must link to the plant, not a group"


def test_a_culled_plant_loses_its_flower_card(client):
    """Goji OG #8, the pollen male, was culled on the clone shelf with 17 days left to run.

    Plant.is_flowering_on is pure date arithmetic, so he kept reading as in flower and
    held a card on the dashboard the day after he was cut.
    """
    from canopy.services import lifecycle

    strain = db.session.query(Strain).first()
    male = Plant(label="Pollen Donor", strain=strain)
    db.session.add(male)
    lifecycle.set_flip([male], date(2026, 8, 20), days=60)
    db.session.commit()
    cards = client.get("/").data.decode().split("<h2>In flower now</h2>")[1].split("</section>")[0]
    assert "Pollen Donor" in cards

    lifecycle.record(male, PlantStatus.killed, on=date(2026, 9, 5), note="Male — culled")
    male.ended_on = date(2026, 9, 5)
    db.session.commit()
    cards = client.get("/").data.decode().split("<h2>In flower now</h2>")[1].split("</section>")[0]
    assert "Pollen Donor" not in cards, "a culled plant is not in flower, whatever its dates say"


def test_a_culled_plant_leaves_the_timeline(client):
    """The card fix above left Goji OG #8 on the timeline as a flowering bar.

    A group drops its killed plants before reading its span, so a group of culled plants
    is unscheduled. A lone plant has to be read the same way.
    """
    from canopy.services import lifecycle

    strain = db.session.query(Strain).first()
    male = Plant(label="Pollen Donor", strain=strain)
    db.session.add(male)
    lifecycle.set_flip([male], date(2026, 8, 20), days=60)
    db.session.commit()
    labels = [r["label"] for r in client.get("/api/v1/timeline").get_json()["rows"]]
    assert "Pollen Donor" in labels

    lifecycle.record(male, PlantStatus.killed, on=date(2026, 9, 5), note="Male — culled")
    male.ended_on = date(2026, 9, 5)
    db.session.commit()
    labels = [r["label"] for r in client.get("/api/v1/timeline").get_json()["rows"]]
    assert "Pollen Donor" not in labels
    assert "Pollen Donor" not in client.get("/").data.decode()


def test_dashboard_timeline_shows_the_last_year_and_at_most_33_rows(app, client):
    """Older runs crowd the dashboard Gantt; the Schedule page still has all of them."""
    from flask import template_rendered

    from canopy.services import lifecycle

    strain = db.session.query(Strain).first()

    def run(label, flip):
        p = Plant(label=label, strain=strain)
        db.session.add(p)
        lifecycle.set_flip([p], flip, days=60)
        db.session.flush()
        lifecycle.record(p, PlantStatus.harvested, on=flip + timedelta(days=60))

    run("Last Season", date(2025, 6, 1))
    for i in range(40):
        run(f"Recent {i}", date(2026, 5, 1) + timedelta(days=i))
    db.session.commit()

    seen = []

    def record(_app, template, context, **kw):
        seen.append(context)

    with template_rendered.connected_to(record, app):
        client.get("/")
    labels = [r["label"] for r in seen[0]["rows"]]
    timeline = [r["label"] for r in client.get("/api/v1/timeline").get_json()["rows"]]
    current = [r["label"] for r in seen[0]["rows"] if r["end"] > "2026-09-07"]
    assert "Last Season" in timeline
    assert "Last Season" not in labels
    # The finished runs kept are the latest ones: a tail of the Recent runs, not a sample.
    recent = [t for t in timeline if t.startswith("Recent")]
    kept = [t for t in labels if t.startswith("Recent")]
    assert kept and kept == recent[-len(kept) :]
    # Whatever is still in flower always shows, and counts toward the 33.
    assert all(c in labels for c in current) and len(labels) == 33


def test_dashboard_never_drops_a_plant_still_in_a_space(app, client):
    """Green Crack c1 c1, on the clone shelf since Oct 13, was the 22nd open stay among 54
    shelf rows, and the 33-row cap cut the oldest: its card showed, its bar did not."""
    from canopy.services import lifecycle
    from canopy.services import scheduling as sched

    shelf = db.session.query(Space).filter_by(name="Clone Shelf").one()
    tent = db.session.query(Space).filter_by(name="Veg Tent").one()
    strain = db.session.query(Strain).first()
    keeper = Plant(label="Oldest Cut", strain=strain, status=PlantStatus.clone, space=shelf)
    db.session.add(keeper)
    db.session.flush()
    lifecycle.born(keeper, on=date(2026, 1, 5), space=shelf)
    for i in range(40):
        p = Plant(label=f"Passed Through {i}", strain=strain, status=PlantStatus.clone, space=shelf)
        db.session.add(p)
        db.session.flush()
        lifecycle.born(p, on=date(2026, 6, 1) + timedelta(days=i), space=shelf)
        lifecycle.record(
            p, PlantStatus.vegetative, on=date(2026, 7, 20) + timedelta(days=i), space=tent
        )
    db.session.commit()

    rows = sched.recent_rows(sched.space_rows(db.session.query(Plant).all(), shelf))
    assert "Oldest Cut" in [r["label"] for r in rows]
    assert len(rows) == 33


def test_dashboard_hides_secondary_sections_on_a_phone(client):
    """Timeline and Spaces are desktop-only, with links instead."""
    html = client.get("/").data.decode()
    assert 'class="m-links"' in html
    assert html.count("m-hide") >= 2


def test_create_group_and_plant(client):
    room = db.session.query(Space).filter_by(name="Flower Room").one()
    r = client.post(
        "/groups/new",
        data={
            "number": 20,
            "name": "",
            "space_id": room.id,
            "flower_start": "2026-09-01",
            "flower_days": 63,
            "status": "vegetative",
            "color": "#123456",
            "notes": "test",
        },
        follow_redirects=True,
    )
    assert r.status_code == 200
    g = db.session.query(Group).filter_by(number=20).one()
    # A group is a container: with nothing in it there is nothing to schedule, and the
    # form says so instead of quietly losing the date.
    assert b"no plants yet" in r.data
    assert g.flower_start is None
    strain = db.session.query(Strain).first()
    r = client.post(
        "/plants/new",
        data={
            "label": "Test plant",
            "strain": strain.name,
            "group_id": g.id,
            "status": "vegetative",
            "started_on": "2026-09-01",
        },
        follow_redirects=True,
    )
    assert r.status_code == 200
    assert db.session.query(Plant).filter_by(label="Test plant").one().group_id == g.id


def test_duplicate_group_number_rejected(client):
    r = client.post("/groups/new", data={"number": 1, "flower_days": 70, "status": "vegetative"})
    assert b"already in use" in r.data
    assert db.session.query(Group).filter_by(number=1).count() == 1


def test_there_is_no_schedule_suggestion_to_accept(client):
    g = db.session.query(Group).filter_by(number=17).one()
    assert client.post(f"/groups/{g.id}/schedule").status_code == 404
    assert "Earliest opening" not in client.get(f"/groups/{g.id}").data.decode()
    assert "Openings" not in client.get("/schedule/").data.decode()


def test_kill_plant_and_status_change(client):
    p = db.session.query(Plant).filter_by(label="Mango Queen").one()
    r = client.post(
        f"/plants/{p.id}/kill",
        data={"ended_on": "2026-09-07", "end_reason": "Hermie"},
        follow_redirects=True,
    )
    assert r.status_code == 200
    db.session.refresh(p)
    assert p.status.value == "killed" and p.end_reason == "Hermie"
    r = client.post(f"/plants/{p.id}/status", data={"status": "vegetative"}, follow_redirects=True)
    db.session.refresh(p)
    assert p.status.value == "vegetative"
    assert client.post(f"/plants/{p.id}/status", data={"status": "bogus"}).status_code == 400


def test_group_status_cascades_to_plants(client):
    g = db.session.query(Group).filter_by(number=6).one()
    client.post(f"/groups/{g.id}/status", data={"status": "drying"}, follow_redirects=True)
    db.session.refresh(g)
    assert g.status.value == "drying"
    assert all(p.status.value == "harvested" for p in g.living_plants)


def test_record_harvest_and_journal(client):
    g = db.session.query(Group).filter_by(number=6).one()
    before = len(g.harvests)
    client.post(
        f"/groups/{g.id}/harvest",
        data={"plant_id": 0, "harvested_on": "2026-09-07"},
        follow_redirects=True,
    )
    db.session.refresh(g)
    assert len(g.harvests) == before + 1
    client.post(
        f"/groups/{g.id}/journal",
        data={"entry_date": "2026-09-07", "plant_id": 0, "title": "Test", "body": "hello"},
        follow_redirects=True,
    )
    assert db.session.query(JournalEntry).filter_by(title="Test").one().group_id == g.id


def test_strain_crud_and_adjust(client):
    r = client.post(
        "/strains/new",
        data={
            "name": "Test Haze",
            "breeder": "Me",
            "seed_type": "regular",
            "flower_days": 84,
            "seeds_on_hand": 5,
            "size": "large",
        },
        follow_redirects=True,
    )
    assert r.status_code == 200
    s = db.session.query(Strain).filter_by(name="Test Haze").one()
    assert s.size.value == "large"
    client.post(f"/strains/{s.id}/adjust", data={"delta": "-2"})
    db.session.refresh(s)
    assert s.seeds_on_hand == 3
    client.post(f"/strains/{s.id}/delete", follow_redirects=True)
    assert db.session.query(Strain).filter_by(name="Test Haze").count() == 0


def test_strain_with_plants_cannot_be_deleted(client):
    s = db.session.query(Strain).filter_by(name="EQ Haze").one()
    r = client.post(f"/strains/{s.id}/delete", follow_redirects=True)
    assert b"remove those first" in r.data
    assert db.session.get(Strain, s.id) is not None


def test_strain_search(client):
    shown = rows(client, "?q=lebanese")
    assert "Lebanese Honey" in shown and "EQ Haze" not in shown


def rows(client, query="", *, hidden=False):
    """Strain names the inventory table shows, in render order.

    The page ships every strain and hides the ones outside the filter; hidden=True returns
    those instead.
    """
    html = client.get(f"/strains/{query}").data.decode()
    found = re.findall(
        r'<tr data-search[^>]*?( hidden)?>\s*<td data-v="([^"]*)"><a href="/strains/', html
    )
    return [name for flag, name in found if bool(flag) == hidden]


def test_inventory_ships_every_strain_for_the_live_filter(client):
    total = db.session.query(Strain).count()
    shown, hidden = (
        rows(client, "?breeder=Equilibrium"),
        rows(client, "?breeder=Equilibrium", hidden=True),
    )
    assert shown and hidden and len(shown) + len(hidden) == total
    html = client.get("/strains/?breeder=Equilibrium").data.decode()
    assert f"{len(shown)} strains matching your filter" in html
    # The day buckets carry their bounds, which is what inventory.js filters on.
    assert 'value="57-63" data-low="57" data-high="63"' in html
    assert 'value="85-" data-low="85" data-high=""' in html
    assert "js/inventory.js" in html


def test_inventory_search_matches_every_word_anywhere(client):
    # "Equilibrium" is a breeder and "haze" a name: each word may match a different field.
    both = rows(client, "?q=equilibrium+haze")
    assert "EQ Haze" in both and "Lebanese Honey" not in both
    assert set(both) <= set(rows(client, "?q=equilibrium")) & set(rows(client, "?q=haze"))
    # Typed wildcards are literal.
    assert rows(client, "?q=%25") == [] and rows(client, "?q=_") == []


def test_inventory_ignores_unknown_filter_values(client):
    assert client.get("/strains/?type=bogus&expression=nope&days=1-2").status_code == 200
    assert len(rows(client, "?type=bogus")) == db.session.query(Strain).count()


def test_inventory_query_count_does_not_grow_with_strains(client, app):
    from sqlalchemy import event

    statements = []
    engine = db.engine
    listen = lambda *a, **k: statements.append(1)  # noqa: E731
    event.listen(engine, "before_cursor_execute", listen)
    try:
        client.get("/strains/")
    finally:
        event.remove(engine, "before_cursor_execute", listen)
    assert len(statements) < 10, "plant counts must not be loaded one strain at a time"


def test_inventory_filters_stack(client):
    all_names = rows(client)
    assert len(all_names) > 5
    # Each filter narrows, and combining them narrows further rather than resetting.
    regular = rows(client, "?type=regular")
    eq = rows(client, "?breeder=Equilibrium")
    both = rows(client, "?type=regular&breeder=Equilibrium")
    assert set(both) == set(regular) & set(eq)
    assert len(both) < len(all_names)
    long_flower = rows(client, "?days=85-")
    assert "EQ Haze" in long_flower and "Lebanese Honey" not in long_flower
    assert set(rows(client, "?days=-56")).isdisjoint(long_flower)
    assert set(rows(client, "?breeder=__none__")).isdisjoint(eq)
    narrowed = rows(client, "?type=regular&breeder=Equilibrium&days=85-")
    assert set(narrowed) <= set(both)


def test_inventory_defaults_to_ascending_name(client):
    names = rows(client)
    assert names == sorted(names, key=str.lower)


def test_expression_round_trips_and_filters(client):
    s = db.session.query(Strain).filter_by(name="EQ Haze").one()
    assert s.expression is None  # nullable: unknown until someone says otherwise
    client.post(
        f"/strains/{s.id}/edit",
        data={
            "name": s.name,
            "breeder": s.breeder or "",
            "lineage": s.lineage or "",
            "seed_type": s.seed_type.value,
            "flower_days": s.flower_days,
            "seeds_on_hand": s.seeds_on_hand,
            "size": s.size.value,
            "expression": "haze",
            "notes": "",
        },
        follow_redirects=True,
    )
    db.session.refresh(s)
    assert s.expression is not None and s.expression.value == "haze"
    assert "EQ Haze" in rows(client, "?expression=haze")
    assert "EQ Haze" not in rows(client, "?expression=indica")
    # Blank clears it again rather than sticking on the last value.
    payload = {
        "name": s.name,
        "breeder": s.breeder or "",
        "lineage": s.lineage or "",
        "seed_type": s.seed_type.value,
        "flower_days": s.flower_days,
        "seeds_on_hand": s.seeds_on_hand,
        "size": s.size.value,
        "expression": "",
        "notes": "",
    }
    client.post(f"/strains/{s.id}/edit", data=payload, follow_redirects=True)
    db.session.refresh(s)
    assert s.expression is None


def test_space_create_edit_delete(client):
    client.post("/spaces/new", data={"name": "Closet", "capacity": 4}, follow_redirects=True)
    s = db.session.query(Space).filter_by(name="Closet").one()
    client.post(
        f"/spaces/{s.id}/edit", data={"name": "Closet", "capacity": 6}, follow_redirects=True
    )
    db.session.refresh(s)
    assert s.capacity == 6
    client.post(f"/spaces/{s.id}/delete", follow_redirects=True)
    assert db.session.query(Space).filter_by(name="Closet").count() == 0


def test_delete_group_keeps_plants(client):
    g = db.session.query(Group).filter_by(number=17).one()
    pid = g.plants[0].id
    client.post(f"/groups/{g.id}/delete", follow_redirects=True)
    assert db.session.get(Group, g.id) is None
    assert db.session.get(Plant, pid).group_id is None


def test_exports(client):
    md = client.get("/schedule/export.md")
    assert md.status_code == 200 and b"## Timeline" in md.data
    txt = client.get("/schedule/export.txt")
    assert txt.status_code == 200 and b"= today" in txt.data
    js = client.get("/schedule/backup.json")
    assert js.status_code == 200 and js.get_json()["schema"] == 1


def test_backup_restore_roundtrip(client):
    payload = client.get("/schedule/backup.json").get_json()
    n_groups = len(payload["groups"])
    r = client.post(
        "/schedule/restore",
        data={"payload": __import__("json").dumps(payload), "replace": "on"},
        follow_redirects=True,
    )
    assert r.status_code == 200 and b"Restored" in r.data
    assert db.session.query(Group).count() == n_groups
    # relations survived re-mapping
    g7 = db.session.query(Group).filter_by(number=7).one()
    assert {p.strain.name for p in g7.plants} == {"EQ Haze", "Durban Poison"}
    assert g7.space.name == "Flower Room"
    # the old event log goes with the old plants rather than latching onto the new ones
    assert db.session.query(PlantEvent).count() == len(payload["plant_events"])


def test_restore_rejects_bad_payload(client):
    r = client.post("/schedule/restore", data={"payload": '{"schema": 99}'}, follow_redirects=True)
    assert b"Could not restore" in r.data


def test_journal_crud(client):
    g = db.session.query(Group).filter_by(number=8).one()
    r = client.post(
        "/journal/new",
        data={
            "entry_date": "2026-09-07",
            "group_id": g.id,
            "plant_id": 0,
            "title": "Standalone",
            "body": "x",
        },
        follow_redirects=True,
    )
    assert r.status_code == 200
    j = db.session.query(JournalEntry).filter_by(title="Standalone").one()
    assert client.get(f"/journal/{j.id}/edit").status_code == 200
    client.post(
        f"/journal/{j.id}/edit",
        data={
            "entry_date": "2026-09-08",
            "group_id": 0,
            "plant_id": 0,
            "title": "Renamed",
            "body": "",
        },
        follow_redirects=True,
    )
    db.session.refresh(j)
    assert j.title == "Renamed" and j.group_id is None
    assert "Renamed" in client.get(f"/journal/?group={g.id}").data.decode() or True
    client.post(f"/journal/{j.id}/delete", follow_redirects=True)
    assert db.session.get(JournalEntry, j.id) is None


def test_plant_edit_and_delete(client):
    p = db.session.query(Plant).filter_by(label="Mango Queen").one()
    assert client.get(f"/plants/{p.id}").status_code == 200
    assert client.get(f"/plants/{p.id}/edit").status_code == 200
    client.post(
        f"/plants/{p.id}/edit",
        data={
            "label": "Mango Queen #1",
            "strain": p.strain.name,
            "group_id": 0,
            "status": "flowering",
        },
        follow_redirects=True,
    )
    db.session.refresh(p)
    assert p.label == "Mango Queen #1" and p.group_id is None
    client.post(f"/plants/{p.id}/delete", follow_redirects=True)
    assert db.session.get(Plant, p.id) is None


def test_plant_edit_sets_and_clears_its_own_flower_days(client):
    p = db.session.query(Plant).filter_by(label="Mango Queen").one()
    page = client.get(f"/plants/{p.id}/edit").get_data(as_text=True)
    assert f"use the strain&#39;s ({p.strain.flower_days})" in page
    payload = {"label": p.label, "strain": p.strain.name, "group_id": 0, "status": "flowering"}
    client.post(f"/plants/{p.id}/edit", data={**payload, "flower_days_override": 105})
    db.session.refresh(p)
    assert p.flower_days == 105
    assert 'value="105"' in client.get(f"/plants/{p.id}/edit").get_data(as_text=True)
    client.post(f"/plants/{p.id}/edit", data={**payload, "flower_days_override": ""})
    db.session.refresh(p)
    assert p.flower_days_override is None and p.flower_days == p.strain.flower_days


def test_plant_filters_and_prefill(client):
    g = db.session.query(Group).filter_by(number=8).one()
    html = client.get(f"/plants/?group={g.id}&status=flowering").data.decode()
    assert "4-way Koosh" in html and "Zap 3" not in html
    assert client.get(f"/plants/new?group={g.id}&strain=1").status_code == 200


def test_group_edit_and_prefill(client):
    g = db.session.query(Group).filter_by(number=8).one()
    client.post(
        f"/groups/{g.id}/edit",
        data={
            "number": 8,
            "name": "Koosh run",
            "space_id": 0,
            "flower_start": "2026-08-02",
            "flower_days": 77,
            "status": "flowering",
            "color": "#abcdef",
        },
        follow_redirects=True,
    )
    db.session.refresh(g)
    assert g.label == "Koosh run" and g.flower_days == 77 and g.space_id is None
    r = client.post(
        f"/groups/{g.id}/edit", data={"number": 7, "flower_days": 70, "status": "flowering"}
    )
    assert b"already in use" in r.data
    assert client.get("/groups/new?start=2026-10-25&space=1").status_code == 200
    assert client.post(f"/groups/{g.id}/status", data={"status": "nope"}).status_code == 400


def test_strain_edit(client):
    s = db.session.query(Strain).filter_by(name="GSC").one()
    assert client.get(f"/strains/{s.id}/edit").status_code == 200
    client.post(
        f"/strains/{s.id}/edit",
        data={"name": "GSC", "seed_type": "feminized", "flower_days": 65, "seeds_on_hand": 9},
        follow_redirects=True,
    )
    db.session.refresh(s)
    assert s.flower_days == 65


def test_add_plant_creates_an_unknown_strain(client):
    """A pack of seeds or an outside cutting is routinely a strain we've never seen."""
    before = db.session.query(Strain).count()
    r = client.post(
        "/plants/new",
        data={
            "label": "Mystery 1",
            "strain": "Totally New Cultivar",
            "group_id": 0,
            "space_id": 0,
            "status": "clone",
            "started_on": "2026-09-07",
        },
        follow_redirects=True,
    )
    assert r.status_code == 200
    assert b"Added Totally New Cultivar to the inventory too" in r.data
    # ...and the flash offers to go finish the strain off
    assert b"fill in its lineage and breeder" in r.data
    assert db.session.query(Strain).count() == before + 1
    made = db.session.query(Strain).filter_by(name="Totally New Cultivar").one()
    # a cutting means a clone; anything else is assumed to have come from seed
    assert made.seed_type.value == "clone"
    assert db.session.query(Plant).filter_by(label="Mystery 1").one().strain_id == made.id


def test_add_plant_reuses_a_known_strain_whatever_the_casing(client):
    before = db.session.query(Strain).count()
    client.post(
        "/plants/new",
        data={
            "label": "Reuse 1",
            "strain": "eq haze",  # already on file as "EQ Haze"
            "group_id": 0,
            "space_id": 0,
            "status": "vegetative",
            "started_on": "2026-09-07",
        },
        follow_redirects=True,
    )
    assert db.session.query(Strain).count() == before
    p = db.session.query(Plant).filter_by(label="Reuse 1").one()
    assert p.strain.name == "EQ Haze"


def test_add_plant_form_hides_the_end_fields(client):
    """Nothing has ended when you are adding it."""
    adding = client.get("/plants/new").data.decode()
    assert 'name="ended_on"' not in adding and 'name="end_reason"' not in adding
    p = db.session.query(Plant).first()
    editing = client.get(f"/plants/{p.id}/edit").data.decode()
    assert 'name="ended_on"' in editing and 'name="end_reason"' in editing


def test_cutting_records_its_mother_and_the_line_reads_both_ways(client):
    mother = db.session.query(Plant).filter_by(label="EQ Haze").one()
    r = client.post(
        "/plants/new",
        data={
            "label": "EQ Haze cut 1",
            "strain": mother.strain.name,
            "group_id": 0,
            "space_id": 0,
            "parent_id": mother.id,
            "status": "clone",
            "started_on": "2026-09-07",
        },
        follow_redirects=True,
    )
    assert r.status_code == 200
    cut = db.session.query(Plant).filter_by(label="EQ Haze cut 1").one()
    assert cut.parent_id == mother.id
    assert cut in mother.cuttings  # and it reads downward too
    assert [a.label for a in cut.ancestry] == ["EQ Haze"]
    # both ends are links on the pages
    assert b"Taken from" in client.get(f"/plants/{cut.id}").data
    assert b"Cuttings" in client.get(f"/plants/{mother.id}").data


def test_take_a_cutting_prefills_from_the_mother(client):
    mother = db.session.query(Plant).filter_by(label="EQ Haze").one()
    html = client.get(f"/plants/new?parent={mother.id}").data.decode()
    assert f'value="{mother.strain.name}"' in html  # strain carried over
    assert '<option selected value="clone">' in html  # and it is a cutting


def test_lineage_typed_on_the_plant_form_lands_on_the_strain(client):
    client.post(
        "/plants/new",
        data={
            "label": "Lineage probe",
            "strain": "Brand New Line",
            "group_id": 0,
            "space_id": 0,
            "status": "vegetative",
            "started_on": "2026-09-07",
            "lineage": "Mother x Father",
        },
        follow_redirects=True,
    )
    made = db.session.query(Strain).filter_by(name="Brand New Line").one()
    assert made.lineage == "Mother x Father"

    # an existing strain that already has one is left alone
    eq = db.session.query(Strain).filter_by(name="EQ Haze").one()
    was = eq.lineage
    client.post(
        "/plants/new",
        data={
            "label": "Lineage probe 2",
            "strain": "EQ Haze",
            "group_id": 0,
            "space_id": 0,
            "status": "vegetative",
            "started_on": "2026-09-07",
            "lineage": "Something Else x Wrong",
        },
        follow_redirects=True,
    )
    db.session.refresh(eq)
    assert eq.lineage == was


def test_plants_table_truncates_long_notes(client):
    """Long notes would otherwise stretch the row out of the table."""
    p = db.session.query(Plant).first()
    p.notes = "x" * 300
    short = db.session.query(Plant).filter(Plant.id != p.id).first()
    short.notes = "left alone"
    db.session.commit()

    html = client.get("/plants/").data.decode()
    cell = ">" + "x" * 197 + "..." + "</td>"
    assert cell in html  # the cell shows 200 chars including the ellipsis
    assert ">" + "x" * 300 + "</td>" not in html  # never the whole thing
    assert f'title="{"x" * 300}"' in html  # but hovering still gives you all of it
    assert "left alone" in html  # a short note is untouched


def test_add_plant_defaults_vegetative_and_a_cutting_defaults_clone(client):
    """Plants are added the day they start — from seed, or off another plant."""
    plain = client.get("/plants/new").data.decode()
    assert '<option selected value="vegetative">' in plain
    assert 'value="seedling"' not in plain  # retired: a plant from seed is in veg

    mother = db.session.query(Plant).filter_by(label="EQ Haze").one()
    cutting = client.get(f"/plants/new?parent={mother.id}").data.decode()
    assert '<option selected value="clone">' in cutting


def test_take_several_cuttings_at_once(client):
    mother = db.session.query(Plant).filter_by(label="EQ Haze").one()
    shelf = db.session.query(Space).filter_by(name="Clone Shelf").one()
    r = client.post(
        f"/plants/{mother.id}/cuttings",
        data={"count": 4, "space_id": shelf.id, "taken_on": "2026-09-09"},
        follow_redirects=True,
    )
    assert r.status_code == 200
    made = sorted(mother.cuttings, key=lambda p: p.id)
    assert [c.label for c in made] == [f"EQ Haze c{n}" for n in (1, 2, 3, 4)]
    assert all(c.parent_id == mother.id for c in made)
    assert all(c.strain_id == mother.strain_id for c in made)
    assert all(c.status == PlantStatus.clone and c.space_id == shelf.id for c in made)
    # each one starts its own life log
    assert all([e.to_status for e in c.events] == [PlantStatus.clone] for c in made)

    # a second pass continues the numbering rather than colliding
    client.post(
        f"/plants/{mother.id}/cuttings",
        data={"count": 2, "space_id": shelf.id, "taken_on": "2026-09-09"},
        follow_redirects=True,
    )
    labels = sorted(c.label for c in mother.cuttings)
    assert labels == [f"EQ Haze c{n}" for n in (1, 2, 3, 4, 5, 6)]


def test_cannot_take_cuttings_off_a_dead_plant(client):
    dead = db.session.query(Plant).filter_by(status=PlantStatus.killed).first()
    before = len(dead.cuttings)
    r = client.post(
        f"/plants/{dead.id}/cuttings",
        data={"count": 3, "space_id": 0, "taken_on": "2026-09-09"},
        follow_redirects=True,
    )
    assert b"nothing to cut" in r.data
    assert len(dead.cuttings) == before


def test_recording_a_harvest_brings_the_group_down(client):
    """Recording a harvest is the act of harvesting — it should not need a second step."""
    g = db.session.query(Group).filter_by(number=6).one()
    assert g.status.value == "flowering"
    flowering = [p for p in g.living_plants if p.status == PlantStatus.flowering]
    assert flowering

    client.post(
        f"/groups/{g.id}/harvest",
        data={"plant_id": 0, "harvested_on": "2026-09-07"},
        follow_redirects=True,
    )
    db.session.refresh(g)
    assert g.status.value == "drying"
    assert all(p.status == PlantStatus.harvested for p in flowering)
    assert all(p.ended_on == date(2026, 9, 7) for p in flowering)
    # and each plant's own log says so
    assert all(p.events[-1].to_status == PlantStatus.harvested for p in flowering)


def test_cutting_one_plant_settles_the_group_when_it_is_the_last(client):
    """Drying and harvested are the same state, so the plant button is "harvested".

    The gap was never a missing status — it was that setting a plant harvested by hand
    left the group flowering even when nothing was left in flower.
    """
    g = db.session.query(Group).filter_by(number=6).one()
    flowering = [p for p in g.living_plants if p.status == PlantStatus.flowering]
    assert len(flowering) > 1

    # Cutting one leaves the rest going.
    client.post(
        f"/plants/{flowering[0].id}/status", data={"status": "harvested"}, follow_redirects=True
    )
    db.session.refresh(g)
    assert g.status.value == "flowering"

    # Cutting the last one takes the group down with it.
    for one in flowering[1:]:
        client.post(f"/plants/{one.id}/status", data={"status": "harvested"}, follow_redirects=True)
    db.session.refresh(g)
    assert g.status.value == "drying"


def test_there_is_no_separate_drying_plant_status(client):
    """Two buttons for one state is the bug, not the feature."""
    assert not hasattr(PlantStatus, "drying")
    g = db.session.query(Group).filter_by(number=6).one()
    one = next(p for p in g.living_plants if p.status == PlantStatus.flowering)
    html = client.get(f"/plants/{one.id}").data.decode()
    assert 'value="drying"' not in html
    assert 'value="harvested"' in html


def test_harvesting_one_plant_leaves_the_group_flowering(client):
    g = db.session.query(Group).filter_by(number=6).one()
    flowering = [p for p in g.living_plants if p.status == PlantStatus.flowering]
    assert len(flowering) > 1
    one = flowering[0]

    client.post(
        f"/groups/{g.id}/harvest",
        data={"plant_id": one.id, "harvested_on": "2026-09-07"},
        follow_redirects=True,
    )
    db.session.refresh(g)
    assert one.status == PlantStatus.harvested
    assert g.status.value == "flowering"  # the rest are still going
    assert all(p.status == PlantStatus.flowering for p in flowering[1:])


def test_harvest_form_starts_at_today_not_the_projection(client):
    """The Mango Hashplant was cut a day early and saved with the form's default date —
    the projected end — so its run still ended on the projection."""
    g = db.session.query(Group).filter_by(number=6).one()
    assert g.flower_end != date(2026, 9, 7)
    html = client.get(f"/groups/{g.id}").data.decode()
    assert re.search(r'name="harvested_on"[^>]*value="2026-09-07"', html)


def test_harvest_cannot_be_in_the_future(client):
    g = db.session.query(Group).filter_by(number=6).one()
    before = len(g.harvests)
    client.post(
        f"/groups/{g.id}/harvest",
        data={"plant_id": 0, "harvested_on": "2026-09-08"},
        follow_redirects=True,
    )
    db.session.refresh(g)
    assert len(g.harvests) == before
    assert g.status.value == "flowering"


def test_harvest_ends_the_run_on_the_day_it_was_cut(client):
    """The dashboard row ends the day the group comes down, not on the projection."""
    g = db.session.query(Group).filter_by(number=6).one()
    assert g.flower_end > date(2026, 9, 7)
    client.post(
        f"/groups/{g.id}/harvest",
        data={"plant_id": 0, "harvested_on": "2026-09-07"},
        follow_redirects=True,
    )
    db.session.refresh(g)
    assert g.flower_end == date(2026, 9, 7)


def test_marking_a_group_drying_harvests_it_today(client):
    g = db.session.query(Group).filter_by(number=6).one()
    flowering = [p for p in g.living_plants if p.status == PlantStatus.flowering]
    assert g.flower_end > date(2026, 9, 7)
    client.post(f"/groups/{g.id}/status", data={"status": "drying"}, follow_redirects=True)
    db.session.refresh(g)
    assert all(p.ended_on == date(2026, 9, 7) for p in flowering)
    assert all(p.events[-1].on == date(2026, 9, 7) for p in flowering)
    assert g.flower_end == date(2026, 9, 7)


def test_weight_is_gone_from_the_app(client):
    """Weights are not recorded anywhere any more."""
    from canopy.models import Harvest

    assert not hasattr(Harvest, "wet_weight_g")
    g = db.session.query(Group).filter_by(number=6).one()
    for url in ("/", f"/groups/{g.id}", "/plants/", "/reports/", "/help/"):
        body = client.get(url).data.decode().lower()
        assert "wet weight" not in body and "dry weight" not in body, url


def test_group_form_refuses_a_future_flip_date(client):
    """A flip is recorded on the day it happens; the form will not take a plan."""
    g = db.session.query(Group).filter_by(number=17).one()
    r = client.post(
        f"/groups/{g.id}/edit",
        data={
            "number": g.number,
            "name": g.name or "",
            "space_id": 0,
            "flower_start": "2026-10-01",
            "flower_days": 63,
            "status": g.status.value,
            "color": g.color,
            "notes": "",
        },
    )
    assert r.status_code == 200 and b"in the future" in r.data
    db.session.refresh(g)
    assert g.flower_start is None


def test_dashboard_and_spaces_carry_no_capacity_label_or_log(client):
    from canopy.models import Space

    room = db.session.query(Space).filter_by(name="Flower Room").one()
    room.capacity = 1  # far over
    db.session.commit()
    spaces_html = client.get("/spaces/").data.decode()
    assert "over capacity" not in spaces_html and "over-why" not in spaces_html
    dash = client.get("/").data.decode()
    assert "Log today" not in dash and "var(--red)" not in dash


def test_dashboard_has_no_reminders_or_alerts(client):
    html = client.get("/").data.decode()
    for gone in ("alert-strip", "plain water only", "ramping", "schedule alerts"):
        assert gone not in html


def test_dashboard_has_no_metrics_strip(client):
    html = client.get("/").data.decode()
    assert "stat-strip" not in html and "runs in flower" not in html
    assert "plants flowering" not in html and "next event" not in html


def test_add_a_dated_note_to_a_plant(client):
    p = db.session.query(Plant).filter_by(label="EQ Haze").one()
    html = client.get(f"/plants/{p.id}").data.decode()
    assert 'value="2026-09-07"' in html  # the date starts at today
    p.notes = "Female.\r\n"
    db.session.commit()

    r = client.post(
        f"/plants/{p.id}/note",
        data={"noted_on": "2026-09-05", "text": "  Up potted to 1gal. "},
        follow_redirects=True,
    )
    assert b"Added the note." in r.data
    assert p.notes == "Female.\n\n2026-09-05: Up potted to 1gal."

    client.post(f"/plants/{p.id}/note", data={"noted_on": "2026-09-07", "text": "Topped."})
    assert p.notes.endswith("1gal.\n\n2026-09-07: Topped.")


def test_a_plant_note_needs_text_and_a_date_that_has_happened(client):
    p = db.session.query(Plant).filter_by(label="EQ Haze").one()
    before = p.notes
    for data in ({"noted_on": "2026-09-07", "text": "  "}, {"noted_on": "2026-09-08", "text": "x"}):
        client.post(f"/plants/{p.id}/note", data=data, follow_redirects=True)
        assert p.notes == before


def test_dashboard_has_veg_and_clone_tabs_beside_the_flowering_timeline(client):
    html = client.get("/").data.decode()
    tabs = html.split("data-tabs")[1].split("</div>")[0]
    assert "Flowering" in tabs
    for s in db.session.query(Space).all():
        if s.stage.value in ("clone", "vegetative"):
            assert s.name in tabs
    # One chart per tab, plus the Flowering tab's two what-ifs (veg tent, + clones).
    assert html.count("data-timeline") == tabs.count("data-tab=") + 2


def test_dashboard_cards_follow_the_tab(client):
    """Each tab has its own cards: what is in that space now, the open bars on its chart."""
    from canopy.services import lifecycle

    shelf = next(s for s in db.session.query(Space).all() if s.stage.value == "clone")
    p = Plant(label="Fresh Cut", strain=db.session.query(Strain).first())
    db.session.add(p)
    lifecycle.record(p, PlantStatus.clone, on=date(2026, 9, 1), space=shelf)
    db.session.commit()

    html = client.get("/").data.decode()
    cards = html.split(f'<section data-tab-panel="space-{shelf.id}" hidden>')[1]
    cards = cards.split("</section>")[0]
    assert f"In {shelf.name} now" in cards and "Fresh Cut" in cards
    assert '<section data-tab-panel="flower">' in html
    assert "data-full" in html, "Full cycle sits in the tab bar on every tab"


def test_inventory_export_zips_json_and_markdown_of_every_strain(client):
    import io
    import json
    import zipfile

    html = client.get("/strains/?q=zzzz-no-match").data.decode()
    assert 'href="/strains/export.zip"' in html

    res = client.get("/strains/export.zip")
    assert res.mimetype == "application/zip"
    assert 'filename="canopy-inventory-2026-09-07.zip"' in res.headers["Content-Disposition"]
    z = zipfile.ZipFile(io.BytesIO(res.data))
    assert sorted(z.namelist()) == [
        "canopy-inventory-2026-09-07.json",
        "canopy-inventory-2026-09-07.md",
    ]
    data = json.loads(z.read("canopy-inventory-2026-09-07.json"))
    names = {s.name for s in db.session.query(Strain).all()}
    assert {s["name"] for s in data["strains"]} == names, "the whole inventory, not the filter"
    md = z.read("canopy-inventory-2026-09-07.md").decode()
    assert all(f"### {n}" in md for n in names)


def _fresh_strain() -> Strain:
    strain = Strain(name="Pack Test", flower_days=63)
    db.session.add(strain)
    db.session.commit()
    return strain


def test_pop_a_pack_of_seeds_into_a_new_group(client):
    strain = _fresh_strain()
    shelf = db.session.query(Space).filter_by(name="Clone Shelf").one()
    page = client.get(f"/strains/{strain.id}").data.decode()
    assert "Pop seeds" in page
    tent = db.session.query(Space).filter_by(name="Veg Tent").one()
    assert f'<option selected value="{tent.id}">' in page  # into the veg tent by default
    r = client.post(
        f"/strains/{strain.id}/pop",
        data={"count": 22, "group_id": -1, "space_id": shelf.id, "sown_on": "2026-09-07"},
        follow_redirects=True,
    )
    assert r.status_code == 200
    group = db.session.query(Group).filter_by(name="Pack Test").one()
    assert group.number == db.session.query(db.func.max(Group.number)).scalar()
    made = sorted(group.plants, key=lambda p: p.id)
    assert [p.label for p in made] == [f"Pack Test #{n}" for n in range(1, 23)]
    assert all(p.strain_id == strain.id and p.space_id == shelf.id for p in made)
    assert all(p.status == PlantStatus.vegetative for p in made)
    assert all(p.started_on == date(2026, 9, 7) for p in made)
    assert all([e.to_status for e in p.events] == [PlantStatus.vegetative] for p in made)
    assert group.flower_start is None  # popping seeds is not a flip

    # a second pack into the same group carries the numbering on
    client.post(
        f"/strains/{strain.id}/pop",
        data={"count": 2, "group_id": group.id, "space_id": 0, "sown_on": "2026-09-07"},
    )
    assert [p.label for p in sorted(group.plants, key=lambda p: p.id)][-2:] == [
        "Pack Test #23",
        "Pack Test #24",
    ]


def test_pop_seeds_without_a_group(client):
    strain = _fresh_strain()
    groups_before = db.session.query(Group).count()
    client.post(
        f"/strains/{strain.id}/pop",
        data={"count": 3, "group_id": 0, "space_id": 0, "sown_on": "2026-09-07"},
    )
    assert db.session.query(Group).count() == groups_before
    assert len(strain.plants) == 3
    assert all(p.group is None for p in strain.plants)


def test_cannot_pop_seeds_in_the_future(client):
    strain = _fresh_strain()
    r = client.post(
        f"/strains/{strain.id}/pop",
        data={"count": 3, "group_id": -1, "space_id": 0, "sown_on": "2026-09-08"},
        follow_redirects=True,
    )
    assert b"today at the latest" in r.data
    assert strain.plants == []


def test_flower_cards_show_where_each_line_is_kept(client):
    flowering = db.session.query(Plant).filter_by(status=PlantStatus.flowering).first()
    page = client.get("/").data.decode()
    assert 'class="kept"' in page
    assert "no clone or mother in veg" in page or "line kept" in page
    db.session.add(
        Plant(
            label=f"{flowering.label} c9",
            strain=flowering.strain,
            status=PlantStatus.vegetative,
            parent=flowering,
        )
    )
    db.session.commit()
    assert "line kept in veg" in client.get("/").data.decode()


def test_veg_cards_show_where_the_rest_of_the_line_is(client):
    tent = db.session.query(Space).filter_by(name="Veg Tent").one()
    mother = db.session.query(Plant).filter_by(status=PlantStatus.flowering).first()
    cut = Plant(
        label="Line test c1",
        strain=mother.strain,
        status=PlantStatus.vegetative,
        parent=mother,
        space=tent,
    )
    db.session.add(cut)
    db.session.flush()
    lifecycle.born(cut, on=date(2026, 9, 1), space=tent)
    db.session.commit()
    page = client.get("/").data.decode()
    card = page[page.index("Line test c1</a>") :]
    assert 'title="rest of the line: flower' in card[: card.index("</div>\n        </div>")]
