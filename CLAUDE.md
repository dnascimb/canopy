# CLAUDE.md — working on Canopy with Claude Code

Canopy is a Flask 3 / SQLAlchemy 2 web app for cultivation planning (inventory, groups,
flowering schedule, space planning, journal, reports). This file tells Claude Code how the project is laid out, how to run
it, and the conventions to keep.

## Commands

```bash
pip install -r requirements-dev.txt          # deps incl. pytest, ruff, playwright
flask --app wsgi init-db && flask --app wsgi seed-demo
CANOPY_TODAY=2026-09-07 flask --app wsgi run --debug   # pinned "today" matches the demo season
pytest -q                                    # full suite (in-memory SQLite, CSRF off, today=2026-09-07)
pytest -q tests/test_scheduling.py -k harvested
ruff check canopy tests && ruff format canopy tests
python scripts/screenshots.py && python scripts/annotate.py   # regenerate docs/screenshots
```

Always run `ruff` and `pytest` before finishing a change. Both must pass.

## Architecture in one paragraph

`canopy/__init__.py:create_app()` builds the app, registers blueprints and creates tables.
Models live in `canopy/models.py`. **All schedule maths lives in
`canopy/services/scheduling.py`** and is pure functions over model objects (events,
timeline rows, ASCII/Markdown export). Blueprints under
`canopy/blueprints/` are thin: query → call service → render template or JSON. Templates
extend `templates/base.html` and use macros from `templates/_macros.html`. The Gantt is
rendered client-side by `static/js/timeline.js` from JSON that the templates inline
(`{{ timeline(rows, ref) }}` macro) and that `/api/v1/timeline` also serves.

## Domain rules to preserve

* **What happens to a plant rules; everything else adjusts around it.** A recorded
  action — flip, harvest, cull, move — is the truth. Dates computed from flower days are
  a *projection* for runs still in progress, never a verdict: no screen, warning or rule
  may tell a plant what state it is in because the calendar says so. A run ends the day
  the plant is recorded leaving flower (`Plant.left_flower_on`); a plant still flowering
  past its projection is still flowering. When something disagrees with a plant's
  recorded state, the something is wrong.
* **The app does what the grower wants; it does not tell the grower what it wants.** No
  "the calendar says…" or "this should be…" nags asking the grower to correct a status.
  When a plant's action implies a change elsewhere, make the change (as
  `lifecycle.sync_group()` moves a group to drying when its last plant comes down).
* **Canopy records; it does not schedule.** It keeps track of what the grower did, when
  they did it. It never proposes flip dates, finds openings or slots, or recommends a
  schedule — that engine (`openings()`, `suggest_start()`, "Waiting for a slot", the
  Spaces "Coming up" planner) was removed on 2026-09-28 at the grower's request, along
  with the conflict alerts (`conflicts()`, `/api/v1/conflicts`, the Alerts panels),
  future-dated flips, the capacity red label, the `planned` status and the ramp-down
  watering reminders. The dashboard has no alerts or reminders. Do not add any of it back
  in any form. One exception, asked for on 2026-12-15: the dashboard's **Project veg tent**
  view (`scheduling.veg_projection`), a what-if of everything in veg flipping after 5
  weeks, and its **+ clones** variant (shelf plants to veg 3 weeks after the cut). It is drawn on request, dashed, ignores room space and is never stored. Don't
  grow it into slots, suggested dates or capacity checks.
* **The plant owns the schedule; a group is a container.** `Plant.flower_start` is read
  off `plant_events` — the last time it entered `flowering` — and `flower_end` is that
  plus `flower_days` (`flower_days_override`, else the strain's) — unless the plant has
  already left flower, in which case it is that day. A flowering -> flowering event is a
  relocation, not a flip, and never restarts the run. A group has no date
  columns at all: `Group.flower_start` is the earliest of its plants, `flower_end` the
  latest. The end date is exclusive: flowering on `start <= day < end`.
* **Everything that changes a plant's status goes through `services/lifecycle.py`** —
  `record()`, `set_flip()`, `clear_flip()` — so nothing enters a new state without
  leaving an event. `spacing.move_plants()` is the single move path, which is what makes
  moving one plant and moving a whole group identical operations.
* **Groups exist to display plants, so they must display them correctly.** A group is a
  container for the dashboard and timeline, and its plants do not all flip together. A
  flower card or timeline bar describes the *run*: `Group.run_plants` (the plants that
  flipped), named by `run_labels()` — the plants' own labels when only some of the group
  is in flower, with `run_note` ("3 not in flower") for the rest. Never count or name the
  whole group on a view of its run.
* A scheduled plant with no group is a `scheduling.LonePlant`, shown on the timeline and
  in events like a group of one. Build the list with `scheduling.scheduled_units()`.
* `day_of_flower` is 1-based (flip day is day 1).
* **A flip is recorded on the day it happens — never ahead of time.** `lifecycle.set_flip()`
  raises `ValueError` for a date after today, the group form's `not_in_future` validator
  refuses one, and the API answers 400. There are no planned flips.
* A group or plant with `flower_start is None` has not flipped; it never appears on the
  timeline or in events.
* **Drying and harvested are the same state.** `drying` is the *group's* word for it and
  `harvested` is the *plant's*; there is deliberately no `PlantStatus.drying`, because two
  buttons for one state is a bug.
* **A group's status is read off its plants.** `lifecycle.group_status()` is the single
  rule: flowering while any living plant flowers; drying once one is harvested and nothing
  flowers (done if the grower said so); vegetative while anything is alive; otherwise left
  as set. `lifecycle.watch()` runs `sync_group()` on every flush that touches a plant,
  event or group — registered before the change log, so it is logged — and also points a
  flowering group's space at the room its plants flower in. Never set `Group.status` and
  expect it to stick against the plants. (Group 29 sat at "drying" with a plant in flower
  for six weeks because the old rule only asked "is anything still flowering?".)
* **A group's space is a flowering room.** The group form offers only spaces that can host
  flowering; the plants carry their own veg and clone locations.
* **There is no seedling status.** A plant up from seed is `vegetative` from the day it is
  popped (retired 2026-11-29 at the grower's request); a backup carrying "seedling"
  restores as vegetative. Do not add it back.
* Killed plants stay in the database with `status=killed`, `ended_on`, `end_reason`; they
  are excluded from `living_plants`, capacity counts and strain summaries, and shown
  struck-through in the Markdown export.
* "Today" comes from `scheduling.today()`, which honours `CANOPY_TODAY`. Never call
  `date.today()` directly in app code.
* Events on the same day sort **end before start**, then by group number.
* **Dashboard timeline tabs.** Flowering, plus one tab per clone and veg space built by
  `scheduling.space_rows()` from each plant's events (no stage is inferred from dates).
  Every tab goes through `recent_rows()`: last 365 days, latest 33. The cards under the
  chart follow the tab. Full cycle is one setting for every chart on the page
  (`Timeline.setFull`); the dashboard draws the button in its tab bar (`toggle: false`).
* **History draws every plant, uncapped**, from `scheduling.history_rows()` — the plant
  page's `stage_spans` on a calendar. Harvested/killed are row ends, not sections.
* **`timeline_bounds()` reads flower spans only.** Pre-flower spans reach months further
  back; folding them in would shrink every flower bar with the Full cycle toggle off. The
  renderer widens the axis itself when the toggle is on.
* **The space check never mutates.** `spaces.check()` flags unticked plants with a note and
  writes a journal entry. It must not set status, `ended_on` or `space_id` — "I did not see
  it" is not "it is gone".
* **Group colours must be unique.** The timeline tells bars apart by colour, so
  `next_group_color(used)` takes the colours already in use and returns one nobody has —
  palette first, then the hue circle at golden-angle steps. Never index `GROUP_PALETTE`
  by a group count: that repeats on group 17 and breaks again after any deletion.
* **Spaces have a stage** (clone / vegetative / flowering). A plant's *location* is
  `spacing.plant_location()`: explicit `plant.space`, else its group's space when
  flowering, else the first space of its stage. Harvested/killed plants are nowhere.
* **No floor area.** A space is a loose location, not a modelled floor plan: a name, a
  stage, what else it doubles up for, and a plant cap. There are no dimensions and no
  per-plant square footage — that was a guess from the strain's size class and the room's
  stage, wrong by 17x for a tray of clones in 16oz cups, and unfixable because a plant
  graduates between pot sizes at any stage. Track counts, states and locations.
* **A space can host several stages.** `Space.stage` is what it is mainly for,
  `Space.also_hosts` lists the rest, and `Space.hosts` / `can_host()` read both.
* `Plant.container` (16oz / 32oz / 1gal / 2gal / 3gal) records what a plant is potted in.
  It is a fact about the plant, never an input to a calculation.
* A space's capacity is a number shown next to its count ("12 of 36 plants"), nothing more:
  no over-capacity label, colour or warning (removed 2026-09-28).
* Group statuses are vegetative / flowering / drying / done. There is no `planned`: a group
  that has not flowered yet is vegetative, and a backup carrying "planned" restores as that.
* `spacing.move_plants()` sets `plant.space` and aligns `plant.status` with the destination
  stage **unless the space can already host that stage**, in which case the move is a
  relocation and the status is left alone — a flowering male parked on the clone shelf for
  pollen stays flowering. Never move plants by setting `space_id` alone.
* **Lineage is two things.** `Strain.lineage` is genetics as text. `Plant.parent_id`
  is the actual plant a cutting came off — `parent` / `cuttings` read both ways and
  `ancestry` climbs the line loop-safely. Deleting a mother nulls the link (SET NULL),
  never the cutting.
* **Duplicate plant labels are intentional.** A cutting is labelled after its mother, so
  two living plants sharing a label is the truth of the tent, not a bug — it shows the line
  carrying on. Identify plants by `id`; never look one up by label, and never "fix" this by
  forcing labels unique.
* **The change log writes itself.** `services/activity.py` hooks `before_flush` and turns
  every new, changed or deleted Plant, Group, Harvest and PlantEvent into `Change` rows, so
  no route has to remember to log. Wrap bulk loads that are not garden changes (restore,
  demo seed) in `activity.paused()` and call `activity.backfill()` after. Autowrite
  (`services/journal.py`) is the only thing that reads the log, and only to write
  journal entries; nothing else derives from it.
* Journal `tasks` is a comma-separated string of keys from `models.TASKS`; use
  `JournalForm.tasks_csv` / `derived_title` when saving.

## Conventions

* Python 3.11+, type hints everywhere, `from __future__ import annotations`.
* Ruff (line length 100, rules E/F/I/B/UP/N/W). Run `ruff format`.
* Enums are `enum.StrEnum`; store them with `db.Enum(..., native_enum=False)`.
* Forms: WTForms in `forms.py`; populate select choices in the blueprint, not the form.
* Mutations are POST with CSRF (`{{ csrf() }}` macro). JSON API under `/api/v1` is
  CSRF-exempt.
* Flash messages use the same verb as the button ("Saved changes.", "Deleted Grp 3.").
* Templates: sentence case, no ALL-CAPS labels, minimal formatting. Reuse `.panel`,
  `.badge`, `.btn`, `.kv`, `.events`, `.flower-card` from `app.css` before adding CSS.
* Dates render through the `|d` (`Sep 07`) and `|dlong` (`Mon Sep 07, 2026`) filters.
* Tests: fixtures in `tests/conftest.py` seed the demo season; assert against known demo
  facts (e.g. Grp 7 flips 2026-07-28 for 112 days → ends 2026-11-17).

## Adding things

* **New field on a model** → `models.py` → `forms.py` → blueprint `populate_obj`/choices →
  template → `services/transfer.py` (dump/load) → API serialiser → tests.
* **New schedule rule** → function in `services/scheduling.py` with a unit test in
  `tests/test_scheduling.py`, then surface it in a template/API.
* **New space/capacity rule** → `services/spacing.py` + `tests/test_spacing.py`.
* **New report** → aggregation in `services/reports.py`, chart via the `hbars`/`steps`
  macros in `templates/_charts.html` (server-rendered SVG; no JS charting library).
* **New quick-log task** → add a key/label to `models.TASKS`; nothing else changes.
* **New screen** → blueprint module in `blueprints/`, register in `create_app`, template
  folder, nav link in `base.html`, route test in `tests/test_routes.py`, screenshot entry
  in `scripts/screenshots.py`.
* **Grow profiles** → the steps per profile live in `services/grow.py` (`PROFILES`,
  `EVERY_PLANT`); the strain's own lines are columns on `Strain`. Steps hold only what the
  strain's lines don't say. Reference only: never a reminder or a due date.
* **Schema migration** → the app uses `db.create_all()`; for existing databases add an
  Alembic migration (Flask-Migrate is the intended path) or ship a one-off script.

## Things not to do

* Don't store computed dates (`flower_end`) or counts in the database.
* Don't add a CSS/JS framework; the design system is intentionally small.
* Don't put business logic in templates or blueprints — it belongs in `services/`.
* Don't change demo-season dates in `services/seed.py` without updating tests.

## Working with Dan

* **Replies: lead with the result, two or three sentences.** Say what changed and stop. No
  per-item tables of what was touched, no test counts, no recap of the diagnosis. Detail
  only when he asks, or when a decision needs his sign-off.
* **Write plainly.** Engineering prose: state the fact, then the reason. One idea per
  sentence; numbers and tables over adjectives. Ordinary American words — "two weeks", not
  "fortnight"; no whilst, amongst, hence, thus, moreover, albeit, myriad. Applies to docs,
  commit messages and replies.
* **He reads pictures, not captions.** Screenshots must carry the point on their own.
* **KISS is a design rule too.** One "Full cycle" button beat a three-way switch. Build the
  simplest control that does the job.
* **Feature docs** use two headings: "What we wanted" (one or two sentences, numbers if any)
  and "So we built this" (screenshots, one short caption each). No options tables, no
  numbered sections.
* **The dashboard is read down to "In flower now" and no further.**

## Working on the real garden data

`instance/canopy.db` (and `instance/uploads/`) is Dan's real garden, not demo data. It is
gitignored and lives only on his machine.

* **Back up before every edit:** `.venv/bin/flask --app wsgi export-json >
  ../canopy-backup-<date>.json` (backups sit beside the repo in `~/workspace/canopy_app/`).
* **A script that calls `create_app()` is on the real garden.** It takes a config *class*;
  a dict of overrides is silently ignored and the app opens `instance/canopy.db`. Try
  anything that writes (restore, seed, deletes) in pytest with the `tests/conftest.py`
  fixtures, never in a scratch script.
* **Edit through the ORM** in a throwaway script run with `PYTHONPATH=$PWD`, never raw SQL
  for anything with cascades. Status changes go through `services/lifecycle.py`.
* **Address plants by `id`, never by label** — labels repeat by design. Living means
  `status not in (killed, harvested)`; `!= killed` includes plants that are cut and drying.
  Before a bulk edit, print exactly which rows it will touch.
* **When he reports what is in a space, reconcile the whole space**, not just the lines he
  named. Never kill a plant for not being seen — ask. (Two living Mango Hashplants were once
  killed that way and came back twelve days later.)
* **Don't ask him to repeat a date.** Re-read his earlier notes: the session transcripts and
  `~/workspace/canopy_app/grow-journal/`.
* **Culled plants stay as rows:** `status=killed`, `ended_on`, `end_reason` (e.g. "Male —
  culled after pollinating"). The survival report reads them. Delete only when he says to.
* **Journal is per space and inert.** Tent moves and up pots get a dated entry
  (`tasks="transplanted"`); nothing in the journal feeds the schedule.
* **Pollination is recorded, not modelled.** Log the date, the male and the female. Never
  derive seed-maturity windows or move a harvest date from it; he pollinates well clear of
  harvest on purpose.
* **Groups are named after their strain** when a mixed group is split.
* **Space capacities** are on the Space rows: Flower Room 36, Clone Shelf 72, Veg Tent 32.

### Inventory

* `collection-index.md` (his collection list) and `Cannabis/` are **gitignored personal
  files** — imported into the database, never committed.
* Bulk-imported strains keep pack counts in `notes`. Don't backfill seed counts unless he
  asks. On 2026-12-17 he asked for Equilibrium: every regular pack is 20 seeds, so ungrown
  Equilibrium regular strains were set to 20 per pack. A Bodhi pack is 11 regular seeds; a
  Doc D pack is 11 regular seeds.
* `expression` is sativa / haze / indica / hybrid. **Anything with "Haze" in the name is
  `haze`.**
* **Breeder strings must match what is on file** so the breeder filter groups them:
  "Equilibrium", "High & Lonesome", "Doc D", "Hoku Seed Co", "Bodhi".
* **Flower days for unpublished strains are estimated from parentage**, with the reasoning
  in the strain's notes. A stated week range becomes its midpoint ("9-10 weeks; 66d is the
  midpoint"). If he gives a number ("assume 63 days"), use it.
* **Check AI-generated strain info** he pastes against a breeder or nursery source before
  filing it.
* **"AMunk" is Dan's own breeder handle.** Any cross he made — including open-pollinated
  seed out of his own room — is filed with `breeder="AMunk"` and gets **its own strain
  row**, named after the mother with a suffix (`OP` for an unknown father). Seed he bought
  keeps its original breeder.
* **Dispensary clones** (bought at the Haze dispensary, Roots Cannabis Nursery genetics) get
  their own strain row: `seed_type=clone`, `seeds_on_hand=0`, `size=medium`. Read the
  product page at `rootscannabisnursery.com/product/<slug>-strain/` (sometimes `-clones/`)
  before filing. `breeder` is the originator (CSI Humboldt, Pure Melt, King Klone…), not
  Roots, unless Roots made the cross (Blue Wookie). The nursery's name wins, numbers
  included — except "OG Kush No. 3", filed as **Triangle Kush (Roots cut)** at his request.

### Names he uses — resolve, don't rename

He calls plants many things; map his word to the existing record and carry on. Rename only
if he asks. Read the prefix, not the number — bare numbers repeat across strains.

| He says | Means |
|---|---|
| FSLH, SLH | Franco SLH (treat SLH and FSLH as synonyms; "SLH 0" is Franco SLH #0) |
| SSH 98 | Super Silver Haze '98 — not SLH |
| MHP | Mango Hashplant |
| B Sword | Blazing Sword |
| GG Snacks | Gorilla Snacks |
| Swazi | Swazipulco F2 |
| Pac Nepal | Pacific Nepalese |
| London PC | London Pound Cake |
| Sour D | Sour Diesel |
| SSDD | Sunshine Daydream × Sunshine HP |
| Superboof | Superboof × Sunshine HP |
| Cultivators Haze | Cultivators Choice O.P |
| Goji OG | the strain once recorded as "Goji 3x" |
| PNG | PNG-Siamese |
