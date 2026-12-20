# Canopy user guide

Canopy keeps three things in step: what seeds and clones you have, which plants are
running together as a group, and when each group flips and comes down. You enter a flip
date and a flower length; Canopy works out everything else.

Screenshots use the demo season (`flask --app wsgi seed-demo`) with today pinned to
7 September 2026. Numbered callouts refer to the lists under each image.

## The vocabulary

| Term | Meaning |
| --- | --- |
| **Strain** | An entry in your inventory: name, breeder, lineage, seed type, default flower days, seeds on hand. |
| **Plant** | One physical plant. Always of one strain, usually in one group. |
| **Group** | A batch of plants flipped to flower together. Has a number (Grp 1, Grp 2…) or a name (Goji 3x). |
| **Flip** | The day a group goes to 12/12. Stored as *flower start*, recorded on the day it happens — a date after today is rejected. |
| **Flower days** | Days from flip to harvest. The harvest (end) date is always `flip + flower days`. Each plant uses its strain's, unless you set its own on the plant's edit page (a slow pheno, say). |
| **Space** | A shelf, tent or room with a **stage** (clone, vegetative, flowering), any extra stages it doubles up for, and the number of plants it holds. |
| **Location** | Where a plant is right now. Set it explicitly, or Canopy infers it: clones on the clone-stage space, veg plants in the veg-stage space, flowering plants in their group's space. |
| **Container** | Per plant: 16oz, 32oz, 1gal, 2gal or 3gal. Recorded as a fact — Canopy does not compute floor area from it. |
| **Status** | Group: vegetative → flowering → drying → done, read off its plants: flowering while any plant is in flower, drying once one is harvested and none is, vegetative otherwise. Only *done* is yours to set. Plant: clone, vegetative, flowering, harvested, killed. A plant up from seed is vegetative from the day it is popped; there is no seedling status. |
| **Task** | A checkbox in the quick log: watered, fed, pest/mold treatment, defoliated, trained, transplanted, flushed, took clones, cleaned. |

## Dashboard

![Dashboard, annotated](screenshots/dashboard_annotated.png)

1. **Navigation.** Every screen is one click away. The current page is highlighted.
2. **Timeline.** Three tabs: **Flowering**, and one per veg and clone space (**Veg Tent**,
   **Clone Shelf**). Flowering has one bar per scheduled group, coloured to match the
   group, labelled with its strains and flower length; the darker left part of a bar is
   the elapsed portion. A veg or clone tab has one bar per group or lone plant for the
   time it spent in that space, read off its moves; a bar still running reaches today.
   The red line is today. Hover a bar for dates, day count and plant list; click it to
   open the group or plant. Each tab shows everything still going, plus the latest finished rows from the last year,
   33 rows in all —
   the Schedule and History pages show everything. **Full cycle**, at the right of the
   tabs, stays on across tabs: on Flowering it adds the stretch before the flip (plants
   not flipped yet are on the Veg Tent and Clone Shelf tabs); on a space tab it adds the plants' lives before they came in
   and after they left, drawn faint. Scrolls sideways on narrow screens.
   **Project veg tent**, beside it, is a what-if for the flower room: if nothing new went
   into veg and everything in the Veg Tent flipped after 5 weeks of veg, this is what the
   Flowering chart would look like. Each plant counts its 5 weeks from the day it went
   vegetative (not the day it was cut); one already past 5 weeks flips today. Plants of
   one group that would flip together share a bar. Projected bars are dashed; their tip
   gives the veg date, flip and harvest. Room space is ignored, and nothing is saved.
   **+ clones** does the same with the Clone Shelf added: each cutting moves to veg 3
   weeks after it was cut (today, if already past that), then gets 5 weeks of veg. Its
   bar is marked ✂, and with Full cycle on its lead-up shows in stage colours: blue on
   the shelf, green in veg. 3 weeks is the middle of your own record (20 days, over 44
   clones). Press a projection again to turn it off.
3. **In flower now.** A card per active group, sorted by harvest date, with day-of-flower,
   a progress bar and the harvest date. The cards follow the tab: on Veg Tent or Clone
   Shelf they become **In Veg Tent now** / **In Clone Shelf now**, one card per bar still
   open on that chart, with days there, date in and plant count.

   Under each card, every plant in it is listed with icons for where the rest of its
   cutting line is alive — mother, cuttings, cuttings of cuttings:

   | Icon | Stage |
   |---|---|
   | Green sprout | in veg |
   | Blue scissors | on the clone shelf |
   | Red flower | in flower |

   A flower card shows one icon per plant: the sprout when a relative is vegging, else the
   scissors when one is on the clone shelf, else a red flower — the plant is only in
   flower, and nothing of it is kept. On a veg or clone card a plant shows an icon for
   each stage its relatives are in (a red flower: its mother is flowering), and none when
   it has no living relatives. Hover a name to have it spelt out. Harvested and killed
   plants do not count.
4. **Spaces.** Every space with how many of its plants it is holding. Links to the Spaces
   page.
5. **Next 30 days.** Milestones from today on: green dot = a flip recorded today, amber dot = harvest.
6. **Actions.** Export the schedule as Markdown or start a new group.

![Timeline tooltip](screenshots/timeline_tooltip.png)

## History

![History](screenshots/history.png)

Every plant on record, a row each, oldest start first, with no row limit. Each row is
the plant page's life strip laid on a calendar: clone (blue), vegetative
(green) and flowering (amber) stretches, ending in a grey mark for a harvest or a red
one for a kill. Hover a stretch for its dates, days and — on the last one — how the plant
ended and why; click to open the plant. The chart scrolls inside its own box both ways,
with the month header and names pinned, and opens scrolled to today.

A plant whose only logged event is its kill ("vegetative → killed") is drawn in that
stage from its start date. One with no events at all is drawn as a single grey "no stages
recorded" stretch from start to end.

## Schedule

![Schedule, annotated](screenshots/schedule_annotated.png)

1. **Toolbar.** *Print view* (a clean black‑on‑white page that opens the print dialog),
   *ASCII timeline* (plain text that renders in any monospace box), *Export Markdown*
   (see below), *Backup JSON* (full database) and *Restore…*.
2. **Timeline.** Same Gantt as the dashboard.
3. **Events.** Every start and end of flower. Click any column header to sort by it —
   newest date first by default. Past rows are dimmed, today's row is highlighted, and
   future rows are tinted and tagged *upcoming*. On a day where one group ends and
   another starts, the end is listed first.

### Markdown export

The export reproduces the format many growers keep in a notes app:

```markdown
## Groups
- **Grp 1** — Swazipulco F2, Gorilla Snacks I
  killed: ~~Lemon Lime Haze 1~~
...
## Schedule
| date | event |
| ---: | --- |
| Sep 22 | Grp 6 end flower (70 days) |
| Sep 22 | Grp 12 start flower |
...
## Timeline
(ASCII Gantt inside a code fence)
```

The ASCII timeline uses only `=`, `+`, `-`, `|` and `*`, so it survives Joplin,
Obsidian, GitHub, email and terminals without alignment problems.

### Backup and restore

*Backup JSON* downloads everything (spaces, strains, groups, plants, harvests, journal).
*Restore…* accepts that file; with **Replace all existing data** ticked it wipes the
database first, otherwise it appends. IDs are re‑mapped so relations survive. A group saved as *planned* in an older backup
restores as *vegetative*.

## Groups

![Groups list, annotated](screenshots/groups_annotated.png)

1. **Filter.** *Active* hides finished groups, *Finished* shows only them, *All* shows both.
2. **Table.** Status badge, space, flip and harvest dates, flower days, current day of
   flower, and the living strains (with a red count of killed plants where relevant).

### Group detail

![Group detail, annotated](screenshots/group_detail_annotated.png)

1. **Header.** Status, flip date, harvest date, flower length, day of flower and space.
2. **Actions.** Add a plant (pre‑assigned to this group), edit, or delete. Deleting a group
   keeps its plants and simply unassigns them.
3. **Progress.** Elapsed share of the flowering window, in the group's colour.
4. **Plants.** Every plant with strain, status, location and notes. **Kill** marks a
   plant killed today with reason "Culled"; use the plant page for a specific date or
   reason. Killed plants stay listed, dimmed, so the record is complete.
5. **Move all living plants to…** one action to walk a whole group from the clone shelf
   to the veg tent to the flower tent. Plant statuses follow the destination stage; moving
   into a flower space also sets the group's space and flip date if they were blank. The
   line shows how many plants the group will bring to flower.
6. **Harvest.** Record a harvest for the whole group or a single plant, with a date and
   any notes. The plants it covers are marked harvested, and the group moves to *drying*
   once nothing is left in flower — no second step. A single plant can also be cut from
   its own page (*Set status → harvested*), which settles the group the same way when it
   is the last one still flowering. *Harvested* is the plant-level name for *drying*;
   there is no separate drying status for a plant.
7. **Details and status.** Key dates and a row of status buttons. Marking a group
   *flowering* moves its living plants to flowering (and sets today as the flip date if
   none was set); marking it *drying* or *done* moves flowering plants to harvested.
8. **Quick log** for this group — tick what you did, add an optional note, **Log**. The
   entry's title is built from the ticks, and it is attached to this group.
9. **Journal.** Entries newest first with task chips; a longer titled entry can be added
   below.

### Groups with no flip date

A group without a flip date is not on the timeline. When it goes into flower, set the flip
date on the group form that day (or mark the group *flowering*, which sets today if none
was set). The form rejects a date after today: "Can't be in the future — record it on the
day it happens."

### Killed plants

![Group with killed plants](screenshots/group_with_kills.png)

Killed plants keep their reason and date, are excluded from strain summaries and capacity
counts, and are struck through in the Markdown export.

### New group form

![New group form](screenshots/group_form.png)

The next free group number and a timeline colour are pre‑filled. Leave *Flower start*
blank for a group that has not gone into flower yet.

## Plants

![Plants, annotated](screenshots/plants_annotated.png)

1. **Filters.** Combine status, group and strain.
2. **Table.** Strain and group are links; killed and harvested rows are dimmed and show
   the end date and reason.

![Plant detail](screenshots/plant_detail.png)

A plant page shows lineage, dates and the group's flip window; a killed plant shows its
history, a living one has a *Mark as killed* form with date and reason, and status
buttons for the normal lifecycle. Under the notes, **Add note** takes a date (today by
default, never in the future) and a line of text, and appends `YYYY-MM-DD: <note>` to the
plant's notes as a paragraph of its own.

## Inventory

![Inventory, annotated](screenshots/inventory_annotated.png)

1. **Search and filter.** Free text over name, breeder and lineage, plus seed type,
   expression, breeder and flower-length filters. They stack: each one narrows what the
   others left. Results update as you type or change a filter — there is no button to
   press. Every word you type must match, each in any of the three fields, so
   "bodhi haze" finds Bodhi's hazes. Escape empties the search; Clear resets everything.
   The address bar follows the filter, so a reload or a copied link shows the same rows.
2. **Add strain.**
3. **Table.** Seed type badge, expression (sativa / haze / indica / hybrid), size,
   default flower days (copied into groups you plan), seeds on hand and the number of
   plants ever grown from the strain. Click any column header to sort by it; the default
   is strain name A–Z.
4. **Seed adjusters.** − / + change the count in place; it never drops below zero.
5. **Export inventory.** Downloads `canopy-inventory-<date>.zip` holding the whole
   inventory — every strain, whatever the filter shows — as `.json` (every field plus
   plants grown and living) and `.md` (grouped by breeder, with type, expression, size,
   flower days, lineage, plants grown and notes).

![Strain detail](screenshots/strain_detail.png)

**How to grow it.** Under the plant table, the strain's grow profile: which variation on
the easy-soil recipe it gets, its flower pot, Multi-Cal, Epsom and top-dress, why, the
profile's steps (the long-flower profiles walk through the 1 gal to 3 gal pacing day by
day), and the watering every plant gets. Change any of it on the strain's edit page. To
load a whole sheet, run `flask --app wsgi import-grow-profiles <sheet.csv>`; add
`--estimated-days` to also take the sheet's estimated flower days.

![How to grow it](screenshots/strain_grow.png)

**How long it actually ran.** The strain page's heading puts your real harvests beside the
planned flower days — "70 day flower · harvested at 60–66 days, avg 64 (6 runs)" — and
the plant table's **Days** column gives each harvested plant's flip-to-chop length. Culls
don't count. The planned flower days never change on their own: if your runs keep landing
early, edit the strain.

**Pop seeds**, on a strain page, starts a pack in one go: how many, which group (a new
one named after the strain by default, an existing one, or none), where (the Veg Tent
by default) and the date (today at the latest). The plants start in veg, labelled
`<Strain> #1`, `#2`, … continuing from the strain's highest number. Seed counts are left
alone.

A strain page lists every plant grown from it with group, status, flip and harvest dates —
a quick way to see how a cultivar has performed across runs. A strain with plants can't be
deleted (delete the plants first) so history is never lost by accident.

## Spaces

![Spaces, annotated](screenshots/spaces_annotated.png)

1. **One card per space**, ordered clone → veg → flower. Each shows its stage and any
   extra stages it doubles up for, how many plants it holds, a load bar, how many more
   fit right now, and which groups are in it.
The timeline has a **Full cycle** button. Off, it draws flower windows only. On, each bar
gains the stretch before the flip — alive but not yet flowering — and groups that have not
flipped yet appear as well.

2. **Load over the season** for each flowering space: plant count at every flip and
   harvest, the space's capacity as a dashed line, today in red.

### Checking a space against what is in it

**Spaces → Check** lists every plant Canopy believes is in that space. Tick what
you can see and submit. Unticked plants get a dated note saying they were not found, and
the whole check is written up as one journal entry on the space — nothing is killed, moved
or re-dated. A free-text box records anything in the space that Canopy does not know about.

### Setting up your spaces

Add one space per physical area — for example a clone shelf (stage *clone*, holds 72), a
veg tent (stage *vegetative*, holds 32) and a flower tent (stage *flowering*, holds 36).
How many fit is your number, not a calculation. If a space doubles up — a clone shelf that
is also where a male drops pollen and where veg overflows — tick those stages under **Also
used for**, and plants moved there keep the stage they are already in.

### Moving plants through the tents

Take cuts → they sit on the clone shelf (status *clone*); popped seeds start in the Veg
Tent (status *vegetative*). Open the group → **Move all living plants to Veg Tent**. When the flower tent opens, **Move all
living plants to Flower Room** — the group becomes flowering, its flip date is today, and
the timeline updates. Single plants can be moved from their own page.

## Journal

![Journal, annotated](screenshots/journal_annotated.png)

1. **Autowrite**, the **Change log**, the two exports (see below), and **New entry** for a
   longer note with a title and body (tasks optional).
2. **Filter** by space and by task — "show me every time I fed the flower tent".
3. Entries newest first, with task chips and a tag for the space, group or plant they
   were logged against.

The journal is deliberately inert: entries are yours to read, and nothing in the app
derives numbers or warnings from them.

For a quick entry, the quick log on a group's page is the fast path.

### Change log and Autowrite

Canopy logs every change to a plant, a group or a harvest: status changes, moves, flips,
kills, cuttings, notes, containers, labels. **Change log** lists them newest first, with
whether each one is in the journal yet.

**Autowrite (N)** writes the N changes not in the journal yet into entries: one per group
per day, and one per plant for plants with no group. Cuttings taken off one mother on the
same day share an entry. Each entry starts with the strain, breeder, lineage, space and day
of flower on that date, then lists the changes, with the plants that had the same change
named on one line. Moves and new pots tick *Transplanted*; cuttings tick *Took clones*.
The entries are ordinary journal entries, so you can edit or delete them. Pressing
Autowrite again only writes changes made since.

**Export JSON** and **Export Markdown** download the whole journal, oldest first. Photos
are named in the export, not included.

## Reports

![Reports, annotated](screenshots/reports_annotated.png)

1. **Survival per strain** (harvested ÷ finished) and **why plants were lost**, from
   kill reasons.
2. The flower tent's load chart over the season, then a full per-strain table
   (grown, harvested, killed, survival, groups).

## Print view

![Print view](screenshots/print.png)

A black‑on‑white page with the group list, event table and ASCII timeline. It opens the
browser print dialog automatically.

## On a phone

![Mobile dashboard](screenshots/mobile_dashboard.png)

The sidebar becomes a top bar, panels stack, and the timeline scrolls sideways inside its
panel.

## Everyday workflows

**Start the next run.** Inventory → pick strains → Groups →
*New group* (leave the date blank) → *Add plant* for each seed you pop. On the day the
group goes into flower, set its flip date on the group form and it appears on the timeline.

**Daily.** Journal → *New entry* → pick the tent, tick watered / fed → save. Or, for one group, its page → *Quick log*.

**Move a group up a stage.** Group page → *Move all living plants to* → the next tent.

**Flip day.** Open the group → *flowering*. Plants move with it and the timeline updates.

**Lose a plant.** Group page → **Kill**, or the plant page for a specific date and reason.

**Harvest.** *Record a harvest* on the group (or on one plant, or *Set status →
harvested* from the plant page); the group moves to *drying* once nothing is left in
flower → later *done* to archive it from the active list.

**Keep your notes app current.** Schedule → *Export Markdown* and paste; or
`flask --app wsgi export-markdown > schedule.md`.

**Back up.** Schedule → *Backup JSON*. Keep the file somewhere safe; *Restore…* brings it
back on any machine.
