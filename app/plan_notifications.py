
"""
Maareeye Personal Plan Notifications
Email + Browser Web Push + Protected Cron
Timezone: Africa/Mogadishu

Cron URL:
    https://maareye.vercel.app/plan/notifications/cron

Required Environment Variables:
    CRON_SECRET
    VAPID_PUBLIC_KEY
    VAPID_PRIVATE_KEY
    VAPID_CLAIMS_EMAIL
    APP_BASE_URL

Optional:
    PLAN_REMINDER_WINDOW_MINUTES=10
    PLAN_CRON_LOCK_MINUTES=15
"""

from __future__ import annotations

import os
import json
import html
import hmac
import secrets
import logging

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from bson import ObjectId
from flask import Blueprint, jsonify, request, current_app
from flask_login import current_user, login_required
from flask_mail import Message

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError


TZ = ZoneInfo("Africa/Mogadishu")
UTC = timezone.utc

logger = logging.getLogger(__name__)


# =========================================================
# CONFIGURATION
# =========================================================

def _env_int(name, default, minimum=1):
    try:
        return max(minimum, int(os.getenv(name, str(default))))
    except (TypeError, ValueError):
        return default


def _now():
    return datetime.now(TZ)


def _utc_now():
    return datetime.now(UTC)


def _config_value(name, config_name=None, default=""):
    return (
        os.getenv(name)
        or current_app.config.get(config_name or name)
        or default
    ).strip()


def _cron_secret():
    return _config_value("CRON_SECRET")


def _vapid_public_key():
    return _config_value("VAPID_PUBLIC_KEY")


def _vapid_private_key():
    return _config_value("VAPID_PRIVATE_KEY")


def _vapid_subject():
    return _config_value(
        "VAPID_CLAIMS_EMAIL",
        default="mailto:admin@example.com"
    )


def _base_url(app):
    return (
        os.getenv("APP_BASE_URL")
        or app.config.get("PUBLIC_BASE_URL")
        or "https://maareye.vercel.app"
    ).strip().rstrip("/")


# =========================================================
# USER HELPERS
# =========================================================

def _user_ids(user):
    raw = getattr(user, "id", None) or getattr(user, "_id", None)

    if raw is None:
        return [], None

    text = str(raw)

    try:
        oid = raw if isinstance(raw, ObjectId) else ObjectId(text)
        return [oid, text], oid
    except Exception:
        return [text], text


def _owner_values(raw_owner):
    if raw_owner is None:
        return []

    values = [raw_owner, str(raw_owner)]

    try:
        oid = ObjectId(str(raw_owner))
        if oid not in values:
            values.append(oid)
    except Exception:
        pass

    return values


def _get_owner_email(owner):
    if not owner:
        return None

    email = (
        owner.get("email")
        or owner.get("google_email")
        or owner.get("mail")
        or ""
    )

    email = str(email).strip()

    if not email or "@" not in email:
        return None

    return email


def _get_plan_owner(mongo, raw_owner):
    values = _owner_values(raw_owner)

    if not values:
        return None

    return mongo.db.users.find_one({
        "_id": {"$in": values}
    })


# =========================================================
# DEADLINE
# =========================================================

def _deadline_for(plan):
    raw_date = (
        plan.get("due_date")
        or plan.get("plan_date")
        or plan.get("deadline")
    )

    if not raw_date:
        return None

    raw_time = (
        plan.get("end_time")
        or plan.get("due_time")
        or plan.get("start_time")
        or "09:00"
    )

    try:
        if isinstance(raw_date, datetime):
            day = raw_date.date()
        else:
            day = datetime.strptime(
                str(raw_date)[:10],
                "%Y-%m-%d"
            ).date()

        if isinstance(raw_time, datetime):
            clock = raw_time.time()
        else:
            clock = datetime.strptime(
                str(raw_time)[:5],
                "%H:%M"
            ).time()

        return datetime.combine(day, clock, tzinfo=TZ)

    except (TypeError, ValueError):
        return None


# =========================================================
# REMINDER LOGIC
# =========================================================

def _reminder_kind(delta_seconds, now, deadline):
    window_minutes = _env_int(
        "PLAN_REMINDER_WINDOW_MINUTES",
        10,
        minimum=1
    )

    window = window_minutes * 60

    reminders = (
        (24, "24h"),
        (3, "3h"),
        (1, "1h"),
    )

    for hours, label in reminders:
        target = hours * 3600

        if target - window <= delta_seconds <= target + 30:
            if hours == 24:
                message = "Deadline-ka qorshahaagu waa berri."
            else:
                message = (
                    f"Deadline-ka qorshahaaga waxaa ka haray "
                    f"{hours} saac."
                )

            return label, message

    # Deadline waqtigiisa
    if -window <= delta_seconds <= 30:
        return (
            "due",
            "Waqtigii deadline-ka qorshahaaga ayaa la gaaray."
        )

    # Reminder maalinle ah haddii deadline-ku dhaafay
    if delta_seconds < -window:
        overdue_key = f"overdue-{now.date().isoformat()}"

        return (
            overdue_key,
            "Qorshahaagu wuu dhaafay waqtigii loogu talagalay."
        )

    return None, None


# =========================================================
# CRON AUTHENTICATION
# =========================================================

def _cron_authorized():
    """
    Waxay aqbashaa labada header:

    Authorization: Bearer YOUR_CRON_SECRET

    Ama:

    X-Cron-Secret: YOUR_CRON_SECRET
    """

    expected_secret = _cron_secret()

    if not expected_secret:
        current_app.logger.error(
            "CRON_SECRET is missing from environment."
        )
        return False, "missing"

    authorization = request.headers.get(
        "Authorization", ""
    ).strip()

    supplied_secret = ""

    if authorization:
        parts = authorization.split(None, 1)

        if len(parts) == 2 and parts[0].lower() == "bearer":
            supplied_secret = parts[1].strip()

    # Fallback header
    if not supplied_secret:
        supplied_secret = request.headers.get(
            "X-Cron-Secret", ""
        ).strip()

    if not supplied_secret:
        return False, "missing_header"

    try:
        valid = hmac.compare_digest(
            supplied_secret.encode("utf-8"),
            expected_secret.encode("utf-8")
        )
    except Exception:
        valid = False

    return valid, "valid" if valid else "invalid"


# =========================================================
# MONGODB LOCK
# =========================================================

def _acquire_cron_lock(lock_collection):
    lock_id = "personal_plan_reminders"
    lock_token = secrets.token_urlsafe(32)

    now_utc = _utc_now()

    lock_minutes = _env_int(
        "PLAN_CRON_LOCK_MINUTES",
        15,
        minimum=1
    )

    lease_until = now_utc + timedelta(
        minutes=lock_minutes
    )

    # Marka hore isku day lock hore oo dhacay
    lock_doc = lock_collection.find_one_and_update(
        {
            "_id": lock_id,
            "$or": [
                {"lease_until": {"$lte": now_utc}},
                {"lease_until": {"$exists": False}}
            ]
        },
        {
            "$set": {
                "token": lock_token,
                "locked_at": now_utc,
                "lease_until": lease_until
            }
        },
        return_document=ReturnDocument.AFTER
    )

    if lock_doc:
        return lock_token

    # Haddii lock uusan jirin, samee mid cusub
    try:
        lock_collection.insert_one({
            "_id": lock_id,
            "token": lock_token,
            "locked_at": now_utc,
            "lease_until": lease_until
        })

        return lock_token

    except DuplicateKeyError:
        # Cron kale ayaa lock qaatay
        return None


def _release_cron_lock(lock_collection, lock_token):
    if not lock_token:
        return

    try:
        lock_collection.delete_one({
            "_id": "personal_plan_reminders",
            "token": lock_token
        })
    except Exception:
        current_app.logger.exception(
            "Could not release personal plan cron lock."
        )


# =========================================================
# BLUEPRINT
# =========================================================

def create_plan_notifications_blueprint(mongo):

    bp = Blueprint(
        "plan_notifications",
        __name__,
        url_prefix="/plan/notifications"
    )

    def subscriptions():
        return mongo.db.push_subscriptions

    # -----------------------------------------------------
    # PUBLIC VAPID KEY
    # -----------------------------------------------------

    @bp.get("/public-key")
    @login_required
    def public_key():

        key = _vapid_public_key()

        if not key:
            return jsonify({
                "success": False,
                "error": "VAPID_PUBLIC_KEY lama dejin."
            }), 503

        return jsonify({
            "success": True,
            "publicKey": key
        }), 200

    # -----------------------------------------------------
    # SUBSCRIBE
    # -----------------------------------------------------

    @bp.post("/subscribe")
    @login_required
    def subscribe():

        _, owner_id = _user_ids(current_user)

        data = request.get_json(silent=True) or {}

        endpoint = str(
            data.get("endpoint") or ""
        ).strip()

        keys = data.get("keys") or {}

        p256dh = keys.get("p256dh")
        auth = keys.get("auth")

        if not endpoint or not p256dh or not auth:
            return jsonify({
                "success": False,
                "error": "Subscription data ma dhammaystirna."
            }), 400

        now = _now()

        subscriptions().update_one(
            {"endpoint": endpoint},
            {
                "$set": {
                    "user_id": owner_id,
                    "endpoint": endpoint,
                    "subscription": {
                        "endpoint": endpoint,
                        "keys": {
                            "p256dh": p256dh,
                            "auth": auth
                        }
                    },
                    "updated_at": now
                },
                "$setOnInsert": {
                    "created_at": now
                }
            },
            upsert=True
        )

        return jsonify({
            "success": True,
            "message": "Browser notifications waa la hawlgeliyey."
        }), 200

    # -----------------------------------------------------
    # UNSUBSCRIBE
    # -----------------------------------------------------

    @bp.post("/unsubscribe")
    @login_required
    def unsubscribe():

        values, _ = _user_ids(current_user)

        data = request.get_json(silent=True) or {}

        endpoint = str(
            data.get("endpoint") or ""
        ).strip()

        if endpoint:
            subscriptions().delete_one({
                "endpoint": endpoint,
                "user_id": {"$in": values}
            })

        return jsonify({
            "success": True,
            "message": "Browser notifications waa la damiyey."
        }), 200

    # -----------------------------------------------------
    # STATUS
    # -----------------------------------------------------

    @bp.get("/status")
    @login_required
    def status():

        values, _ = _user_ids(current_user)

        count = subscriptions().count_documents({
            "user_id": {"$in": values}
        })

        return jsonify({
            "success": True,
            "enabled": count > 0,
            "subscriptions": count,
            "supported": bool(_vapid_public_key())
        }), 200

    # -----------------------------------------------------
    # PROTECTED CRON
    # -----------------------------------------------------

    @bp.get("/cron")
    def cron_runner():

        authorized, reason = _cron_authorized()

        if not authorized:

            if reason == "missing":
                return jsonify({
                    "success": False,
                    "error": "Cron secret is not configured."
                }), 503

            current_app.logger.warning(
                "Unauthorized cron request. "
                "IP=%s Reason=%s",
                request.remote_addr,
                reason
            )

            return jsonify({
                "success": False,
                "error": "Unauthorized."
            }), 401

        lock_collection = mongo.db.job_locks

        lock_token = None

        try:
            lock_token = _acquire_cron_lock(
                lock_collection
            )

        except Exception:
            current_app.logger.exception(
                "Unable to acquire cron lock."
            )

            return jsonify({
                "success": False,
                "error": "Could not acquire job lock."
            }), 500

        if not lock_token:
            return jsonify({
                "success": True,
                "skipped": True,
                "message": "Reminder job hore ayuu u socdaa."
            }), 202

        app = current_app._get_current_object()

        try:
            result = send_due_plan_notifications(
                app,
                mongo
            )

            return jsonify({
                "success": True,
                "message": "Personal Plan reminders waa la hubiyey.",
                "processed_at": _now().isoformat(),
                "results": result
            }), 200

        except Exception:
            current_app.logger.exception(
                "Personal Plan Cron failed."
            )

            return jsonify({
                "success": False,
                "error": "Reminder execution failed."
            }), 500

        finally:
            _release_cron_lock(
                lock_collection,
                lock_token
            )

    return bp


# =========================================================
# EMAIL NOTIFICATION
# =========================================================

def send_plan_email(
    app,
    mail,
    owner,
    plan,
    deadline,
    reminder_kind,
    reminder_message
):

    recipient = _get_owner_email(owner)

    if not recipient:
        app.logger.warning(
            "Plan has no valid email. Plan=%s",
            plan.get("_id")
        )
        return False

    fullname = (
        owner.get("fullname")
        or owner.get("username")
        or "Maareeye User"
    )

    title = str(
        plan.get("title")
        or plan.get("name")
        or "Personal Plan"
    )

    category = str(
        plan.get("category")
        or plan.get("plan_type")
        or "Personal Plan"
    )

    description = str(
        plan.get("description")
        or "Ma jiro faahfaahin dheeraad ah."
    )

    plan_url = f"{_base_url(app)}/plan/"

    deadline_text = deadline.strftime(
        "%d %B %Y at %I:%M %p"
    )

    safe_name = html.escape(str(fullname))
    safe_title = html.escape(title)
    safe_category = html.escape(category)
    safe_description = html.escape(description)
    safe_message = html.escape(reminder_message)
    safe_deadline = html.escape(deadline_text)
    safe_url = html.escape(plan_url, quote=True)

    subject = f"Maareeye | {title} Reminder"

    text_body = f"""
Salaan {fullname},

{reminder_message}

Plan: {title}
Category: {category}
Deadline: {deadline_text}

{description}

Eeg qorshahaaga:
{plan_url}

Maareeye
"""

    html_body = f"""
<!DOCTYPE html>
<html>
<body style="
    margin:0;
    padding:24px;
    background:#f3f5f9;
    font-family:Arial,sans-serif;
    color:#172033;
">
<div style="
    max-width:560px;
    margin:auto;
    background:#ffffff;
    border-radius:14px;
    overflow:hidden;
">
    <div style="
        background:#06245f;
        padding:24px;
        color:white;
    ">
        <h2 style="margin:0;">Maareeye</h2>
        <p style="margin:8px 0 0;">
            Personal Plan Reminder
        </p>
    </div>

    <div style="padding:26px;">
        <p>Dear {safe_name},</p>

        <div style="
            padding:14px;
            background:#fff4e5;
            border-radius:8px;
            color:#8a4b08;
        ">
            <strong>{safe_message}</strong>
        </div>

        <h2>{safe_title}</h2>

        <p>
            <strong>Category:</strong>
            {safe_category}
        </p>

        <p>
            <strong>Deadline:</strong>
            {safe_deadline}
        </p>

        <p>{safe_description}</p>

        <a href="{safe_url}" style="
            display:inline-block;
            background:#32b73a;
            color:white;
            padding:12px 22px;
            border-radius:7px;
            text-decoration:none;
            font-weight:bold;
        ">
            Open Personal Plan
        </a>
    </div>

    <div style="
        padding:16px;
        text-align:center;
        color:#777;
        background:#f7f8fa;
    ">
        Maareeye Personal Plan Notifications
    </div>
</div>
</body>
</html>
"""

    message = Message(
        subject=subject,
        recipients=[recipient],
        body=text_body,
        html=html_body
    )

    mail.send(message)

    return True


# =========================================================
# WEB PUSH
# =========================================================

def send_plan_push(
    app,
    subscriptions,
    plan,
    reminder_kind,
    reminder_message,
    private_key,
    subject
):

    try:
        from pywebpush import webpush
    except ImportError:
        app.logger.error(
            "pywebpush package is not installed."
        )
        return 0

    raw_owner = plan.get("user_id")
    owner_values = _owner_values(raw_owner)

    if not owner_values:
        return 0

    owner_subscriptions = list(
        subscriptions.find({
            "user_id": {"$in": owner_values}
        })
    )

    if not owner_subscriptions:
        return 0

    title = str(
        plan.get("title")
        or plan.get("name")
        or "Personal Plan"
    )

    payload = json.dumps({
        "title": "Maareeye — Plan Reminder",
        "body": f"{reminder_message} {title}",
        "url": "/plan/",
        "tag": f"plan-{plan['_id']}-{reminder_kind}"
    }, ensure_ascii=False)

    delivered = 0

    for sub in owner_subscriptions:

        info = (
            sub.get("subscription")
            or {
                "endpoint": sub.get("endpoint"),
                "keys": sub.get("keys", {})
            }
        )

        if not info.get("endpoint"):
            continue

        try:
            webpush(
                subscription_info=info,
                data=payload,
                vapid_private_key=private_key,
                vapid_claims={"sub": subject}
            )

            delivered += 1

        except Exception as exc:

            status_code = getattr(
                getattr(exc, "response", None),
                "status_code",
                None
            )

            app.logger.warning(
                "Push failed. Status=%s Error=%s",
                status_code,
                exc
            )

            if status_code in (404, 410):
                subscriptions.delete_one({
                    "_id": sub["_id"]
                })

    return delivered


# =========================================================
# MAIN NOTIFICATION JOB
# =========================================================

def send_due_plan_notifications(app, mongo):

    """
    Hubi plans-ka users-ka oo dhan.

    Email iyo push waxaa loo diraa user-ka leh plan-ka.

    Returns:
        checked
        reminders_found
        email_sent
        email_failed
        push_sent
        push_failed
        skipped
    """

    with app.app_context():

        now = _now()

        plans_col = mongo.db.personal_plans
        subs_col = mongo.db.push_subscriptions
        logs_col = mongo.db.plan_notification_logs

        private_key = _vapid_private_key()
        public_key = _vapid_public_key()

        vapid_subject = _vapid_subject()

        mail = app.extensions.get("mail")

        if mail is None:
            app.logger.error(
                "Flask-Mail lama helin. Hubi mail.init_app(app)."
            )

        plans = plans_col.find({})

        result = {
            "checked": 0,
            "reminders_found": 0,
            "email_sent": 0,
            "email_failed": 0,
            "push_sent": 0,
            "push_failed": 0,
            "skipped": 0
        }

        for plan in plans:

            result["checked"] += 1

            try:

                # -----------------------------------------
                # STATUS
                # -----------------------------------------

                status = str(
                    plan.get("status") or "active"
                ).strip().lower()

                inactive_statuses = {
                    "completed",
                    "complete",
                    "cancelled",
                    "canceled",
                    "deleted",
                    "archived",
                    "inactive",
                    "void"
                }

                if status in inactive_statuses:
                    result["skipped"] += 1
                    continue

                # -----------------------------------------
                # DEADLINE
                # -----------------------------------------

                deadline = _deadline_for(plan)

                if not deadline:
                    result["skipped"] += 1
                    continue

                delta = (
                    deadline - now
                ).total_seconds()

                reminder_kind, reminder_message = (
                    _reminder_kind(
                        delta,
                        now,
                        deadline
                    )
                )

                if not reminder_kind:
                    result["skipped"] += 1
                    continue

                result["reminders_found"] += 1

                # -----------------------------------------
                # OWNER
                # -----------------------------------------

                raw_owner = plan.get("user_id")

                if raw_owner is None:
                    app.logger.warning(
                        "Plan has no user_id: %s",
                        plan.get("_id")
                    )
                    result["skipped"] += 1
                    continue

                plan_id = plan["_id"]

                log_base = (
                    f"{plan_id}:"
                    f"{deadline.isoformat()}:"
                    f"{reminder_kind}"
                )

                # -----------------------------------------
                # EMAIL
                # -----------------------------------------

                email_key = f"email:{log_base}"

                email_exists = logs_col.find_one(
                    {"key": email_key},
                    {"_id": 1}
                )

                if not email_exists:

                    if mail is None:
                        result["email_failed"] += 1

                    else:

                        owner = _get_plan_owner(
                            mongo,
                            raw_owner
                        )

                        if owner:

                            try:
                                sent = send_plan_email(
                                    app=app,
                                    mail=mail,
                                    owner=owner,
                                    plan=plan,
                                    deadline=deadline,
                                    reminder_kind=reminder_kind,
                                    reminder_message=reminder_message
                                )

                                if sent:

                                    logs_col.update_one(
                                        {"key": email_key},
                                        {
                                            "$setOnInsert": {
                                                "key": email_key,
                                                "channel": "email",
                                                "plan_id": plan_id,
                                                "user_id": raw_owner,
                                                "kind": reminder_kind,
                                                "deadline": deadline,
                                                "sent_at": now,
                                                "recipient": (
                                                    _get_owner_email(owner)
                                                )
                                            }
                                        },
                                        upsert=True
                                    )

                                    result["email_sent"] += 1

                                else:
                                    result["email_failed"] += 1

                            except Exception:
                                result["email_failed"] += 1

                                app.logger.exception(
                                    "Email failed. Plan=%s",
                                    plan_id
                                )

                        else:
                            app.logger.warning(
                                "Plan owner not found. Plan=%s",
                                plan_id
                            )
                            result["email_failed"] += 1

                # -----------------------------------------
                # PUSH
                # -----------------------------------------

                push_key = f"push:{log_base}"

                push_exists = logs_col.find_one(
                    {"key": push_key},
                    {"_id": 1}
                )

                if not push_exists and private_key and public_key:

                    try:
                        delivered = send_plan_push(
                            app=app,
                            subscriptions=subs_col,
                            plan=plan,
                            reminder_kind=reminder_kind,
                            reminder_message=reminder_message,
                            private_key=private_key,
                            subject=vapid_subject
                        )

                        if delivered > 0:

                            logs_col.update_one(
                                {"key": push_key},
                                {
                                    "$setOnInsert": {
                                        "key": push_key,
                                        "channel": "push",
                                        "plan_id": plan_id,
                                        "user_id": raw_owner,
                                        "kind": reminder_kind,
                                        "deadline": deadline,
                                        "sent_at": now,
                                        "delivered_count": delivered
                                    }
                                },
                                upsert=True
                            )

                            result["push_sent"] += delivered

                    except Exception:
                        result["push_failed"] += 1

                        app.logger.exception(
                            "Push failed. Plan=%s",
                            plan_id
                        )

            except Exception:

                result["skipped"] += 1

                app.logger.exception(
                    "Plan notification error. Plan=%s",
                    plan.get("_id")
                )

        app.logger.info(
            "Personal Plan job finished: %s",
            json.dumps(result)
        )

        return result

