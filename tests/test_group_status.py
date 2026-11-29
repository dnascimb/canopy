"""A group's status follows its plants, whatever route changed them.

Group 29 (Nepali WHP x Dragon) read "drying" from the day its seedlings were set to veg
on 2026-10-13: settling a group looked only for plants still in flower, so a group that
had never flowered counted as finished. It then stayed drying through its plants'
flips, because a plant moving into flower never told its group.
"""

from datetime import date

from canopy.extensions import db
from canopy.models import Group, GroupStatus, Plant, PlantStatus, Space
from canopy.services import lifecycle


def _veg_group(n: int = 3) -> Group:
    strain = db.session.get(Plant, 1).strain
    tent = db.session.query(Space).filter_by(name="Veg Tent").one()
    g = Group(number=950, name="Status probe", color="#123456", space=tent)
    db.session.add(g)
    for i in range(n):
        p = Plant(
            label=f"Probe {i + 1}",
            strain=strain,
            group=g,
            space=tent,
            status=PlantStatus.vegetative,
            started_on=date(2026, 8, 1),
        )
        db.session.add(p)
        db.session.flush()
        lifecycle.born(p, on=date(2026, 8, 1), space=tent)
    db.session.commit()
    return g


def test_every_demo_group_matches_its_plants(app):
    for g in db.session.query(Group):
        assert g.status == lifecycle.group_status(g), g.label


def test_changing_a_plant_in_a_group_that_never_flowered_does_not_dry_it(client):
    g = _veg_group()
    a, b, c = g.plants
    client.post(f"/plants/{a.id}/status", data={"status": "clone"})
    client.post(f"/plants/{a.id}/status", data={"status": "vegetative"})
    client.post(f"/plants/{b.id}/status", data={"status": "killed"})
    assert g.status == GroupStatus.vegetative


def test_one_plant_moved_into_flower_makes_its_group_flowering(client):
    g = _veg_group()
    room = db.session.query(Space).filter_by(name="Flower Room").one()
    client.post(f"/plants/{g.plants[0].id}/move", data={"space_id": room.id})
    assert g.status == GroupStatus.flowering
    assert g.space == room, "its space is the room its plants flowered in, not the tent"


def test_a_group_marked_drying_while_a_plant_flowers_is_put_right(app):
    """The state group 29 was found in: any change that touches it corrects it."""
    g = _veg_group()
    room = db.session.query(Space).filter_by(name="Flower Room").one()
    lifecycle.set_flip([g.plants[0]], date(2026, 9, 1), space=room)
    db.session.commit()
    g.status = GroupStatus.drying
    db.session.commit()
    assert g.status == GroupStatus.flowering


def test_culling_the_only_plant_in_flower_returns_the_group_to_veg(client):
    """A male flowered alone and was culled; his siblings never left veg."""
    g = _veg_group()
    room = db.session.query(Space).filter_by(name="Flower Room").one()
    male = g.plants[0]
    client.post(f"/plants/{male.id}/move", data={"space_id": room.id})
    client.post(f"/plants/{male.id}/status", data={"status": "killed"})
    assert g.status == GroupStatus.vegetative


def test_harvest_dries_a_group_and_done_stays_done(client):
    g = _veg_group(2)
    room = db.session.query(Space).filter_by(name="Flower Room").one()
    client.post(f"/groups/{g.id}/move", data={"space_id": room.id})
    assert g.status == GroupStatus.flowering
    client.post(f"/groups/{g.id}/harvest", data={"plant_id": 0, "harvested_on": "2026-09-07"})
    assert g.status == GroupStatus.drying
    client.post(f"/groups/{g.id}/status", data={"status": "done"})
    db.session.commit()
    assert g.status == GroupStatus.done


def test_the_group_form_offers_only_rooms_that_can_flower(client):
    html = client.get("/groups/new").data.decode()
    tent = db.session.query(Space).filter_by(name="Veg Tent").one()
    room = db.session.query(Space).filter_by(name="Flower Room").one()
    assert f'value="{room.id}"' in html
    assert f'<option value="{tent.id}">' not in html
