"""
Maareye SQLAlchemy models for PostgreSQL / Neon.

This replaces the former MongoDB document-wrapper classes.
All records are now persisted through Flask-SQLAlchemy.

IMPORTANT:
- User IDs are PostgreSQL integer primary keys.
- Related user_id columns are integer foreign keys.
- Existing MongoDB ObjectId values must be mapped to new integer IDs
  during a data migration; do not cast ObjectIds to integers.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import enum
from zoneinfo import ZoneInfo

from flask_login import UserMixin
from sqlalchemy import (
    Boolean,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import validates

from app.extensions import db


# ---------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------

def utcnow():
    return datetime.now(timezone.utc)


def _parse_datetime(value):
    """Accept datetime objects and common date/datetime strings."""
    if value is None or value == "":
        return None

    if isinstance(value, datetime):
        return value

    if hasattr(value, "to_pydatetime"):
        return value.to_pydatetime()

    if isinstance(value, str):
        value = value.strip()
        for fmt in (
            "%Y-%m-%dT%H:%M:%S.%f",
            "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%dT%H:%M",
            "%Y-%m-%d",
            "%d/%m/%Y",
            "%m/%d/%Y",
            "%B %d, %Y",
        ):
            try:
                parsed = datetime.strptime(value, fmt)
                return parsed.replace(tzinfo=timezone.utc)
            except ValueError:
                continue

    return value


def _decimal(value, default="0"):
    if value is None or value == "":
        value = default
    try:
        return Decimal(str(value))
    except Exception:
        return Decimal(default)


def _data_value(data, key, default=None):
    """Read a value from dict-like Mongo documents or ordinary kwargs."""
    if data is None:
        return default
    if isinstance(data, dict):
        return data.get(key, default)
    return getattr(data, key, default)


# ---------------------------------------------------------------------
# User roles
# ---------------------------------------------------------------------

class UserRole(enum.Enum):
    superadmin = "superadmin"
    admin = "admin"
    user = "user"


# ---------------------------------------------------------------------
# User
# ---------------------------------------------------------------------

class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(Integer, primary_key=True)

    username = db.Column(String(80), nullable=False, unique=True, index=True)
    fullname = db.Column(String(160))
    email = db.Column(String(255), unique=True, index=True)
    password = db.Column(String(255), nullable=False)

    role = db.Column(String(40), nullable=False, default="user", index=True)
    # Kept as a string for compatibility until role records are migrated.
    role_id = db.Column(String(100))

    phone = db.Column(String(40))
    country = db.Column(String(100))
    city = db.Column(String(100))
    state = db.Column(String(100))
    address = db.Column(Text)
    bio = db.Column(Text)
    photo = db.Column(String(500))
    gender = db.Column(String(30))
    photo_visibility = db.Column(String(30), nullable=False, default="everyone")

    status = db.Column(Boolean, nullable=False, default=True, index=True)

    device = db.Column(String(255))
    browser = db.Column(String(255))
    platform = db.Column(String(255))
    device_name = db.Column(String(255))
    interface_name = db.Column(String(255))

    is_verified = db.Column(Boolean, nullable=False, default=False)
    auth_status = db.Column(String(30), nullable=False, default="logout")
    session_token = db.Column(String(512), index=True)
    login_time = db.Column(DateTime(timezone=True))
    last_seen = db.Column(DateTime(timezone=True))

    phone_verified = db.Column(Boolean, nullable=False, default=False)
    two_factor_enabled = db.Column(Boolean, nullable=False, default=False)
    two_factor_code = db.Column(String(20))
    two_factor_expires_at = db.Column(DateTime(timezone=True))

    last_login_ip = db.Column(String(64))
    remember_token = db.Column(String(512))
    failed_login_attempts = db.Column(Integer, nullable=False, default=0)

    auth_provider = db.Column(String(40), nullable=False, default="local")
    last_active = db.Column(DateTime(timezone=True))

    facebook = db.Column(String(500))
    twitter = db.Column(String(500))
    google = db.Column(String(500))
    whatsapp = db.Column(String(100))
    instagram = db.Column(String(500))
    github = db.Column(String(500))
    github_id = db.Column(String(100), index=True)

    # Formerly embedded Mongo arrays. JSON keeps their current shape while
    # allowing gradual normalization into separate relational tables.
    user_logs = db.Column(db.JSON, nullable=False, default=list)
    user_permissions = db.Column(db.JSON, nullable=False, default=list)
    patient_appointments = db.Column(db.JSON, nullable=False, default=list)
    doctor_appointments = db.Column(db.JSON, nullable=False, default=list)

    created_at = db.Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    sessions = db.relationship(
        "Session",
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    personal_timeline = db.relationship(
        "PersonalTimeline",
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    yearly_rates = db.relationship(
        "YearlyRate",
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    categories = db.relationship(
        "Category",
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    accounts = db.relationship(
        "Account",
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    transactions = db.relationship(
        "Transaction",
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    savings = db.relationship(
        "Saving",
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    gym_profile = db.relationship(
        "GymProfile",
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    def __init__(self, data=None, **kwargs):
        values = {}
        if isinstance(data, dict):
            values.update(data)
        elif data is not None:
            # Permit construction from a SQLAlchemy row-like object.
            for field in self.__table__.columns.keys():
                if hasattr(data, field):
                    values[field] = getattr(data, field)

        values.update(kwargs)

        # Accept the old Mongo key only for import/compatibility.
        values.pop("_id", None)

        for key, value in values.items():
            if key in self.__table__.columns:
                setattr(self, key, value)

        self.role = self.role or "user"
        self.photo_visibility = self.photo_visibility or "everyone"
        self.status = True if self.status is None else self.status
        self.auth_provider = self.auth_provider or "local"
        self.auth_status = self.auth_status or "logout"
        self.user_logs = self.user_logs or []
        self.user_permissions = self.user_permissions or []
        self.patient_appointments = self.patient_appointments or []
        self.doctor_appointments = self.doctor_appointments or []

    @property
    def _id(self):
        """Legacy attribute alias; value is now a PostgreSQL integer ID."""
        return self.id

    def get_id(self):
        return str(self.id) if self.id is not None else None

    @property
    def is_active(self):
        return bool(self.status)

    @property
    def permissions(self):
        permissions = self.user_permissions or []
        return [
            item.get("permission")
            for item in permissions
            if isinstance(item, dict) and item.get("permission")
        ]

    @property
    def data(self):
        """Compatibility accessor for older templates/helpers."""
        return self.to_dict()

    def to_dict(self):
        return {
            "id": self.id,
            "_id": self.id,
            "username": self.username,
            "fullname": self.fullname,
            "email": self.email,
            "password": self.password,
            "role": self.role,
            "role_id": self.role_id,
            "phone": self.phone,
            "country": self.country,
            "city": self.city,
            "state": self.state,
            "address": self.address,
            "bio": self.bio,
            "photo": self.photo,
            "gender": self.gender,
            "photo_visibility": self.photo_visibility,
            "status": self.status,
            "device": self.device,
            "browser": self.browser,
            "platform": self.platform,
            "device_name": self.device_name,
            "interface_name": self.interface_name,
            "is_verified": self.is_verified,
            "auth_status": self.auth_status,
            "session_token": self.session_token,
            "login_time": self.login_time,
            "last_seen": self.last_seen,
            "phone_verified": self.phone_verified,
            "two_factor_enabled": self.two_factor_enabled,
            "two_factor_code": self.two_factor_code,
            "two_factor_expires_at": self.two_factor_expires_at,
            "last_login_ip": self.last_login_ip,
            "remember_token": self.remember_token,
            "failed_login_attempts": self.failed_login_attempts,
            "auth_provider": self.auth_provider,
            "last_active": self.last_active,
            "facebook": self.facebook,
            "twitter": self.twitter,
            "google": self.google,
            "whatsapp": self.whatsapp,
            "instagram": self.instagram,
            "github": self.github,
            "github_id": self.github_id,
            "user_logs": self.user_logs or [],
            "user_permissions": self.user_permissions or [],
            "patient_appointments": self.patient_appointments or [],
            "doctor_appointments": self.doctor_appointments or [],
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    def __repr__(self):
        return f"<User {self.username}>"


# ---------------------------------------------------------------------
# Personal timeline
# ---------------------------------------------------------------------

class PersonalTimeline(db.Model):
    __tablename__ = "personal_timeline"

    CATEGORIES = {
        "relationship", "life_event", "family",
        "personal", "important_date", "other",
    }

    EVENT_TYPES = {
        "relationship_period", "relationship_started",
        "relationship_ended", "relationship_gap",
        "heartbroken", "recontact", "relationship_stopped",
        "birth", "visit", "travel", "loss", "achievement",
        "important_date", "personal", "family", "other",
    }

    STATUSES = {"active", "ongoing", "ended", "cancelled"}

    id = db.Column(Integer, primary_key=True)
    user_id = db.Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)

    title = db.Column(String(200), nullable=False)
    category = db.Column(String(40), nullable=False, default="personal")
    event_type = db.Column(String(60), nullable=False, default="other")
    reaction = db.Column(String(100))
    start_date = db.Column(DateTime(timezone=True))
    end_date = db.Column(DateTime(timezone=True))
    status = db.Column(String(30), nullable=False, default="ongoing", index=True)
    description = db.Column(Text, nullable=False, default="")
    notes = db.Column(Text, nullable=False, default="")
    created_at = db.Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    user = db.relationship("User", back_populates="personal_timeline")

    def __init__(self, data=None, **kwargs):
        values = dict(data or {}) if isinstance(data, dict) else {}
        values.update(kwargs)
        values.pop("_id", None)
        for key in (
            "user_id", "title", "category", "event_type", "reaction",
            "start_date", "end_date", "status", "description", "notes",
            "created_at", "updated_at",
        ):
            if key in values:
                setattr(self, key, values[key])

        self.start_date = _parse_datetime(self.start_date)
        self.end_date = _parse_datetime(self.end_date)
        self.category = self.category or "personal"
        self.event_type = self.event_type or "other"
        self.status = self.status or "ongoing"
        self.description = self.description or ""
        self.notes = self.notes or ""

    @property
    def _id(self):
        return self.id

    def validate(self):
        errors = []
        if not self.user_id:
            errors.append("user_id is required.")
        if not self.title:
            errors.append("title is required.")
        if self.category not in self.CATEGORIES:
            errors.append(f"Invalid category: {self.category}")
        if self.event_type not in self.EVENT_TYPES:
            errors.append(f"Invalid event_type: {self.event_type}")
        if self.status not in self.STATUSES:
            errors.append(f"Invalid status: {self.status}")
        if self.start_date and self.end_date and self.end_date < self.start_date:
            errors.append("end_date cannot be before start_date.")
        return errors

    def to_dict(self):
        return {
            "id": self.id,
            "_id": self.id,
            "user_id": self.user_id,
            "title": self.title,
            "category": self.category,
            "event_type": self.event_type,
            "reaction": self.reaction,
            "start_date": self.start_date,
            "end_date": self.end_date,
            "status": self.status,
            "description": self.description,
            "notes": self.notes,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data):
        return cls(data) if data else None

    def touch(self):
        self.updated_at = utcnow()

    def duration_days(self, today=None):
        if not self.start_date:
            return 0
        end = self.end_date or today or utcnow()
        return max(0, (end.date() - self.start_date.date()).days)


# ---------------------------------------------------------------------
# Yearly financial summary
# ---------------------------------------------------------------------

class YearlyRate(db.Model):
    __tablename__ = "yearly_rates"

    id = db.Column(Integer, primary_key=True)
    user_id = db.Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)

    title = db.Column(String(255))
    year_label = db.Column(String(50), index=True)
    start_day = db.Column(String(20))
    start_date = db.Column(DateTime(timezone=True))
    end_day = db.Column(String(20))
    end_date = db.Column(DateTime(timezone=True))

    total_gained = db.Column(Numeric(18, 2), nullable=False, default=0)
    total_send = db.Column(Numeric(18, 2), nullable=False, default=0)
    personal_exp = db.Column(Numeric(18, 2), nullable=False, default=0)
    total_free = db.Column(Numeric(18, 2), nullable=False, default=0)
    total_transport = db.Column(Numeric(18, 2), nullable=False, default=0)
    personal_use = db.Column(Numeric(18, 2), nullable=False, default=0)
    total_mb = db.Column(Numeric(18, 2), nullable=False, default=0)
    total_currence = db.Column(Numeric(18, 2), nullable=False, default=0)
    total_rest = db.Column(Numeric(18, 2), nullable=False, default=0)

    space_between = db.Column(String(120), default="1 Year, 0 Months and 0 Days")
    status = db.Column(String(30), nullable=False, default="closed")
    created_at = db.Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    user = db.relationship("User", back_populates="yearly_rates")

    def __init__(self, data=None, **kwargs):
        values = dict(data or {}) if isinstance(data, dict) else {}
        values.update(kwargs)
        values.pop("_id", None)
        for key in (
            "user_id", "title", "year_label", "start_day", "start_date",
            "end_day", "end_date", "total_gained", "total_send",
            "personal_exp", "total_free", "total_transport", "personal_use",
            "total_mb", "total_currence", "total_rest", "space_between",
            "status", "created_at", "updated_at",
        ):
            if key in values:
                setattr(self, key, values[key])

        for key in (
            "start_date", "end_date", "created_at", "updated_at"
        ):
            setattr(self, key, _parse_datetime(getattr(self, key, None)))

        for key in (
            "total_gained", "total_send", "personal_exp", "total_free",
            "total_transport", "personal_use", "total_mb",
            "total_currence", "total_rest",
        ):
            setattr(self, key, _decimal(getattr(self, key, 0)))

        self.space_between = self.space_between or "1 Year, 0 Months and 0 Days"
        self.status = self.status or "closed"

    @property
    def _id(self):
        return self.id

    def add_yearly_rate(
        self, user_id, title, year_label, start_day, start_date,
        end_day, end_date, total_gained, total_send, personal_exp,
        total_free, total_transport, personal_use, total_mb,
        total_currence, total_rest,
        space_between="1 Year, 0 Months and 0 Days",
    ):
        self.user_id = int(user_id)
        self.title = title
        self.year_label = year_label
        self.start_day = start_day
        self.start_date = _parse_datetime(start_date)
        self.end_day = end_day
        self.end_date = _parse_datetime(end_date)
        for key, value in {
            "total_gained": total_gained,
            "total_send": total_send,
            "personal_exp": personal_exp,
            "total_free": total_free,
            "total_transport": total_transport,
            "personal_use": personal_use,
            "total_mb": total_mb,
            "total_currence": total_currence,
            "total_rest": total_rest,
        }.items():
            setattr(self, key, _decimal(value))
        self.space_between = space_between
        self.status = "closed"
        self.created_at = self.updated_at = utcnow()
        return self.to_dict()

    def to_dict(self):
        return {
            "id": self.id, "_id": self.id, "user_id": self.user_id,
            "title": self.title, "year_label": self.year_label,
            "start_day": self.start_day, "start_date": self.start_date,
            "end_day": self.end_day, "end_date": self.end_date,
            "total_gained": self.total_gained, "total_send": self.total_send,
            "personal_exp": self.personal_exp, "total_free": self.total_free,
            "total_transport": self.total_transport, "personal_use": self.personal_use,
            "total_mb": self.total_mb, "total_currence": self.total_currence,
            "total_rest": self.total_rest, "space_between": self.space_between,
            "status": self.status, "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data):
        return cls(data) if data else None


# ---------------------------------------------------------------------
# Categories
# ---------------------------------------------------------------------

class Category(db.Model):
    __tablename__ = "categories"
    __table_args__ = (
        Index("ix_categories_user_type", "user_id", "type"),
    )

    id = db.Column(Integer, primary_key=True)
    user_id = db.Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = db.Column(String(120), nullable=False)
    slug = db.Column(String(140), index=True)
    items = db.Column(db.JSON, nullable=False, default=list)
    type = db.Column(String(30), nullable=False, default="expense")
    status = db.Column(Boolean, nullable=False, default=True)
    expires_at = db.Column(DateTime(timezone=True))
    created_at = db.Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    user = db.relationship("User", back_populates="categories")

    def __init__(self, data=None, **kwargs):
        values = dict(data or {}) if isinstance(data, dict) else {}
        values.update(kwargs)
        values.pop("_id", None)
        for key in (
            "user_id", "name", "slug", "items", "type", "status",
            "expires_at", "created_at", "updated_at",
        ):
            if key in values:
                setattr(self, key, values[key])
        self.items = list(self.items or [])
        self.type = self.type or "expense"
        self.status = True if self.status is None else self.status

    @property
    def _id(self):
        return self.id

    def add_item(self, item_name):
        if item_name and item_name not in (self.items or []):
            self.items = list(self.items or []) + [item_name]

    def to_dict(self):
        return {
            "id": self.id, "_id": self.id, "user_id": self.user_id,
            "name": self.name, "slug": self.slug, "items": self.items or [],
            "type": self.type, "status": self.status,
            "created_at": self.created_at, "updated_at": self.updated_at,
            "expires_at": self.expires_at,
        }


# ---------------------------------------------------------------------
# Accounts / wallets
# ---------------------------------------------------------------------

class Account(db.Model):
    __tablename__ = "accounts"
    __table_args__ = (
        UniqueConstraint("user_id", "name", "currency", name="uq_account_user_name_currency"),
    )

    id = db.Column(Integer, primary_key=True)
    user_id = db.Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = db.Column(String(120), nullable=False)
    type = db.Column(String(30), nullable=False, default="cash")
    balance = db.Column(Numeric(18, 2), nullable=False, default=0)
    currency = db.Column(String(10), nullable=False, default="USD")
    status = db.Column(Boolean, nullable=False, default=True)
    created_at = db.Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    user = db.relationship("User", back_populates="accounts")
    transactions = db.relationship("Transaction", back_populates="account")
    savings = db.relationship("Saving", back_populates="account")

    def __init__(self, data=None, **kwargs):
        values = dict(data or {}) if isinstance(data, dict) else {}
        values.update(kwargs)
        values.pop("_id", None)
        for key in ("user_id", "name", "type", "balance", "currency", "status", "created_at", "updated_at"):
            if key in values:
                setattr(self, key, values[key])
        if self.balance is not None:
            self.balance = _decimal(self.balance)
        self.type = self.type or "cash"
        self.currency = self.currency or "USD"
        self.status = True if self.status is None else self.status

    @property
    def _id(self):
        return self.id

    def add(self, user_id, name, account_type="cash", balance=0, currency="USD", status=True):
        self.user_id = int(user_id)
        self.name = name
        self.type = account_type
        self.balance = _decimal(balance)
        self.currency = currency
        self.status = status
        self.created_at = self.updated_at = utcnow()
        return self.to_dict()

    def update_balance(self, amount, operation="add"):
        amount = _decimal(amount)
        current = _decimal(self.balance)
        if operation == "add":
            self.balance = current + amount
        elif operation == "subtract":
            self.balance = current - amount
        else:
            raise ValueError("operation must be 'add' or 'subtract'")
        self.updated_at = utcnow()
        return self.balance

    def to_dict(self):
        return {
            "id": self.id, "_id": self.id, "user_id": self.user_id,
            "name": self.name, "type": self.type, "balance": self.balance,
            "currency": self.currency, "status": self.status,
            "created_at": self.created_at, "updated_at": self.updated_at,
        }


# ---------------------------------------------------------------------
# Transactions
# ---------------------------------------------------------------------

class Transaction(db.Model):
    __tablename__ = "transactions"
    __table_args__ = (
        Index("ix_transactions_user_date", "user_id", "date"),
        Index("ix_transactions_user_type", "user_id", "transaction_type"),
    )

    id = db.Column(Integer, primary_key=True)
    user_id = db.Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    account_id = db.Column(Integer, ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True, index=True)
    transaction_type = db.Column(String(30), nullable=False, index=True)
    category = db.Column(String(120))
    item = db.Column(String(120))
    amount = db.Column(Numeric(18, 2), nullable=False, default=0)
    description = db.Column(Text)
    note = db.Column(Text)
    reference_no = db.Column(String(120), index=True)
    date = db.Column(DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    status = db.Column(Boolean, nullable=False, default=True)
    created_at = db.Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    user = db.relationship("User", back_populates="transactions")
    account = db.relationship("Account", back_populates="transactions")

    def __init__(self, data=None, **kwargs):
        values = dict(data or {}) if isinstance(data, dict) else {}
        values.update(kwargs)
        values.pop("_id", None)
        for key in (
            "user_id", "account_id", "transaction_type", "category", "item",
            "amount", "description", "note", "reference_no", "date", "status",
            "created_at", "updated_at",
        ):
            if key in values:
                setattr(self, key, values[key])
        if self.amount is not None:
            self.amount = _decimal(self.amount)
        self.date = _parse_datetime(self.date) or utcnow()
        self.status = True if self.status is None else self.status

    @property
    def _id(self):
        return self.id

    def add(
        self, user_id, account_id, transaction_type, category, item, amount,
        description="", note="", date=None, status=True, reference_no=None,
    ):
        self.user_id = int(user_id)
        self.account_id = int(account_id) if account_id not in (None, "") else None
        self.transaction_type = transaction_type
        self.category = category
        self.item = item
        self.amount = _decimal(amount)
        self.description = description
        self.note = note
        self.reference_no = reference_no
        self.date = _parse_datetime(date) or utcnow()
        self.status = status
        self.created_at = self.updated_at = utcnow()
        return self.to_dict()

    def to_dict(self):
        return {
            "id": self.id, "_id": self.id, "user_id": self.user_id,
            "account_id": self.account_id, "transaction_type": self.transaction_type,
            "category": self.category, "item": self.item, "amount": self.amount,
            "description": self.description, "note": self.note,
            "reference_no": self.reference_no, "date": self.date,
            "status": self.status, "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


# ---------------------------------------------------------------------
# Savings goals
# ---------------------------------------------------------------------

class Saving(db.Model):
    __tablename__ = "savings"

    id = db.Column(Integer, primary_key=True)
    user_id = db.Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    title = db.Column(String(180), nullable=False)
    description = db.Column(Text, nullable=False, default="")
    target_amount = db.Column(Numeric(18, 2), nullable=False, default=0)
    current_balance = db.Column(Numeric(18, 2), nullable=False, default=0)
    account_id = db.Column(Integer, ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True, index=True)
    start_date = db.Column(DateTime(timezone=True))
    maturity_date = db.Column(DateTime(timezone=True))
    status = db.Column(String(30), nullable=False, default="active", index=True)
    created_at = db.Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    user = db.relationship("User", back_populates="savings")
    account = db.relationship("Account", back_populates="savings")
    saving_transactions = db.relationship(
        "SavingTransaction",
        back_populates="saving",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    def __init__(self, data=None, **kwargs):
        values = dict(data or {}) if isinstance(data, dict) else {}
        values.update(kwargs)
        values.pop("_id", None)
        for key in (
            "user_id", "title", "description", "target_amount",
            "current_balance", "account_id", "start_date", "maturity_date",
            "status", "created_at", "updated_at",
        ):
            if key in values:
                setattr(self, key, values[key])
        self.target_amount = _decimal(self.target_amount)
        self.current_balance = _decimal(self.current_balance)
        self.start_date = _parse_datetime(self.start_date)
        self.maturity_date = _parse_datetime(self.maturity_date)
        self.description = self.description or ""
        self.status = self.status or "active"

    @property
    def _id(self):
        return self.id

    def add(
        self, user_id, title, target_amount, account_id, start_date=None,
        maturity_date=None, description="", status="active",
    ):
        self.user_id = int(user_id)
        self.title = title
        self.description = description or ""
        self.target_amount = _decimal(target_amount)
        self.current_balance = Decimal("0")
        self.account_id = int(account_id) if account_id not in (None, "") else None
        self.start_date = _parse_datetime(start_date) or utcnow()
        self.maturity_date = _parse_datetime(maturity_date)
        self.status = status
        self.created_at = self.updated_at = utcnow()
        return self.to_dict()

    def to_dict(self):
        return {
            "id": self.id, "_id": self.id, "user_id": self.user_id,
            "title": self.title, "description": self.description,
            "target_amount": self.target_amount,
            "current_balance": self.current_balance,
            "account_id": self.account_id, "start_date": self.start_date,
            "maturity_date": self.maturity_date, "status": self.status,
            "created_at": self.created_at, "updated_at": self.updated_at,
        }


# ---------------------------------------------------------------------
# Savings transactions
# ---------------------------------------------------------------------

class SavingTransaction(db.Model):
    __tablename__ = "saving_transactions"
    __table_args__ = (
        Index("ix_saving_transactions_user_date", "user_id", "date"),
    )

    id = db.Column(Integer, primary_key=True)
    user_id = db.Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    saving_id = db.Column(Integer, ForeignKey("savings.id", ondelete="CASCADE"), nullable=False, index=True)
    account_id = db.Column(Integer, ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True, index=True)
    transaction_type = db.Column(String(30), nullable=False)  # deposit / withdrawal
    amount = db.Column(Numeric(18, 2), nullable=False, default=0)
    description = db.Column(Text, nullable=False, default="")
    note = db.Column(Text, nullable=False, default="")
    date = db.Column(DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    status = db.Column(Boolean, nullable=False, default=True)
    reference_no = db.Column(String(120), index=True)
    created_at = db.Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    saving = db.relationship("Saving", back_populates="saving_transactions")

    def __init__(self, data=None, **kwargs):
        values = dict(data or {}) if isinstance(data, dict) else {}
        values.update(kwargs)
        values.pop("_id", None)
        for key in (
            "user_id", "saving_id", "account_id", "transaction_type",
            "amount", "description", "note", "date", "status",
            "reference_no", "created_at", "updated_at",
        ):
            if key in values:
                setattr(self, key, values[key])
        self.amount = _decimal(self.amount)
        self.date = _parse_datetime(self.date) or utcnow()
        self.description = self.description or ""
        self.note = self.note or ""
        self.status = True if self.status is None else self.status

    @property
    def _id(self):
        return self.id

    def add(
        self, user_id, saving_id, account_id, transaction_type, amount,
        description="", note="", date=None, status=True, reference_no=None,
    ):
        self.user_id = int(user_id)
        self.saving_id = int(saving_id)
        self.account_id = int(account_id) if account_id not in (None, "") else None
        self.transaction_type = transaction_type
        self.amount = _decimal(amount)
        self.description = description or ""
        self.note = note or ""
        self.date = _parse_datetime(date) or utcnow()
        self.status = status
        self.reference_no = reference_no
        self.created_at = self.updated_at = utcnow()
        return self.to_dict()

    def to_dict(self):
        return {
            "id": self.id, "_id": self.id, "user_id": self.user_id,
            "saving_id": self.saving_id, "account_id": self.account_id,
            "transaction_type": self.transaction_type, "amount": self.amount,
            "description": self.description, "note": self.note,
            "reference_no": self.reference_no, "date": self.date,
            "status": self.status, "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

PLAN_TZ = ZoneInfo("Africa/Mogadishu")

class PersonalPlan(db.Model):
    __tablename__ = "personal_plans"

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    title = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text, nullable=True)

    plan_date = db.Column(db.Date, nullable=False, index=True)
    due_date = db.Column(db.Date, nullable=True)

    start_time = db.Column(db.Time, nullable=True)
    end_time = db.Column(db.Time, nullable=True)

    category = db.Column(
        db.String(50),
        nullable=False,
        default="Personal"
    )

    priority = db.Column(
        db.String(20),
        nullable=False,
        default="medium",
        index=True
    )

    status = db.Column(
        db.String(20),
        nullable=False,
        default="pending",
        index=True
    )

    progress = db.Column(
        db.Integer,
        nullable=False,
        default=0
    )

    notes = db.Column(db.Text, nullable=True)

    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(PLAN_TZ)
    )

    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(PLAN_TZ),
        onupdate=lambda: datetime.now(PLAN_TZ)
    )

    completed_at = db.Column(
        db.DateTime(timezone=True),
        nullable=True
    )

    __table_args__ = (
        db.Index(
            "ix_personal_plans_user_date",
            "user_id",
            "plan_date"
        ),
    )

    def __repr__(self):
        return f"<PersonalPlan {self.id}: {self.title}>"


# ---------------------------------------------------------------------
# User sessions
# ---------------------------------------------------------------------

class Session(db.Model):
    __tablename__ = "user_sessions"

    id = db.Column(Integer, primary_key=True)
    user_id = db.Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    session_token = db.Column(String(512), nullable=False, unique=True, index=True)
    ip = db.Column(String(64))
    device = db.Column(String(255))
    created_at = db.Column(DateTime(timezone=True), nullable=False, default=utcnow)
    expires_at = db.Column(DateTime(timezone=True), nullable=False, default=lambda: utcnow() + timedelta(days=7))

    user = db.relationship("User", back_populates="sessions")

    def __init__(self, data=None, **kwargs):
        values = dict(data or {}) if isinstance(data, dict) else {}
        values.update(kwargs)
        values.pop("_id", None)
        for key in ("user_id", "session_token", "ip", "device", "created_at", "expires_at"):
            if key in values:
                setattr(self, key, values[key])
        self.created_at = _parse_datetime(self.created_at) or utcnow()
        self.expires_at = _parse_datetime(self.expires_at) or (utcnow() + timedelta(days=7))

    @property
    def _id(self):
        return self.id

    def is_expired(self):
        expires = self.expires_at
        now = utcnow()
        if expires and expires.tzinfo is None:
            now = now.replace(tzinfo=None)
        return bool(expires and now > expires)

    def is_active(self):
        return not self.is_expired()

    def to_dict(self):
        return {
            "id": self.id, "_id": self.id, "user_id": self.user_id,
            "session_token": self.session_token, "ip": self.ip,
            "device": self.device, "created_at": self.created_at,
            "expires_at": self.expires_at,
        }

    def __repr__(self):
        return f"<Session {self.session_token}>"


# ---------------------------------------------------------------------
# Gym profile
# ---------------------------------------------------------------------

class GymProfile(db.Model):
    __tablename__ = "gym_profiles"

    id = db.Column(Integer, primary_key=True)
    user_id = db.Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    type = db.Column(String(40), nullable=False, default="gym_profile")
    height_cm = db.Column(Numeric(8, 2), nullable=False, default=0)
    start_weight = db.Column(Numeric(8, 2), nullable=False, default=0)
    goal_weight = db.Column(Numeric(8, 2), nullable=False, default=0)
    birth_year = db.Column(Integer, nullable=False, default=0)
    gender = db.Column(String(30), nullable=False, default="Male")
    activity_level = db.Column(String(40), nullable=False, default="Low")
    created_at = db.Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    user = db.relationship("User", back_populates="gym_profile")

    def __init__(self, data=None, **kwargs):
        values = dict(data or {}) if isinstance(data, dict) else {}
        values.update(kwargs)
        values.pop("_id", None)
        for key in (
            "user_id", "type", "height_cm", "start_weight", "goal_weight",
            "birth_year", "gender", "activity_level", "created_at", "updated_at",
        ):
            if key in values:
                setattr(self, key, values[key])
        self.type = self.type or "gym_profile"
        self.height_cm = _decimal(self.height_cm)
        self.start_weight = _decimal(self.start_weight)
        self.birth_year = int(self.birth_year or 0)
        self.gender = self.gender or "Male"
        self.activity_level = self.activity_level or "Low"
        self.goal_weight = _decimal(self.calculate_goal_weight())

    @property
    def _id(self):
        return self.id

    @property
    def age(self):
        return self.calculate_age()

    @property
    def bmi(self):
        return self.calculate_bmi()

    @property
    def bmi_status(self):
        return self.get_bmi_status()

    @property
    def healthy_min(self):
        return self.healthy_range()["min"]

    @property
    def healthy_max(self):
        return self.healthy_range()["max"]

    def calculate_age(self):
        if not self.birth_year or self.birth_year <= 0:
            return 0
        return datetime.now(timezone.utc).year - self.birth_year

    def calculate_bmi(self):
        height = float(self.height_cm or 0) / 100
        weight = float(self.start_weight or 0)
        if height <= 0 or weight <= 0:
            return 0
        return round(weight / (height ** 2), 2)

    def get_bmi_status(self):
        bmi = self.calculate_bmi()
        if bmi == 0:
            return "Unknown"
        if bmi < 18.5:
            return "Under Weight"
        if bmi < 25:
            return "Normal Weight"
        if bmi < 30:
            return "Over Weight"
        return "Obese"

    def healthy_range(self):
        height = float(self.height_cm or 0) / 100
        if height <= 0:
            return {"min": 0, "max": 0}
        return {
            "min": round(18.5 * (height ** 2), 1),
            "max": round(24.9 * (height ** 2), 1),
        }

    def calculate_goal_weight(self):
        healthy = self.healthy_range()
        if not healthy["min"] or not healthy["max"]:
            return 0
        return round((healthy["min"] + healthy["max"]) / 2, 1)

    def to_dict(self):
        return {
            "id": self.id, "_id": self.id, "user_id": self.user_id,
            "type": self.type, "height_cm": float(self.height_cm or 0),
            "start_weight": float(self.start_weight or 0),
            "goal_weight": self.calculate_goal_weight(),
            "birth_year": self.birth_year, "age": self.calculate_age(),
            "gender": self.gender, "activity_level": self.activity_level,
            "bmi": self.calculate_bmi(), "bmi_status": self.get_bmi_status(),
            "healthy_min": self.healthy_range()["min"],
            "healthy_max": self.healthy_range()["max"],
            "created_at": self.created_at or utcnow(),
            "updated_at": self.updated_at or utcnow(),
        }
