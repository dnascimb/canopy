from canopy.extensions import db
from canopy.models import Group


def test_health(client):
    assert client.get("/api/v1/health").get_json() == {"status": "ok", "today": "2026-09-07"}


def test_timeline(client):
    d = client.get("/api/v1/timeline").get_json()
    assert d["today"] == "2026-09-07"
    assert d["start"] == "2026-05-05" and d["end"] == "2026-12-27"
    assert len(d["rows"]) == 16


def test_events_and_no_recommendations(client):
    ev = client.get("/api/v1/events").get_json()
    assert ev[0] == {
        "date": "2026-05-12",
        "kind": "start",
        "group_id": ev[0]["group_id"],
        "label": "Goji 3x start flower",
    }
    # The app records what was done; it does not propose slots or raise alerts.
    assert client.get("/api/v1/openings").status_code == 404
    assert client.get("/api/v1/conflicts").status_code == 404


def test_groups_and_patch(client):
    gs = client.get("/api/v1/groups").get_json()
    g7 = next(g for g in gs if g["number"] == 7)
    assert g7["flower_end"] == "2026-11-17" and g7["day_of_flower"] == 42
    r = client.patch(f"/api/v1/groups/{g7['id']}", json={"flower_days": 105, "notes": "via api"})
    assert r.status_code == 200
    assert r.get_json()["flower_end"] == "2026-11-10"
    assert db.session.get(Group, g7["id"]).notes == "via api"
    assert client.get("/api/v1/groups/999999").status_code == 404


def test_strains_plants_export(client):
    assert any(
        s["name"] == "Lebanese Honey" and s["flower_days"] == 56
        for s in client.get("/api/v1/strains").get_json()
    )
    plants = client.get("/api/v1/plants").get_json()
    assert any(p["label"] == "Zap 3" and p["status"] == "killed" for p in plants)
    dump = client.get("/api/v1/export").get_json()
    assert set(dump) >= {
        "schema",
        "spaces",
        "strains",
        "groups",
        "plants",
        "harvests",
        "journal_entries",
    }
    assert client.get("/api/v1/export.md").data.startswith(b"# Cultivation schedule")


def test_patch_rejects_a_future_flip(client):
    from canopy.models import Group

    g = db.session.query(Group).filter_by(number=17).one()
    r = client.patch(f"/api/v1/groups/{g.id}", json={"flower_start": "2026-12-01"})
    assert r.status_code == 400 and "future" in r.get_json()["error"]
    assert g.flower_start is None


def test_restoring_an_old_backup_maps_planned_to_vegetative(client):
    from canopy.services import transfer

    payload = transfer.dump()
    for g in payload["groups"]:
        g["status"] = "planned"
    transfer.load(payload, replace=True)
    assert {g.status.value for g in db.session.query(Group)} == {"vegetative"}


def test_restoring_an_old_backup_maps_seedling_to_vegetative(client):
    from canopy.models import Plant, PlantStatus
    from canopy.services import transfer

    payload = transfer.dump()
    p = payload["plants"][0]
    p["status"] = "seedling"
    p["label"] = "Old seedling"  # labels repeat; this one must not
    space = next(sp["id"] for sp in payload["spaces"] if sp["name"] == "Veg Tent")
    pid = p["id"]
    payload["plant_events"] = [e for e in payload["plant_events"] if e["plant_id"] != pid] + [
        # started as a seedling, then "grew into veg" without moving: one stretch of veg
        {
            "plant_id": pid,
            "on": "2026-08-01",
            "from_status": None,
            "to_status": "seedling",
            "space_id": space,
            "note": None,
        },
        {
            "plant_id": pid,
            "on": "2026-08-10",
            "from_status": "seedling",
            "to_status": "vegetative",
            "space_id": space,
            "note": None,
        },
    ]
    transfer.load(payload, replace=True)
    db.session.expire_all()  # the restored plant reuses an id the session already knows
    plant = db.session.query(Plant).filter_by(label="Old seedling").one()
    assert plant.status == PlantStatus.vegetative
    assert [(e.from_status, e.to_status) for e in plant.events] == [(None, PlantStatus.vegetative)]
