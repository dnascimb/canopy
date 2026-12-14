from __future__ import annotations

import re

from flask import Blueprint, Response, abort, flash, redirect, render_template, request, url_for
from sqlalchemy import func

from ..extensions import db
from ..forms import PopSeedsForm, StrainForm
from ..models import (
    Expression,
    Group,
    GroupStatus,
    GrowProfile,
    Plant,
    PlantSize,
    PlantStatus,
    SeedType,
    Space,
    SpaceStage,
    Strain,
    next_group_color,
)
from ..services import grow, inventory, inventory_export, lifecycle, spacing
from ..services import scheduling as sched

bp = Blueprint("strains", __name__)


@bp.get("/")
def index():
    """Every strain, with the ones outside the filter rendered hidden.

    The page ships the whole inventory so static/js/inventory.js can narrow it in place as
    the controls change, with no round trip per keystroke. See services/inventory.py.
    """
    f = inventory.StrainFilter.from_args(request.args)
    # Ascending by default. Case-insensitive so this matches the locale-aware order
    # sortable.js re-applies client-side; SQLite's default collation is not.
    strains = db.session.query(Strain).order_by(func.lower(Strain.name)).all()
    # One grouped count rather than loading every strain's plants to take a length.
    plant_counts = dict(
        db.session.query(Plant.strain_id, func.count(Plant.id)).group_by(Plant.strain_id)
    )
    breeders = [
        b for (b,) in db.session.query(Strain.breeder).distinct().order_by(Strain.breeder) if b
    ]
    return render_template(
        "strains/index.html",
        strains=strains,
        matching=inventory.matching_ids(f),
        plant_counts=plant_counts,
        q=f.q,
        seed_type=f.seed_type,
        breeder=f.breeder,
        days=f.days,
        expression=f.expression,
        seed_types=list(SeedType),
        expressions=list(Expression),
        breeders=breeders,
        day_ranges=inventory.DAY_RANGES,
        no_breeder=inventory.NO_BREEDER,
        filtered=f.active,
    )


@bp.get("/export.zip")
def export_zip():
    """The whole inventory, JSON and Markdown, zipped."""
    today = sched.today()
    name = f"canopy-inventory-{today.isoformat()}.zip"
    return Response(
        inventory_export.to_zip(today),
        mimetype="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@bp.route("/new", methods=["GET", "POST"])
def create():
    form = StrainForm()
    if form.validate_on_submit():
        s = Strain()
        form.populate_obj(s)
        s.seed_type = SeedType(form.seed_type.data)
        s.size = PlantSize(form.size.data)
        s.expression = Expression(form.expression.data) if form.expression.data else None
        s.grow_profile = GrowProfile(form.grow_profile.data) if form.grow_profile.data else None
        db.session.add(s)
        db.session.commit()
        flash(f"Added {s.name} to inventory.", "success")
        return redirect(url_for("strains.detail", strain_id=s.id))
    return render_template("strains/form.html", form=form, strain=None)


NEW_GROUP = -1


def _pop_choices(form: PopSeedsForm, strain: Strain) -> list[Space]:
    spaces = db.session.query(Space).order_by(Space.id).all()
    form.space_id.choices = [(0, "— by stage (automatic) —")] + [
        (sp.id, f"{sp.name} · {sp.stage.value}") for sp in spaces
    ]
    open_groups = (
        db.session.query(Group).filter(Group.status != GroupStatus.done).order_by(Group.number)
    )
    form.group_id.choices = [
        (NEW_GROUP, f"New group: {strain.name}"),
        (0, "— no group —"),
    ] + [(g.id, g.label) for g in open_groups]
    return spaces


@bp.get("/<int:strain_id>")
def detail(strain_id: int):
    s = db.session.get(Strain, strain_id) or abort(404)
    plants = sorted(s.plants, key=lambda p: (p.group.number if p.group else 9999, p.label))
    pop_form = PopSeedsForm(sown_on=sched.today(), group_id=NEW_GROUP)
    spaces = _pop_choices(pop_form, s)
    if tent := spacing.default_space(SpaceStage.vegetative, spaces):
        pop_form.space_id.data = tent.id
    return render_template(
        "strains/detail.html",
        strain=s,
        plants=plants,
        pop_form=pop_form,
        PlantStatus=PlantStatus,
        profile=grow.PROFILES.get(s.grow_profile),
        every_plant=grow.EVERY_PLANT,
    )


@bp.post("/<int:strain_id>/pop")
def pop_seeds(strain_id: int):
    """Pop N seeds of one strain: N plants in veg, numbered on from the strain's other plants."""
    s = db.session.get(Strain, strain_id) or abort(404)
    form = PopSeedsForm()
    _pop_choices(form, s)
    if not form.validate_on_submit():
        flash("Tell me how many seeds and when they were popped (today at the latest).", "error")
        return redirect(url_for("strains.detail", strain_id=s.id))

    # Continue the strain's own numbering rather than restarting at 1.
    used = [
        int(m.group(1))
        for p in s.plants
        if (m := re.fullmatch(rf"{re.escape(s.name)} #(\d+)", p.label))
    ]
    start = max(used, default=0) + 1
    space = db.session.get(Space, form.space_id.data) if form.space_id.data else None

    group = None
    if form.group_id.data == NEW_GROUP:
        last = db.session.query(db.func.max(Group.number)).scalar() or 0
        colors = [c for (c,) in db.session.query(Group.color).all()]
        group = Group(number=last + 1, name=s.name, color=next_group_color(colors))
        db.session.add(group)
    elif form.group_id.data:
        group = db.session.get(Group, form.group_id.data)

    made = []
    for i in range(form.count.data):
        plant = Plant(
            label=f"{s.name} #{start + i}",
            strain=s,
            group=group,
            status=PlantStatus.vegetative,
            space=space,
            started_on=form.sown_on.data,
        )
        db.session.add(plant)
        db.session.flush()
        lifecycle.born(plant, on=form.sown_on.data, space=space, note="Popped from seed.")
        made.append(plant)
    db.session.commit()

    into = f" in {group.label}" if group else ""
    flash(
        f"Popped {len(made)} seed{'s' if len(made) != 1 else ''}{into}: "
        f"{made[0].label} to {made[-1].label}.",
        "success",
    )
    if group:
        return redirect(url_for("groups.detail", group_id=group.id))
    return redirect(url_for("strains.detail", strain_id=s.id))


@bp.route("/<int:strain_id>/edit", methods=["GET", "POST"])
def edit(strain_id: int):
    s = db.session.get(Strain, strain_id) or abort(404)
    form = StrainForm(obj=s)
    if request.method == "GET":
        form.grow_profile.data = s.grow_profile.value if s.grow_profile else ""
    if form.validate_on_submit():
        form.populate_obj(s)
        s.seed_type = SeedType(form.seed_type.data)
        s.size = PlantSize(form.size.data)
        s.expression = Expression(form.expression.data) if form.expression.data else None
        s.grow_profile = GrowProfile(form.grow_profile.data) if form.grow_profile.data else None
        db.session.commit()
        flash("Saved changes.", "success")
        return redirect(url_for("strains.detail", strain_id=s.id))
    return render_template("strains/form.html", form=form, strain=s)


@bp.post("/<int:strain_id>/delete")
def delete(strain_id: int):
    s = db.session.get(Strain, strain_id) or abort(404)
    if s.plants:
        flash("This strain has plants recorded; remove those first.", "error")
        return redirect(url_for("strains.detail", strain_id=s.id))
    db.session.delete(s)
    db.session.commit()
    flash(f"Deleted {s.name}.", "success")
    return redirect(url_for("strains.index"))


@bp.post("/<int:strain_id>/adjust")
def adjust(strain_id: int):
    """Quick +/- on seed count from the inventory table."""
    s = db.session.get(Strain, strain_id) or abort(404)
    delta = int(request.form.get("delta", 0))
    s.seeds_on_hand = max(0, s.seeds_on_hand + delta)
    db.session.commit()
    return redirect(request.referrer or url_for("strains.index"))
