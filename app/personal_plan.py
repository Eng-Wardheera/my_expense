
"""
Standalone Personal Plan & Schedule blueprint for Maareeye.

Database:
    PostgreSQL + Flask-SQLAlchemy

Register:
    from app.personal_plan import create_personal_plan_blueprint
    app.register_blueprint(create_personal_plan_blueprint())

Template:
    templates/backend/pages/components/personal_plans/personal_plan.html

Uses:
    PersonalPlan model from app.modal

Does not modify:
    personal_timeline
"""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)


from flask_login import current_user, login_required
from sqlalchemy import and_

from app.extensions import db
from app.modal import PersonalPlan


TZ = ZoneInfo("Africa/Mogadishu")

STATUSES = (
    "pending",
    "in_progress",
    "completed",
    "cancelled",
)

PRIORITIES = (
    "low",
    "medium",
    "high",
    "urgent",
)

CATEGORIES = (
    "Personal",
    "Work",
    "Study",
    "Health",
    "Finance",
    "Family",
    "Business",
    "Other",
)


# ---------------------------------------------------------
# TIME HELPERS
# ---------------------------------------------------------

def now_local():
    return datetime.now(TZ)


# ---------------------------------------------------------
# USER HELPERS
# ---------------------------------------------------------

def owner_id():
    """
    Get authenticated user's PostgreSQL primary key.
    """

    raw = getattr(current_user, "id", None)

    if raw is None:
        abort(403)

    return raw


def owned_query():
    """
    Query plans belonging only to the logged-in user.
    """

    return PersonalPlan.query.filter_by(
        user_id=owner_id()
    )


def get_owned(plan_id):
    """
    Fetch a plan belonging to the current user.
    """

    try:
        plan_id = int(plan_id)
    except (TypeError, ValueError):
        abort(404)

    plan = owned_query().filter_by(
        id=plan_id
    ).first()

    if not plan:
        abort(404)

    return plan


# ---------------------------------------------------------
# SERIALIZATION
# ---------------------------------------------------------

def plan_to_dict(plan):
    """
    Convert SQLAlchemy model into a template/API-friendly dict.
    """

    return {
        "id": str(plan.id),
        "user_id": plan.user_id,
        "title": plan.title or "",
        "description": plan.description or "",
        "plan_date": (
            plan.plan_date.isoformat()
            if plan.plan_date else ""
        ),
        "due_date": (
            plan.due_date.isoformat()
            if plan.due_date else ""
        ),
        "start_time": (
            plan.start_time.strftime("%H:%M")
            if plan.start_time else ""
        ),
        "end_time": (
            plan.end_time.strftime("%H:%M")
            if plan.end_time else ""
        ),
        "category": plan.category or "Personal",
        "priority": plan.priority or "medium",
        "status": plan.status or "pending",
        "progress": plan.progress or 0,
        "notes": plan.notes or "",
        "created_at": plan.created_at,
        "updated_at": plan.updated_at,
        "completed_at": plan.completed_at,
    }


# ---------------------------------------------------------
# FORM VALIDATION
# ---------------------------------------------------------

def parse_date(value, label, required=False):

    value = (value or "").strip()

    if not value:
        if required:
            raise ValueError(f"{label} waa qasab.")
        return None

    try:
        return date.fromisoformat(value)

    except ValueError:
        raise ValueError(
            f"{label} sax ma aha. Isticmaal YYYY-MM-DD."
        )


def parse_time(value, label):

    value = (value or "").strip()

    if not value:
        return None

    try:
        return time.fromisoformat(value)

    except ValueError:
        raise ValueError(
            f"{label} sax ma aha. Isticmaal HH:MM."
        )


def form_data():

    title = (
        request.form.get("title") or ""
    ).strip()

    if not title:
        raise ValueError(
            "Cinwaanka qorshaha waa qasab."
        )

    if len(title) > 150:
        raise ValueError(
            "Cinwaanka kama badnaan karo 150 xaraf."
        )

    plan_date = parse_date(
        request.form.get("plan_date"),
        "Taariikhda",
        required=True
    )

    due_date = parse_date(
        request.form.get("due_date"),
        "Due date"
    )

    start_time = parse_time(
        request.form.get("start_time"),
        "Waqtiga bilowga"
    )

    end_time = parse_time(
        request.form.get("end_time"),
        "Waqtiga dhammaadka"
    )

    if start_time and end_time and end_time < start_time:
        raise ValueError(
            "Waqtiga dhammaadka kama horreyn karo waqtiga bilowga."
        )

    if due_date and due_date < plan_date:
        raise ValueError(
            "Due date kama horreyn karto taariikhda qorshaha."
        )

    status = (
        request.form.get("status") or "pending"
    ).lower()

    priority = (
        request.form.get("priority") or "medium"
    ).lower()

    category = (
        request.form.get("category") or "Personal"
    ).strip()

    if status not in STATUSES:
        status = "pending"

    if priority not in PRIORITIES:
        priority = "medium"

    if category not in CATEGORIES:
        category = "Other"

    try:
        progress = max(
            0,
            min(
                100,
                int(request.form.get("progress") or 0)
            )
        )

    except (TypeError, ValueError):
        progress = 0

    if status == "completed":
        progress = 100

    return {
        "title": title,
        "description": (
            request.form.get("description") or ""
        ).strip()[:5000],

        "plan_date": plan_date,
        "due_date": due_date,

        "start_time": start_time,
        "end_time": end_time,

        "category": category,
        "priority": priority,
        "status": status,
        "progress": progress,

        "notes": (
            request.form.get("notes") or ""
        ).strip()[:5000],
    }


# ---------------------------------------------------------
# STATISTICS
# ---------------------------------------------------------

def make_stats(records, today):

    return {
        "total": len(records),

        "pending": sum(
            p.get("status") == "pending"
            for p in records
        ),

        "in_progress": sum(
            p.get("status") == "in_progress"
            for p in records
        ),

        "completed": sum(
            p.get("status") == "completed"
            for p in records
        ),

        "urgent": sum(
            p.get("priority") == "urgent"
            and p.get("status") not in (
                "completed",
                "cancelled"
            )
            for p in records
        ),

        "today": sum(
            p.get("plan_date") == today
            for p in records
        ),
    }


# ---------------------------------------------------------
# BLUEPRINT
# ---------------------------------------------------------

def create_personal_plan_blueprint():

    bp = Blueprint(
        "plan",
        __name__,
        url_prefix="/plan"
    )

    # -----------------------------------------------------
    # TEMPLATE RENDERING
    # -----------------------------------------------------

    def render_page(
        plans=None,
        edit_plan=None,
        mode="week",
        selected=None,
        status_filter="all",
        range_start="",
        range_end=""
    ):

        today = now_local().date().isoformat()

        selected = selected or today

        all_records = [
            plan_to_dict(item)
            for item in owned_query().all()
        ]

        plans = plans if plans is not None else []

        if edit_plan:
            edit_plan = plan_to_dict(edit_plan)

        return render_template(
            "backend/pages/components/personal_plans/personal_plan.html",

            plans=plans,
            edit_plan=edit_plan,

            stats=make_stats(
                all_records,
                today
            ),

            today=today,
            selected_date=selected,
            view_mode=mode,

            range_start=range_start,
            range_end=range_end,

            status_filter=status_filter,

            categories=CATEGORIES,
            statuses=STATUSES,
            priorities=PRIORITIES,
        )

    # -----------------------------------------------------
    # DASHBOARD
    # -----------------------------------------------------

    @bp.route("/", methods=["GET"])
    @login_required
    def plan_dashboard():

        today = now_local().date()

        selected = request.args.get(
            "date",
            today.isoformat()
        )

        try:
            chosen = date.fromisoformat(selected)

        except ValueError:
            chosen = today
            selected = today.isoformat()

        mode = (
            request.args.get("view", "week")
        ).lower()

        if mode not in (
            "day",
            "week",
            "month",
            "all"
        ):
            mode = "week"

        if mode == "day":

            start = chosen
            end = chosen

        elif mode == "month":

            start = chosen.replace(day=1)

            next_month = (
                start.replace(day=28)
                + timedelta(days=4)
            ).replace(day=1)

            end = next_month - timedelta(days=1)

        elif mode == "all":

            start = None
            end = None

        else:

            start = chosen - timedelta(
                days=chosen.weekday()
            )

            end = start + timedelta(days=6)

        query = owned_query()

        if start and end:

            query = query.filter(
                PersonalPlan.plan_date >= start,
                PersonalPlan.plan_date <= end
            )

        status_filter = (
            request.args.get("status", "all")
        ).lower()

        if status_filter in STATUSES:

            query = query.filter_by(
                status=status_filter
            )

        else:
            status_filter = "all"

        records = query.order_by(
            PersonalPlan.plan_date.asc(),
            PersonalPlan.start_time.asc(),
            PersonalPlan.created_at.desc()
        ).all()

        plans = [
            plan_to_dict(item)
            for item in records
        ]

        return render_page(
            plans=plans,
            mode=mode,
            selected=selected,
            status_filter=status_filter,

            range_start=(
                start.isoformat() if start else ""
            ),

            range_end=(
                end.isoformat() if end else ""
            ),
        )

    # -----------------------------------------------------
    # ADD PLAN
    # -----------------------------------------------------

    @bp.route("/add", methods=["POST"])
    @login_required
    def plan_add():

        try:

            payload = form_data()
            now = now_local()

            plan = PersonalPlan(
                user_id=owner_id(),

                **payload,

                created_at=now,
                updated_at=now,

                completed_at=(
                    now
                    if payload["status"] == "completed"
                    else None
                )
            )

            db.session.add(plan)
            db.session.commit()

            flash(
                "Qorshaha si guul leh ayaa loo diiwaangeliyey.",
                "success"
            )

        except ValueError as exc:

            db.session.rollback()
            flash(str(exc), "danger")

        except Exception:

            db.session.rollback()

            current_app.logger.exception(
                "Failed to create personal plan"
            )

            flash(
                "Qorshaha lama diiwaangelin. Fadlan mar kale isku day.",
                "danger"
            )

        return redirect(
            url_for("plan.plan_dashboard")
        )

    # -----------------------------------------------------
    # EDIT PLAN
    # -----------------------------------------------------

    @bp.route("/<int:plan_id>/edit", methods=["GET", "POST"])
    @login_required
    def plan_edit(plan_id):

        plan = get_owned(plan_id)

        if request.method == "POST":

            try:

                payload = form_data()

                for key, value in payload.items():
                    setattr(plan, key, value)

                now = now_local()

                plan.updated_at = now

                if plan.status == "completed":

                    plan.completed_at = (
                        plan.completed_at or now
                    )

                else:
                    plan.completed_at = None

                db.session.commit()

                flash(
                    "Qorshaha waa la cusboonaysiiyey.",
                    "success"
                )

                return redirect(
                    url_for("plan.plan_dashboard")
                )

            except ValueError as exc:

                db.session.rollback()
                flash(str(exc), "danger")

            except Exception:

                db.session.rollback()

                current_app.logger.exception(
                    "Failed to update personal plan"
                )

                flash(
                    "Qorshaha lama cusboonaysiin.",
                    "danger"
                )

        return render_page(
            edit_plan=plan
        )

    # -----------------------------------------------------
    # DELETE PLAN
    # -----------------------------------------------------

    @bp.route("/<int:plan_id>/delete", methods=["POST"])
    @login_required
    def plan_delete(plan_id):

        plan = get_owned(plan_id)

        try:

            db.session.delete(plan)
            db.session.commit()

            flash(
                "Qorshaha waa la tirtiray.",
                "success"
            )

        except Exception:

            db.session.rollback()

            current_app.logger.exception(
                "Failed to delete personal plan"
            )

            flash(
                "Qorshaha lama tirtiri karin.",
                "danger"
            )

        return redirect(
            url_for("plan.plan_dashboard")
        )

    # -----------------------------------------------------
    # UPDATE STATUS
    # -----------------------------------------------------

    @bp.route("/<int:plan_id>/status", methods=["POST"])
    @login_required
    def plan_update_status(plan_id):

        plan = get_owned(plan_id)

        status = (
            request.form.get("status") or ""
        ).lower()

        if status not in STATUSES:
            abort(400)

        now = now_local()

        plan.status = status

        if status == "completed":

            plan.progress = 100
            plan.completed_at = now

        else:

            plan.progress = min(
                int(plan.progress or 0),
                99
            )

            plan.completed_at = None

        plan.updated_at = now

        try:

            db.session.commit()

            flash(
                "Xaaladda qorshaha waa la beddelay.",
                "success"
            )

        except Exception:

            db.session.rollback()

            current_app.logger.exception(
                "Failed to update plan status"
            )

            flash(
                "Xaaladda qorshaha lama beddeli karin.",
                "danger"
            )

        return redirect(
            url_for("plan.plan_dashboard")
        )

    # -----------------------------------------------------
    # CALENDAR EVENTS API
    # -----------------------------------------------------

    @bp.route("/api/events", methods=["GET"])
    @login_required
    def plan_events():

        query = owned_query()

        start_value = request.args.get("start")
        end_value = request.args.get("end")

        try:

            if start_value:

                start_date = date.fromisoformat(
                    start_value[:10]
                )

                query = query.filter(
                    PersonalPlan.plan_date >= start_date
                )

            if end_value:

                end_date = date.fromisoformat(
                    end_value[:10]
                )

                query = query.filter(
                    PersonalPlan.plan_date <= end_date
                )

        except ValueError:
            return jsonify({
                "success": False,
                "message": "Invalid date range."
            }), 400

        records = query.order_by(
            PersonalPlan.plan_date.asc(),
            PersonalPlan.start_time.asc()
        ).all()

        result = []

        for plan in records:

            result.append({
                "id": str(plan.id),

                "title": plan.title or "Untitled",

                "date": (
                    plan.plan_date.isoformat()
                    if plan.plan_date else ""
                ),

                "start": (
                    plan.start_time.strftime("%H:%M")
                    if plan.start_time else ""
                ),

                "end": (
                    plan.end_time.strftime("%H:%M")
                    if plan.end_time else ""
                ),

                "status": plan.status or "pending",

                "priority": plan.priority or "medium",

                "category": plan.category or "Personal",

                "url": url_for(
                    "plan.plan_edit",
                    plan_id=plan.id
                ),
            })

        return jsonify(result)

    return bp
