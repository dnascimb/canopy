"""Grow profiles: how each strain is grown on the easy-soil recipe, loaded from a sheet."""

import csv

from canopy.extensions import db
from canopy.models import GrowProfile, Strain
from canopy.services import grow, transfer

COLUMNS = [
    "Strain",
    "Breeder",
    "Growing now",
    "Grow profile",
    "Flower days",
    "Flower days source",
    "Flower pot",
    "Multi-Cal at transplant",
    "Epsom (1/2 tsp/gal)",
    "Multi-Cal top-dress",
    "Why / notes",
]


def _row(strain: Strain, profile: str, days: int, source: str = "listed", **extra) -> dict:
    row = dict.fromkeys(COLUMNS, "")
    row.update(
        {
            "Strain": strain.name,
            "Breeder": strain.breeder or "",
            "Grow profile": profile,
            "Flower days": str(days),
            "Flower days source": source,
        }
    )
    row.update(extra)
    return row


def _eq_haze() -> Strain:
    return db.session.query(Strain).filter_by(name="EQ Haze").one()


def test_every_profile_has_steps_and_every_sheet_label_maps_to_one(app):
    assert set(grow.PROFILES) == set(GrowProfile)
    assert set(grow.SHEET_LABELS.values()) == set(GrowProfile)
    # Pacing is all steps; the strain's own lines can't carry it.
    assert grow.PROFILES[GrowProfile.long].steps and grow.PROFILES[GrowProfile.very_long].steps


def test_import_writes_the_strains_own_lines_and_leaves_flower_days(app):
    s = _eq_haze()
    days = s.flower_days
    result = grow.import_profiles(
        [
            _row(
                s,
                "Very long flower (13+ wk)",
                days + 7,
                "estimated (file had the 70d placeholder)",
                **{
                    "Flower pot": "Flower in 1 gal → up-pot to 3 gal at day 28",
                    "Multi-Cal at transplant": "2 tbsp in the 3 gal mix only",
                    "Epsom (1/2 tsp/gal)": "No",
                    "Why / notes": "Long haze.",
                },
            ),
            {**_row(s, "Baseline", 60), "Strain": "Not In Inventory"},
        ]
    )
    db.session.commit()
    assert result.updated == 1 and result.unmatched == ["Not In Inventory"]
    assert s.grow_profile == GrowProfile.very_long
    assert s.flower_pot.startswith("Flower in 1 gal")
    assert s.multical == "2 tbsp in the 3 gal mix only"
    assert s.grow_notes == "Long haze."
    # The plan is Dan's: an estimate only lands when asked for.
    assert s.flower_days == days


def test_estimated_days_change_only_estimated_rows(app):
    eq = _eq_haze()
    other = db.session.query(Strain).filter(Strain.id != eq.id).first()
    eq_days, other_days = eq.flower_days, other.flower_days
    result = grow.import_profiles(
        [
            _row(eq, "Baseline", eq_days + 7, "estimated (file had the 70d placeholder)"),
            _row(other, "Baseline", other_days + 7, "listed"),
        ],
        estimated_days=True,
    )
    assert eq.flower_days == eq_days + 7
    assert other.flower_days == other_days
    assert result.flower_days_changed == [(eq, eq_days, eq_days + 7)]


def test_strain_page_shows_how_to_grow_it(client):
    s = _eq_haze()
    page = client.get(f"/strains/{s.id}").get_data(as_text=True)
    assert "How to grow it" in page and "No grow profile yet" in page

    s.grow_profile = GrowProfile.long
    s.flower_pot = "Flower in 1 gal → up-pot to 3 gal at day 21"
    s.epsom = "No"
    db.session.commit()
    page = client.get(f"/strains/{s.id}").get_data(as_text=True)
    assert "Long flower, 77–90 days" in page
    assert "Flower in 1 gal → up-pot to 3 gal at day 21" in page
    assert "Up-pot to 3 gal of Ocean Forest with 3 tbsp Multi-Cal" in page
    assert "Gnatrol WDG" in page  # the lines every plant gets
    assert "No grow profile yet" not in page


def test_edit_form_sets_and_clears_the_profile(client):
    s = _eq_haze()
    assert client.get(f"/strains/{s.id}/edit").status_code == 200
    payload = {
        "name": s.name,
        "breeder": s.breeder or "",
        "seed_type": s.seed_type.value,
        "flower_days": s.flower_days,
        "seeds_on_hand": s.seeds_on_hand,
        "size": s.size.value,
        "grow_profile": "picky",
        "epsom": "Yes — flower wk 2 & 4",
    }
    client.post(f"/strains/{s.id}/edit", data=payload, follow_redirects=True)
    db.session.refresh(s)
    assert s.grow_profile == GrowProfile.picky and s.epsom == "Yes — flower wk 2 & 4"
    page = client.get(f"/strains/{s.id}/edit").get_data(as_text=True)
    assert '<option selected value="picky">' in page or 'value="picky" selected' in page

    client.post(f"/strains/{s.id}/edit", data={**payload, "grow_profile": ""})
    db.session.refresh(s)
    assert s.grow_profile is None


def test_backups_keep_the_profile(app):
    s = _eq_haze()
    s.grow_profile, s.multical = GrowProfile.heavy, "1/2 cup (7 gal)"
    db.session.commit()
    payload = transfer.dump()
    transfer.load(payload)
    s = _eq_haze()
    assert s.grow_profile == GrowProfile.heavy and s.multical == "1/2 cup (7 gal)"


def test_cli_imports_the_sheet(runner, tmp_path):
    s = _eq_haze()
    path = tmp_path / "sheet.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerow(_row(s, "Heavy feeder", s.flower_days))
    out = runner.invoke(args=["import-grow-profiles", str(path)]).output
    assert "Updated 1 strains." in out
    assert _eq_haze().grow_profile == GrowProfile.heavy
