"""How to grow each strain on Dan's easy-soil recipe.

The recipe: FoxFarm Ocean Forest, BuildASoil Multi-Cal at about half the fresh-soil rate,
Real Growers Recharge, Gnatrol WDG every watering, and Epsom salt for magnesium. Each
strain gets one profile, which says how the recipe changes for it. The profile's steps
live here; the strain carries its own pot, Multi-Cal, Epsom and top-dress lines, loaded
from the grow-profile sheet (`flask import-grow-profiles`) and edited on the strain form.

Canopy records; it does not schedule. These are reference notes shown on the strain page,
never reminders.
"""

from __future__ import annotations

import csv
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from ..extensions import db
from ..models import GrowProfile, Strain


@dataclass(frozen=True)
class Profile:
    label: str
    summary: str
    # (when, what): only what the strain's own pot, Multi-Cal and Epsom lines don't say.
    steps: tuple[tuple[str, str], ...]


EVERY_PLANT: tuple[str, ...] = (
    "Water plain, with Gnatrol WDG at 1/2 tsp/gal every watering. Let the saucers reabsorb.",
    "Recharge at 1/2 tsp/gal every 7–10 days. Stop it two weeks before harvest.",
    "Keep the room between 60 and 85°F.",
)

_LONG_STEPS = (
    (
        "Rooted clone",
        "1 gal Ocean Forest, no Multi-Cal. Flip once roots reach the pot wall, "
        "about 7–10 days, at 6–8 inches.",
    ),
    (
        "Stretch, days 1–21",
        "Stays in the 1 gal. Bend a runaway top sideways rather than "
        "topping it. The 1 gal dries out every 1–2 days, so check it daily.",
    ),
    (
        "Day 21",
        "Up-pot to 3 gal of Ocean Forest with 3 tbsp Multi-Cal mixed in. Water in "
        "with Recharge. This is the last fresh soil.",
    ),
    (
        "After the up-pot",
        "No more Multi-Cal, no top-dress, no fresh soil. Nitrogen running "
        "low late in flower is the point: the plant fades instead of foxtailing.",
    ),
    (
        "Late flower",
        "Keep the canopy under about 80°F. If tops throw fresh white pistils on "
        "finished buds, lower the light's power or raise it.",
    ),
)

PROFILES: dict[GrowProfile, Profile] = {
    GrowProfile.baseline: Profile(
        "Baseline",
        "The easy-soil recipe as it is.",
        (),
    ),
    GrowProfile.baseline_mg: Profile(
        "Baseline, watch magnesium",
        "The easy-soil recipe as it is. Chem, OG or Glue in the family tree, so keep Epsom "
        "on hand.",
        (
            (
                "Flower weeks 3–5",
                "If leaves yellow between the veins, give that watering "
                "Epsom at 1/2 tsp/gal. Next run, grow it as a picky Chem/OG cut.",
            ),
        ),
    ),
    GrowProfile.picky: Profile(
        "Picky Chem/OG cut",
        "Straight Chem, OG or Sour Diesel: sensitive roots in hot soil and hungry for "
        "magnesium mid-flower. Start lean, add Epsom.",
        (
            ("Flower weeks 2 and 4", "Epsom at 1/2 tsp/gal in that watering."),
            ("Room", "OG cuts prefer 65–80°F, and low humidity late: dense buds can rot."),
        ),
    ),
    GrowProfile.heavy: Profile(
        "Heavy feeder",
        "Fast and hungry. Give it more soil, not more Multi-Cal: the extra Ocean Forest is "
        "the extra food.",
        (
            (
                "Flower week 2",
                "Top-dress 2 tbsp Multi-Cal for calcium and silica during the stretch.",
            ),
            (
                "Flower weeks 4–5",
                "If the lower fan leaves go pale yellow all over, the soil's "
                "nitrogen is spent: top-dress about 1 inch of fresh Ocean Forest, scratched "
                "in, no later than week 5.",
            ),
            ("Height", "Stretches like a sativa. Flip clones at 6–8 inches."),
        ),
    ),
    GrowProfile.long: Profile(
        "Long flower, 77–90 days",
        "Small-pot pacing: flip in a 1 gal and up-pot once, after the stretch. The small "
        "pot slows the stretch to fit the 36-inch height.",
        _LONG_STEPS,
    ),
    GrowProfile.very_long: Profile(
        "Very long flower, 91+ days",
        "Small-pot pacing, slower and leaner: flip shorter, up-pot later, into a soil cut "
        "with perlite.",
        (
            (
                "Rooted clone",
                "1 gal Ocean Forest, no Multi-Cal. Flip once roots reach the "
                "pot wall, at 5–7 inches.",
            ),
            (
                "Stretch, days 1–28",
                "Stays in the 1 gal. Bend a runaway top sideways. Check "
                "it daily; it dries out fast.",
            ),
            (
                "Day 28",
                "Up-pot to 3 gal of two-thirds Ocean Forest, one-third perlite, with "
                "2 tbsp Multi-Cal mixed in. Water in with Recharge. This is the last fresh "
                "soil.",
            ),
            (
                "After the up-pot",
                "No more Multi-Cal, no top-dress, no fresh soil. A pale, "
                "yellowing plant from week 9 on is the intended fade, not a deficiency.",
            ),
            (
                "Late flower",
                "Keep the canopy under about 80°F. Some foxtailing in pure Hazes "
                "and Thai/Lao lines is genetic, not feeding.",
            ),
            (
                "Tallest lines",
                "For 120–140-day Lao, Mekong and Burmese lines, a 2 gal final "
                "pot curbs height further, at the cost of an earlier fade.",
            ),
        ),
    ),
    GrowProfile.auto: Profile(
        "Autoflower",
        "Straight into its final pot; never transplanted.",
        (),
    ),
}

# The sheet's "Grow profile" column, as the other model wrote it.
SHEET_LABELS: dict[str, GrowProfile] = {
    "Baseline": GrowProfile.baseline,
    "Baseline (Chem/OG or Glue in the family tree)": GrowProfile.baseline_mg,
    "Picky Chem/OG cut": GrowProfile.picky,
    "Heavy feeder": GrowProfile.heavy,
    "Long flower (11–12.5 wk)": GrowProfile.long,
    "Very long flower (13+ wk)": GrowProfile.very_long,
    "Autoflower": GrowProfile.auto,
}


@dataclass
class ImportResult:
    updated: int = 0
    flower_days_changed: list[tuple[Strain, int, int]] | None = None  # (strain, old, new)
    unmatched: list[str] | None = None


def _key(name: str, breeder: str | None) -> tuple[str, str]:
    return name.strip(), (breeder or "").strip()


def import_profiles(rows: Iterable[dict], *, estimated_days: bool = False) -> ImportResult:
    """Write each sheet row's profile onto the strain with the same name and breeder.

    Flower days are left alone unless *estimated_days*: then a row whose days were
    estimated (the strain had only the 70-day placeholder) sets the strain's flower days.
    Nothing is committed; the caller does that.
    """
    strains = {_key(s.name, s.breeder): s for s in db.session.query(Strain)}
    result = ImportResult(flower_days_changed=[], unmatched=[])
    for r in rows:
        s = strains.get(_key(r["Strain"], r.get("Breeder")))
        if s is None:
            result.unmatched.append(r["Strain"])
            continue
        s.grow_profile = SHEET_LABELS[r["Grow profile"].strip()]
        s.flower_pot = r.get("Flower pot") or None
        s.multical = r.get("Multi-Cal at transplant") or None
        s.epsom = r.get("Epsom (1/2 tsp/gal)") or None
        s.top_dress = r.get("Multi-Cal top-dress") or None
        s.grow_notes = r.get("Why / notes") or None
        days = int(r["Flower days"])
        source = r.get("Flower days source", "")
        if estimated_days and source.startswith("estimated") and days != s.flower_days:
            result.flower_days_changed.append((s, s.flower_days, days))
            s.flower_days = days
        result.updated += 1
    return result


def read_sheet(path: str | Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))
