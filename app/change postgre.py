import base64
import calendar
from collections import defaultdict
import datetime
from decimal import Decimal, InvalidOperation
import enum
from http.client import HTTPException
import io
import json
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from dateutil import relativedelta
from flask_mail import Message   # ✅ CORRECT
from openpyxl import Workbook, load_workbook

import math
import os
import random
import re
import secrets
import traceback
import uuid
from pymongo import ReturnDocument
from pymongo.errors import PyMongoError
import pytz
from bson import Decimal128, ObjectId
import cloudinary
from flask import Blueprint, abort, current_app, flash, jsonify, make_response, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename
from app import ALLOWED_EXTENSIONS, EAT, google, now_eat
from app.extensions import mongo, mail
from datetime import date, datetime, timedelta, timezone
from xhtml2pdf import pisa
from flask import Response
import dns.resolver  # Ku dar kor faylkaaga
from flask import send_file

from app.modal import Account, Category, PersonalTimeline, Saving, SavingTransaction, Transaction, User, UserRole, YearlyRate


bp = Blueprint('main', __name__)

#------------------------------------------
#---- Function: 1 | Func Allowed Files  ---
#------------------------------------------
def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

 
def create_guest_session(mongo):
    if not session.get("guest_token"):

        token = secrets.token_hex(24)

        session["guest_token"] = token

        mongo.db.sessions.insert_one({
            "session_token": token,
            "user_id": None,   # guest
            "ip": request.remote_addr,
            "device": request.user_agent.string,
            "created_at": datetime.utcnow(),
            "expires_at": None,
            "routes": []   # store visited pages
        })



# ============================================================
# USER SESSIONS COLLECTION
# ============================================================

def user_sessions_collection():
    return mongo.db.user_sessions



# ============================================================
# CREATE USER SESSION
# ============================================================

def create_user_session(
    user_id,
    session_token,
    ip_address=None,
    user_agent=None,
    device=None,
    browser=None,
    platform=None,
    payload=None
):

    now = datetime.now(timezone.utc)

    session_id = str(uuid.uuid4())

    document = {
        "id": session_id,

        # User reference
        "user_id": str(user_id),

        # Session
        "session_token": session_token,

        # Request / network
        "ip_address": ip_address,
        "user_agent": user_agent,

        # Device
        "device": device,
        "browser": browser,
        "platform": platform,

        # Optional session payload
        "payload": payload,

        # Status
        "is_active": True,

        # Activity
        "last_activity": now,

        # Timestamps
        "created_at": now,
        "updated_at": now
    }

    user_sessions_collection().insert_one(document)

    return document


# ============================================================
# UPDATE SESSION ACTIVITY
# ============================================================

def update_session_activity(session_token):

    if not session_token:
        return None

    now = datetime.now(timezone.utc)

    return user_sessions_collection().update_one(
        {
            "session_token": str(session_token),
            "is_active": True
        },
        {
            "$set": {
                "last_activity": now,
                "updated_at": now
            }
        }
    )


# ============================================================
# DEACTIVATE SESSION
# ============================================================

def deactivate_session(session_token):

    if not session_token:
        return None

    now = datetime.now(timezone.utc)

    return user_sessions_collection().update_one(
        {
            "session_token": str(session_token)
        },
        {
            "$set": {
                "is_active": False,
                "updated_at": now
            }
        }
    )


# ============================================================
# GET USER ACTIVE SESSIONS
# ============================================================

def get_user_active_sessions(user_id):

    if not user_id:
        return []

    return list(
        user_sessions_collection()
        .find(
            {
                "user_id": str(user_id),
                "is_active": True
            }
        )
        .sort(
            "last_activity",
            -1
        )
    )


# ============================================================
# GET ALL USER SESSIONS
# ============================================================

def get_user_sessions(user_id):

    if not user_id:
        return []

    return list(
        user_sessions_collection()
        .find(
            {
                "user_id": str(user_id)
            }
        )
        .sort(
            "last_activity",
            -1
        )
    )


# ============================================================
# DEACTIVATE ALL USER SESSIONS
# ============================================================

def deactivate_all_user_sessions(user_id):

    if not user_id:
        return None

    now = datetime.now(timezone.utc)

    return user_sessions_collection().update_many(
        {
            "user_id": str(user_id),
            "is_active": True
        },
        {
            "$set": {
                "is_active": False,
                "updated_at": now
            }
        }
    )


# ============================================================
# DELETE SESSION
# ============================================================

def delete_user_session(session_token):

    if not session_token:
        return None

    return user_sessions_collection().delete_one(
        {
            "session_token": str(session_token)
        }
    )


# ============================================================
# DELETE ALL USER SESSIONS
# ============================================================

def delete_all_user_sessions(user_id):

    if not user_id:
        return None

    return user_sessions_collection().delete_many(
        {
            "user_id": str(user_id)
        }
    )


# ============================================================
# CREATE MONGODB INDEXES
# ============================================================

def create_user_session_indexes():

    collection = user_sessions_collection()

    # Session ID
    collection.create_index(
        [("id", 1)],
        unique=True
    )

    # User lookup
    collection.create_index(
        [("user_id", 1)]
    )

    # Session token
    collection.create_index(
        [("session_token", 1)],
        unique=True
    )

    # Active sessions
    collection.create_index(
        [("is_active", 1)]
    )

    # Latest activity
    collection.create_index(
        [("last_activity", -1)]
    )

    # User + active sessions
    collection.create_index(
        [
            ("user_id", 1),
            ("is_active", 1)
        ]
    )



@bp.route("/")
def index():

    slides = [
            {
                "title": "Manage Your Expenses",
                "description": "Track your income, expenses, savings and budgets easily in one place.",
                "image": "frontend/images/image.webp"
            },
            {
                "title": "Control Your Money",
                "description": "Monitor every transaction and stay in control of your finances.",
                "image": "frontend/images/image5.jpg"
            },
            {
                "title": "Reach Your Saving Goals",
                "description": "Create saving plans and watch your balance grow over time.",
                "image": "frontend/images/image3.jpg"
            },
            {
                "title": "Smart Financial Reports",
                "description": "Generate detailed reports and analyze your financial performance instantly.",
                "image": "frontend/images/image4.jpg"
            }
        ]

    features = [
        {
            "icon": "fa-wallet",
            "title": "Accounts",
            "text": "Manage multiple bank and cash accounts."
        },
        {
            "icon": "fa-money-bill-wave",
            "title": "Expenses",
            "text": "Record every expense instantly."
        },
        {
            "icon": "fa-piggy-bank",
            "title": "Savings",
            "text": "Track savings goals."
        },
        {
            "icon": "fa-chart-line",
            "title": "Reports",
            "text": "Powerful financial reports."
        }
    ]

    # Total Users (excluding Super Admin)
    total_users = mongo.db.users.count_documents({
        "role": {
            "$in": ["admin", "user"]
        },
        "status": True
    })

    # Total Admins
    total_admins = mongo.db.users.count_documents({
        "role": "admin",
        "status": True
    })

    # Total Normal Users
    total_members = mongo.db.users.count_documents({
        "role": "user",
        "status": True
    })

    # Latest Registered Users
    latest_users = list(
        mongo.db.users.find(
            {
                "role": {
                    "$in": ["admin", "user"]
                }
            },
            {
                "password": 0
            }
        )
        .sort("created_at", -1)
        .limit(8)
    )

    # Total Transactions
    total_transactions = mongo.db.transactions.count_documents({})

    # Total Accounts (Companies = Accounts)
    total_accounts = mongo.db.accounts.count_documents({})

    # Total Savings
    total_savings = mongo.db.savings.count_documents({})

    # Total Saving Transactions
    total_saving_transactions = mongo.db.saving_transactions.count_documents({})

    return render_template(
        "frontend/home/index.html",
        slides=slides,
        features=features,

        total_users=total_users,
        total_admins=total_admins,
        total_members=total_members,
        latest_users=latest_users,

        total_transactions=total_transactions,
        total_accounts=total_accounts,
        total_savings=total_savings,
        total_saving_transactions=total_saving_transactions,

        login_url="https://maareye.vercel.app/login",
        app_url="https://appsgeyser.io/19942993/Maareeye Expense"
    )





# ============================================================
# REGISTER / USERNAME / EMAIL VALIDATION
# ============================================================

# ============================================================
# CHECK USERNAME
# ============================================================
@bp.route('/check-username', methods=['POST'])
def check_username():

    # --------------------------------------------------------
    # Get JSON safely
    # --------------------------------------------------------
    data = request.get_json(silent=True) or {}

    username = (data.get('username') or '').strip()

    # --------------------------------------------------------
    # Empty username
    # --------------------------------------------------------
    if not username:
        return jsonify({
            "taken": False,
            "valid": False,
            "message": "Username is required.",
            "suggestions": []
        })

    # --------------------------------------------------------
    # ALWAYS convert to lowercase
    #
    # ASAD -> asad
    # Asad -> asad
    # aSaD -> asad
    # --------------------------------------------------------
    username = username.lower()

    # --------------------------------------------------------
    # Length: 3 - 30
    # --------------------------------------------------------
    if len(username) < 3 or len(username) > 30:
        return jsonify({
            "taken": False,
            "valid": False,
            "message": (
                "Username-ku waa inuu u dhexeeyaa "
                "3 ilaa 30 characters."
            ),
            "suggestions": []
        })

    # --------------------------------------------------------
    # MUST start with a letter
    #
    # Allowed after first character:
    # letters
    # numbers
    # underscore
    # dot
    #
    # 134asad -> INVALID
    # _asad   -> INVALID
    # .asad   -> INVALID
    # asad    -> VALID
    # asad123 -> VALID
    # --------------------------------------------------------
    if not re.fullmatch(r'[a-z][a-z0-9._]{2,29}', username):
        return jsonify({
            "taken": False,
            "valid": False,
            "message": (
                "Username-ku waa inuu ku bilaabmaa letter, "
                "wuxuuna oggol yahay letters, numbers, "
                "underscore (_) iyo dot (.)."
            ),
            "suggestions": []
        })

    # --------------------------------------------------------
    # CASE-INSENSITIVE DATABASE CHECK
    #
    # ASAD = Asad = asad = aSaD
    # --------------------------------------------------------
    user = mongo.db.users.find_one({
        "username": {
            "$regex": f"^{re.escape(username)}$",
            "$options": "i"
        }
    })

    # --------------------------------------------------------
    # Username already taken
    # --------------------------------------------------------
    if user:

        suggestions = []
        attempts = 0

        while len(suggestions) < 3 and attempts < 100:
            attempts += 1

            suggestion = f"{username}{random.randint(10, 99)}"

            # Prevent duplicate suggestions
            if suggestion in suggestions:
                continue

            # Case-insensitive check
            existing = mongo.db.users.find_one({
                "username": {
                    "$regex": f"^{re.escape(suggestion)}$",
                    "$options": "i"
                }
            })

            if not existing:
                suggestions.append(suggestion)

        return jsonify({
            "taken": True,
            "valid": True,
            "username": username,
            "message": "Username is already taken.",
            "suggestions": suggestions
        })

    # --------------------------------------------------------
    # Username available
    # --------------------------------------------------------
    return jsonify({
        "taken": False,
        "valid": True,
        "username": username,
        "message": "Username is available.",
        "suggestions": []
    })
    
# ============================================================
# EMAIL DOMAIN / MX VALIDATION
# ============================================================

def is_valid_email_domain(email):

    try:

        if not email:
            return False

        # ----------------------------------------------------
        # Extract domain safely
        # ----------------------------------------------------
        parts = email.strip().lower().split('@')

        if len(parts) != 2:
            return False

        domain = parts[1].strip()

        if not domain:
            return False

        # ----------------------------------------------------
        # MX RECORD CHECK
        # ----------------------------------------------------
        records = dns.resolver.resolve(
            domain,
            'MX',
            lifetime=5
        )

        return bool(records)

    except (
        dns.resolver.NoAnswer,
        dns.resolver.NXDOMAIN,
        dns.resolver.NoNameservers,
        dns.resolver.Timeout
    ):

        return False

    except Exception as e:

        print(
            "EMAIL DOMAIN CHECK ERROR:",
            repr(e)
        )

        return False


# ============================================================
# REGISTER
# ============================================================

@bp.route('/register', methods=['GET', 'POST'])
def register():

    # --------------------------------------------------------
    # Already logged in
    # --------------------------------------------------------
    if current_user.is_authenticated:
        return redirect(
            url_for('main.dashboard')
        )

    # ========================================================
    # POST
    # ========================================================

    if request.method == 'POST':

        # ----------------------------------------------------
        # GET FORM VALUES SAFELY
        # ----------------------------------------------------

        username = (
            request.form.get('username') or ''
        ).strip()

        fullname = (
            request.form.get('fullname') or ''
        ).strip()

        email = (
            request.form.get('email') or ''
        ).strip().lower()

        password = (
            request.form.get('password') or ''
        )

        confirm_password = (
            request.form.get('password_confirmation') or ''
        )

        terms = request.form.get('terms')

        # ====================================================
        # 1. USERNAME REQUIRED
        # ====================================================

        if not username:

            flash(
                "Fadlan geli username-ka!",
                "danger"
            )

            return redirect(
                url_for('main.register')
            )

        # ====================================================
        # 2. USERNAME LENGTH
        # ====================================================

        if len(username) < 3 or len(username) > 30:

            flash(
                "Username-ku waa inuu u dhexeeyaa 3 ilaa 30 characters!",
                "danger"
            )

            return redirect(
                url_for('main.register')
            )

        # ====================================================
        # 3. USERNAME CHARACTERS
        # ====================================================

        if not re.fullmatch(
            r'[A-Za-z0-9._]+',
            username
        ):

            flash(
                "Username-ku wuxuu oggol yahay letters, numbers, underscore (_) iyo dot (.) oo keliya!",
                "danger"
            )

            return redirect(
                url_for('main.register')
            )

        # ====================================================
        # 4. FULL NAME REQUIRED
        # ====================================================

        if not fullname:

            flash(
                "Fadlan geli Full Name-ka!",
                "danger"
            )

            return redirect(
                url_for('main.register')
            )

        # ====================================================
        # 5. FULL NAME LENGTH
        # ====================================================

        if len(fullname) < 2 or len(fullname) > 100:

            flash(
                "Full Name-ku waa inuu u dhexeeyaa 2 ilaa 100 characters!",
                "danger"
            )

            return redirect(
                url_for('main.register')
            )

        # ====================================================
        # 6. FULL NAME VALIDATION
        #
        # Allowed:
        # Letters
        # Spaces
        # Apostrophe
        # Hyphen
        #
        # Numbers lama oggola.
        # ====================================================

        fullname_pattern = (
            r"^[^\W\d_]+"
            r"(?:[ '\u2019-][^\W\d_]+)*$"
        )

        if not re.fullmatch(
            fullname_pattern,
            fullname,
            flags=re.UNICODE
        ):

            flash(
                "Full Name-ku wuxuu oggol yahay letters, spaces, apostrophe iyo hyphen oo keliya. Numbers lama oggola!",
                "danger"
            )

            return redirect(
                url_for('main.register')
            )

        # ====================================================
        # 7. EMAIL REQUIRED
        # ====================================================

        if not email:

            flash(
                "Fadlan geli email-kaaga!",
                "danger"
            )

            return redirect(
                url_for('main.register')
            )

        # ====================================================
        # 8. EMAIL LENGTH
        # ====================================================

        if len(email) > 254:

            flash(
                "Email-ku aad ayuu u dheer yahay!",
                "danger"
            )

            return redirect(
                url_for('main.register')
            )

        # ====================================================
        # 9. EMAIL FORMAT
        # ====================================================

        email_pattern = (
            r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+"
            r"@"
            r"[A-Za-z0-9]"
            r"(?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
            r"(?:\.[A-Za-z0-9]"
            r"(?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$"
        )

        if not re.fullmatch(
            email_pattern,
            email
        ):

            flash(
                "Fadlan geli email sax ah!",
                "danger"
            )

            return redirect(
                url_for('main.register')
            )

        # ====================================================
        # 10. EMAIL MX CHECK
        # ====================================================

        if not is_valid_email_domain(email):

            flash(
                "Email-kan domain-kiisu ma jiro ama ma aqbalo email!",
                "danger"
            )

            return redirect(
                url_for('main.register')
            )

        # ====================================================
        # 11. TERMS REQUIRED
        # ====================================================

        if terms not in [
            '1',
            'true',
            'on',
            'yes'
        ]:

            flash(
                "Fadlan aqbal Terms & Conditions-ka!",
                "danger"
            )

            return redirect(
                url_for('main.register')
            )

        # ====================================================
        # 12. PASSWORD REQUIRED
        # ====================================================

        if not password:

            flash(
                "Fadlan geli password-ka!",
                "danger"
            )

            return redirect(
                url_for('main.register')
            )

        # ====================================================
        # 13. PASSWORD LENGTH
        # ====================================================

        if len(password) < 8:

            flash(
                "Password-ku waa inuu leeyahay ugu yaraan 8 characters!",
                "danger"
            )

            return redirect(
                url_for('main.register')
            )

        if len(password) > 128:

            flash(
                "Password-ku kama badnaan karo 128 characters!",
                "danger"
            )

            return redirect(
                url_for('main.register')
            )

        # ====================================================
        # 14. PASSWORD UPPERCASE
        # ====================================================

        if not re.search(
            r'[A-Z]',
            password
        ):

            flash(
                "Password-ku waa inuu leeyahay ugu yaraan hal uppercase letter!",
                "danger"
            )

            return redirect(
                url_for('main.register')
            )

        # ====================================================
        # 15. PASSWORD LOWERCASE
        # ====================================================

        if not re.search(
            r'[a-z]',
            password
        ):

            flash(
                "Password-ku waa inuu leeyahay ugu yaraan hal lowercase letter!",
                "danger"
            )

            return redirect(
                url_for('main.register')
            )

        # ====================================================
        # 16. PASSWORD NUMBER
        # ====================================================

        if not re.search(
            r'\d',
            password
        ):

            flash(
                "Password-ku waa inuu leeyahay ugu yaraan hal number!",
                "danger"
            )

            return redirect(
                url_for('main.register')
            )

        # ====================================================
        # 17. PASSWORD SPECIAL CHARACTER
        # ====================================================

        if not re.search(
            r'[^A-Za-z0-9]',
            password
        ):

            flash(
                "Password-ku waa inuu leeyahay ugu yaraan hal special character!",
                "danger"
            )

            return redirect(
                url_for('main.register')
            )

        # ====================================================
        # 18. CONFIRM PASSWORD REQUIRED
        # ====================================================

        if not confirm_password:

            flash(
                "Fadlan xaqiiji password-ka!",
                "danger"
            )

            return redirect(
                url_for('main.register')
            )

        # ====================================================
        # 19. PASSWORD MATCH
        # ====================================================

        if password != confirm_password:

            flash(
                "Passwords-ka isma laha!",
                "danger"
            )

            return redirect(
                url_for('main.register')
            )

        # ====================================================
        # 20. CHECK DUPLICATE EMAIL
        # ====================================================

        existing_email = mongo.db.users.find_one({
            "email": email
        })

        if existing_email:

            flash(
                "Email-kan horey ayaa loo isticmaalay!",
                "danger"
            )

            return redirect(
                url_for('main.register')
            )

        # ====================================================
        # 21. CHECK DUPLICATE USERNAME
        # ====================================================

        existing_username = mongo.db.users.find_one({
            "username": username
        })

        if existing_username:

            flash(
                "Username-kan horey ayaa loo qaatay, fadlan mid kale dooro!",
                "danger"
            )

            return redirect(
                url_for('main.register')
            )

        # ====================================================
        # 22. ROLE LOGIC
        # ====================================================

        user_count = mongo.db.users.count_documents({})

        if user_count == 0:

            role = UserRole.superadmin.value

        else:

            role = UserRole.admin.value

        # ====================================================
        # 23. CREATE USER
        # ====================================================

        new_user = {
            "fullname": fullname,
            "username": username,
            "email": email,
            "password": generate_password_hash(password),
            "role": role,
            "status": True,
            "created_at": datetime.utcnow()
        }

        # ====================================================
        # 24. SAVE USER
        # ====================================================

        try:

            mongo.db.users.insert_one(
                new_user
            )

        except Exception as e:

            print(
                "REGISTER INSERT ERROR:",
                repr(e)
            )

            flash(
                "Account-ka lama abuuri karin. Fadlan isku day mar kale!",
                "danger"
            )

            return redirect(
                url_for('main.register')
            )

        # ====================================================
        # 25. SUCCESS
        # ====================================================

        flash(
            "Diiwaangelinta way guulaysatay! Hadda waad login-gareyn kartaa.",
            "success"
        )

        return redirect(
            url_for('main.login')
        )

    # ========================================================
    # GET REGISTER PAGE
    # ========================================================

    return render_template(
        "backend/auth/auth-register.html"
    )


# ============================================================
# LOGIN
# ============================================================

# ============================================================
# LOGIN ROUTE
# ============================================================

@bp.route(
    "/login",
    methods=["GET", "POST"]
)
def login():

    # ========================================================
    # ALREADY LOGGED IN
    # ========================================================

    if current_user.is_authenticated:

        # ----------------------------------------------------
        # IMPORTANT:
        # If already authenticated but Flask session token
        # is missing, don't blindly redirect to dashboard.
        # ----------------------------------------------------

        current_token = str(
            session.get(
                "session_token"
            ) or ""
        ).strip()

        if current_token:

            return redirect(
                url_for(
                    "main.dashboard"
                )
            )

        # ----------------------------------------------------
        # Broken/incomplete Flask session
        # ----------------------------------------------------

        try:
            logout_user()
        except Exception:
            pass

        session.clear()


    # ========================================================
    # GET
    # ========================================================

    if request.method == "GET":

        return render_template(
            "backend/auth/auth-login.html",
            error_message=None,
            success_message=None
        )


    # ========================================================
    # POST
    # ========================================================

    login_value = (
        request.form.get(
            "login",
            ""
        )
        or ""
    ).strip()

    password = (
        request.form.get(
            "password",
            ""
        )
        or ""
    )


    remember = (
        request.form.get(
            "remember"
        )
        in [
            "1",
            "true",
            "on",
            "yes"
        ]
    )


    # ========================================================
    # EMPTY LOGIN
    # ========================================================

    if not login_value:

        return render_template(
            "backend/auth/auth-login.html",
            error_message=(
                "Fadlan geli Username, Email ama Phone."
            ),
            success_message=None
        )


    # ========================================================
    # EMPTY PASSWORD
    # ========================================================

    if not password:

        return render_template(
            "backend/auth/auth-login.html",
            error_message=(
                "Fadlan geli Password-ka."
            ),
            success_message=None
        )


    # ========================================================
    # NORMALIZE LOGIN
    # ========================================================

    login_value = login_value.strip()

    login_lower = login_value.lower()


    # ========================================================
    # FIND USER
    # ========================================================

    user_data = None


    # --------------------------------------------------------
    # USERNAME
    # --------------------------------------------------------

    try:

        user_data = mongo.db.users.find_one(
            {
                "username": login_value
            }
        )

    except Exception as e:

        print(
            "LOGIN USERNAME SEARCH ERROR:",
            repr(e)
        )

        return render_template(
            "backend/auth/auth-login.html",
            error_message=(
                "Database error ayaa dhacay."
            ),
            success_message=None
        )


    # --------------------------------------------------------
    # EMAIL
    # --------------------------------------------------------

    if user_data is None:

        try:

            user_data = mongo.db.users.find_one(
                {
                    "email": login_lower
                }
            )

        except Exception as e:

            print(
                "LOGIN EMAIL SEARCH ERROR:",
                repr(e)
            )

            return render_template(
                "backend/auth/auth-login.html",
                error_message=(
                    "Database error ayaa dhacay."
                ),
                success_message=None
            )


    # --------------------------------------------------------
    # PHONE
    # --------------------------------------------------------

    if user_data is None:

        try:

            user_data = mongo.db.users.find_one(
                {
                    "phone": login_value
                }
            )

        except Exception as e:

            print(
                "LOGIN PHONE SEARCH ERROR:",
                repr(e)
            )

            return render_template(
                "backend/auth/auth-login.html",
                error_message=(
                    "Database error ayaa dhacay."
                ),
                success_message=None
            )


    # ========================================================
    # USER NOT FOUND
    # ========================================================

    if user_data is None:

        return render_template(
            "backend/auth/auth-login.html",
            error_message=(
                "Username, Email ama Phone "
                "waa khaldan yahay."
            ),
            success_message=None
        )


    # ========================================================
    # USER ID
    # ========================================================

    user_id = user_data.get(
        "_id"
    )


    if not user_id:

        return render_template(
            "backend/auth/auth-login.html",
            error_message=(
                "User ID lama helin."
            ),
            success_message=None
        )


    # ========================================================
    # ACCOUNT STATUS
    # ========================================================

    status = user_data.get(
        "status",
        True
    )


    if status in [
        False,
        0,
        "false",
        "False",
        "inactive",
        "disabled",
        "blocked"
    ]:

        return render_template(
            "backend/auth/auth-login.html",
            error_message=(
                "Account-kaaga waa disabled "
                "ama blocked."
            ),
            success_message=None
        )


    # ========================================================
    # PASSWORD FROM DATABASE
    # ========================================================

    stored_password = user_data.get(
        "password"
    )


    if not stored_password:

        return render_template(
            "backend/auth/auth-login.html",
            error_message=(
                "Account-kan password kuma jiro "
                "database-ka."
            ),
            success_message=None
        )


    # ========================================================
    # CHECK PASSWORD
    # ========================================================

    try:

        password_valid = check_password_hash(
            stored_password,
            password
        )

    except Exception as e:

        print(
            "PASSWORD HASH ERROR:",
            repr(e)
        )

        return render_template(
            "backend/auth/auth-login.html",
            error_message=(
                "Password-ka database-ka "
                "si sax ah looma kaydin."
            ),
            success_message=None
        )


    # ========================================================
    # WRONG PASSWORD
    # ========================================================

    if not password_valid:

        try:

            mongo.db.users.update_one(
                {
                    "_id": user_id
                },
                {
                    "$inc": {
                        "failed_login_attempts": 1
                    }
                }
            )

        except Exception as e:

            print(
                "FAILED LOGIN UPDATE ERROR:",
                repr(e)
            )


        return render_template(
            "backend/auth/auth-login.html",
            error_message=(
                "Password-ka waa khaldan yahay."
            ),
            success_message=None
        )


    # ========================================================
    # RESET FAILED ATTEMPTS
    # ========================================================

    try:

        mongo.db.users.update_one(
            {
                "_id": user_id
            },
            {
                "$set": {
                    "failed_login_attempts": 0
                }
            }
        )

    except Exception as e:

        print(
            "RESET FAILED LOGIN ERROR:",
            repr(e)
        )


    # ========================================================
    # REQUEST INFORMATION
    # ========================================================

    try:

        forwarded_for = (
            request.headers.get(
                "X-Forwarded-For"
            )
            or ""
        )

        if forwarded_for:

            ip_address = (
                forwarded_for
                .split(",")[0]
                .strip()
            )

        else:

            ip_address = (
                request.remote_addr
                or "Unknown"
            )

    except Exception:

        ip_address = "Unknown"


    # ========================================================
    # USER AGENT
    # ========================================================

    try:

        user_agent = (
            request.headers.get(
                "User-Agent"
            )
            or "Unknown"
        )

    except Exception:

        user_agent = "Unknown"


    # ========================================================
    # DEVICE / BROWSER / PLATFORM
    # ========================================================

    device = "Unknown"
    browser = "Unknown"
    platform = "Unknown"


    try:

        ua = user_agent.lower()


        # ----------------------------------------------------
        # PLATFORM
        # ----------------------------------------------------

        if "windows" in ua:

            platform = "Windows"

        elif "android" in ua:

            platform = "Android"

        elif "iphone" in ua:

            platform = "iOS"

        elif "ipad" in ua:

            platform = "iPadOS"

        elif (
            "mac os" in ua
            or "macintosh" in ua
        ):

            platform = "macOS"

        elif "linux" in ua:

            platform = "Linux"


        # ----------------------------------------------------
        # BROWSER
        # ----------------------------------------------------

        if "edg/" in ua:

            browser = "Edge"

        elif "opr/" in ua:

            browser = "Opera"

        elif "chrome/" in ua:

            browser = "Chrome"

        elif "firefox/" in ua:

            browser = "Firefox"

        elif "safari/" in ua:

            browser = "Safari"


        # ----------------------------------------------------
        # DEVICE
        # ----------------------------------------------------

        if (
            "mobile" in ua
            or "android" in ua
            or "iphone" in ua
        ):

            device = "Mobile"

        elif "ipad" in ua:

            device = "Tablet"

        else:

            device = "Desktop"


    except Exception as e:

        print(
            "USER AGENT PARSE ERROR:",
            repr(e)
        )


    # ========================================================
    # CREATE SESSION TOKEN
    # ========================================================

    session_token = str(
        uuid.uuid4()
    )


    # ========================================================
    # CURRENT UTC TIME
    # ========================================================

    login_time = datetime.now(
        timezone.utc
    )


    # ========================================================
    # CREATE USER OBJECT
    # ========================================================

    try:

        user = User(
            user_data
        )

    except Exception as e:

        print(
            "USER OBJECT ERROR:",
            repr(e)
        )

        return render_template(
            "backend/auth/auth-login.html",
            error_message=(
                "User account-ka lama diyaarin karin."
            ),
            success_message=None
        )


    # ========================================================
    # LOGIN USER
    # ========================================================

    try:

        login_user(
            user,
            remember=remember
        )

    except Exception as e:

        print(
            "FLASK LOGIN ERROR:",
            repr(e)
        )

        return render_template(
            "backend/auth/auth-login.html",
            error_message=(
                "Login session lama abuuri karin."
            ),
            success_message=None
        )


    # ========================================================
    # VERY IMPORTANT
    #
    # SAVE TOKEN INTO FLASK SESSION
    #
    # THIS WAS MISSING FROM YOUR ROUTE
    # ========================================================

    try:

        session["session_token"] = (
            session_token
        )

        # Make sure Flask keeps the
        # modified session.

        session.modified = True

    except Exception as e:

        print(
            "FLASK SESSION TOKEN ERROR:",
            repr(e)
        )

        logout_user()

        session.clear()

        return render_template(
            "backend/auth/auth-login.html",
            error_message=(
                "Login session lama kaydin karin."
            ),
            success_message=None
        )


    # ========================================================
    # CREATE MONGODB USER SESSION
    # ========================================================

    try:

        create_user_session(
            user_id=str(
                user_id
            ),
            session_token=session_token,
            ip_address=ip_address,
            user_agent=user_agent,
            device=device,
            browser=browser,
            platform=platform,
            payload={
                "remember": remember,
                "login_method": "password"
            }
        )

    except Exception as e:

        print(
            "CREATE USER SESSION ERROR:",
            repr(e)
        )

        # ----------------------------------------------------
        # ROLLBACK FLASK LOGIN
        # ----------------------------------------------------

        try:

            logout_user()

        except Exception as logout_error:

            print(
                "ROLLBACK LOGIN ERROR:",
                repr(logout_error)
            )

        session.clear()

        return render_template(
            "backend/auth/auth-login.html",
            error_message=(
                "Login session-ka lama kaydin karin. "
                "Fadlan mar kale isku day."
            ),
            success_message=None
        )


    # ========================================================
    # UPDATE USER LOGIN DATA
    # ========================================================

    try:

        mongo.db.users.update_one(

            {
                "_id": user_id
            },

            {
                "$set": {

                    # Authentication
                    "auth_status": "login",

                    # Latest/current session
                    "session_token": session_token,

                    # Login information
                    "login_time": login_time,
                    "last_seen": login_time,
                    "last_active": login_time,

                    # Network
                    "last_login_ip": ip_address,

                    # Device
                    "device": device,
                    "browser": browser,
                    "platform": platform,

                    # User agent
                    "user_agent": user_agent,

                    # Updated timestamp
                    "updated_at": login_time

                }
            }

        )

    except Exception as e:

        print(
            "LOGIN USER DATA UPDATE ERROR:",
            repr(e)
        )

        # ----------------------------------------------------
        # DO NOT destroy user_sessions here.
        #
        # Login is already valid.
        # ----------------------------------------------------


    # ========================================================
    # DEBUG
    # ========================================================

    print(
        "LOGIN SUCCESS | "
        f"user_id={user_id} | "
        f"session_token={session_token} | "
        f"remember={remember} | "
        f"device={device} | "
        f"browser={browser} | "
        f"platform={platform}"
    )


    # ========================================================
    # SUCCESS
    # ========================================================

    return redirect(
        url_for(
            "main.dashboard"
        )
    )



@bp.app_errorhandler(403)
def forbidden(error):
    return render_template('backend/errors/403.html'), 403

# ============================================================
# GOOGLE LOGIN
# ============================================================

@bp.route(
    "/login/google",
    methods=["GET"]
)
def login_google():

    try:

        # ====================================================
        # CHECK CURRENT AUTHENTICATION
        # ====================================================

        if current_user.is_authenticated:

            current_token = str(
                session.get(
                    "session_token"
                )
                or ""
            ).strip()

            # ------------------------------------------------
            # Check whether the current custom session is valid.
            # ------------------------------------------------

            if current_token:

                try:

                    active_session = (
                        user_sessions_collection()
                        .find_one(
                            {
                                "session_token":
                                    current_token,

                                "user_id":
                                    str(
                                        current_user.id
                                    ),

                                "is_active":
                                    True
                            }
                        )
                    )

                except Exception as e:

                    print(
                        "GOOGLE LOGIN SESSION CHECK ERROR:",
                        repr(e)
                    )

                    active_session = None

                # ------------------------------------------------
                # Already logged in correctly.
                # ------------------------------------------------

                if active_session:

                    print(
                        "GOOGLE LOGIN: "
                        "USER ALREADY AUTHENTICATED"
                    )

                    return redirect(
                        url_for(
                            "main.dashboard"
                        )
                    )

            # ------------------------------------------------
            # Flask-Login says authenticated but our custom
            # session is missing/invalid.
            #
            # Remove only Flask authentication and our own
            # custom keys.
            #
            # DO NOT session.clear()
            #
            # Authlib needs the Flask session for OAuth state.
            # ------------------------------------------------

            print(
                "GOOGLE LOGIN: "
                "CLEARING STALE AUTHENTICATION"
            )

            try:

                logout_user()

            except Exception as e:

                print(
                    "GOOGLE LOGIN STALE LOGOUT ERROR:",
                    repr(e)
                )

            session.pop(
                "session_token",
                None
            )

            session.pop(
                "auth_provider",
                None
            )

            session.modified = True

        # ====================================================
        # GOOGLE CALLBACK URL
        # ====================================================

        redirect_uri = url_for(
            "main.google_callback",
            _external=True
        )

        # ====================================================
        # DEBUG BEFORE OAUTH
        # ====================================================

        print("=" * 70)
        print(
            "GOOGLE LOGIN START"
        )
        print(
            "REDIRECT URI:",
            redirect_uri
        )
        print(
            "SESSION BEFORE OAUTH:",
            dict(session)
        )
        print("=" * 70)

        # ====================================================
        # START GOOGLE OAUTH
        #
        # IMPORTANT:
        #
        # DO NOT call:
        #
        #     session.clear()
        #
        # after this.
        #
        # Authlib stores OAuth state in Flask session.
        # ====================================================

        response = (
            google.authorize_redirect(
                redirect_uri
            )
        )

        # ====================================================
        # DEBUG AFTER OAUTH STATE CREATION
        # ====================================================

        print("=" * 70)
        print(
            "GOOGLE OAUTH REDIRECT CREATED"
        )
        print(
            "SESSION AFTER OAUTH:",
            dict(session)
        )
        print("=" * 70)

        return response

    except Exception as e:

        # ====================================================
        # GOOGLE OAUTH ERROR
        # ====================================================

        print("=" * 70)
        print(
            "GOOGLE LOGIN REDIRECT ERROR"
        )
        print(
            repr(e)
        )
        print("=" * 70)

        flash(
            "Google login lama bilaabin karin. Fadlan mar kale isku day.",
            "danger"
        )

        return redirect(
            url_for(
                "main.login"
            )
        )


# ============================================================
# GOOGLE CALLBACK
# ============================================================
# ============================================================
# GOOGLE CALLBACK
# ============================================================
@bp.route(
    "/google/callback",
    methods=["GET"]
)
def google_callback():

    from datetime import datetime, timezone
    from uuid import uuid4

    # ========================================================
    # GOOGLE CALLBACK START
    #
    # IMPORTANT:
    # DO NOT session.clear() BEFORE
    # google.authorize_access_token()
    #
    # Authlib stores OAuth state inside Flask session.
    # Clearing session before token verification causes:
    #
    # MismatchingStateError
    #
    # ========================================================

    print("=" * 70)
    print("GOOGLE CALLBACK START")
    print(
        "CALLBACK STATE:",
        request.args.get("state")
    )
    print(
        "SESSION BEFORE GOOGLE TOKEN:",
        dict(session)
    )
    print("=" * 70)

    # ========================================================
    # CURRENT UTC TIME
    # ========================================================

    now = datetime.now(
        timezone.utc
    )

    # ========================================================
    # CLIENT IP
    # ========================================================

    try:

        forwarded_for = (
            request.headers.get(
                "X-Forwarded-For"
            )
            or ""
        ).strip()

        if forwarded_for:

            ip_address = (
                forwarded_for
                .split(",")[0]
                .strip()
            )

        else:

            ip_address = (
                request.remote_addr
                or "Unknown"
            )

    except Exception as e:

        print(
            "GOOGLE IP DETECTION ERROR:",
            repr(e)
        )

        ip_address = "Unknown"

    # ========================================================
    # USER AGENT
    # ========================================================

    try:

        user_agent = (
            request.headers.get(
                "User-Agent"
            )
            or "Unknown"
        ).strip()

    except Exception as e:

        print(
            "GOOGLE USER AGENT ERROR:",
            repr(e)
        )

        user_agent = "Unknown"

    # ========================================================
    # DEVICE / BROWSER / PLATFORM
    # ========================================================

    device = "Desktop"
    browser = "Unknown"
    platform = "Unknown"

    try:

        ua = user_agent.lower()

        # ----------------------------------------------------
        # PLATFORM
        # ----------------------------------------------------

        if "windows" in ua:

            platform = "Windows"

        elif "android" in ua:

            platform = "Android"

        elif "iphone" in ua:

            platform = "iOS"

        elif "ipad" in ua:

            platform = "iPadOS"

        elif (
            "mac os" in ua
            or "macintosh" in ua
        ):

            platform = "macOS"

        elif "linux" in ua:

            platform = "Linux"

        # ----------------------------------------------------
        # BROWSER
        # ----------------------------------------------------

        if "edg/" in ua:

            browser = "Edge"

        elif "opr/" in ua:

            browser = "Opera"

        elif "crios/" in ua:

            browser = "Chrome"

        elif "chrome/" in ua:

            browser = "Chrome"

        elif "firefox/" in ua:

            browser = "Firefox"

        elif (
            "safari/" in ua
            and "chrome/" not in ua
            and "crios/" not in ua
        ):

            browser = "Safari"

        # ----------------------------------------------------
        # DEVICE
        # ----------------------------------------------------

        if "ipad" in ua:

            device = "Tablet"

        elif (
            "iphone" in ua
            or "android" in ua
            or "mobile" in ua
        ):

            device = "Mobile"

        else:

            device = "Desktop"

    except Exception as e:

        print(
            "GOOGLE USER AGENT PARSE ERROR:",
            repr(e)
        )

    # ========================================================
    # IMPORTANT OAUTH STEP
    #
    # THIS MUST HAPPEN BEFORE:
    #
    # logout_user()
    # session.clear()
    #
    # ========================================================

    try:

        token = (
            google.authorize_access_token()
        )

    except Exception as e:

        print("=" * 70)
        print("GOOGLE AUTHORIZE TOKEN ERROR")
        print(
            "ERROR:",
            repr(e)
        )
        print(
            "SESSION DURING TOKEN ERROR:",
            dict(session)
        )
        print("=" * 70)

        error_text = str(
            e
        ).lower()

        if (
            "mismatchingstateerror"
            in error_text
            or "mismatching_state"
            in error_text
            or "mismatching state"
            in error_text
        ):

            flash(
                "Google login state-ka lama xaqiijin karin. Fadlan Google login mar kale isku day.",
                "danger"
            )

        elif (
            "issued in the future"
            in error_text
            or "iat" in error_text
            or "clock" in error_text
            or "time" in error_text
        ):

            flash(
                "Google login lama shaqayn karin sababtoo ah waqtiga computer-ka ama server-ka ayaa khaldan. Fadlan sax Date & Time kadib isku day mar kale.",
                "danger"
            )

        else:

            flash(
                "Google login ayaa fashilmay. Fadlan mar kale isku day.",
                "danger"
            )

        return redirect(
            url_for(
                "main.login"
            )
        )

    # ========================================================
    # TOKEN SUCCESS
    # ========================================================

    print("=" * 70)
    print("GOOGLE ACCESS TOKEN VERIFIED")
    print(
        "TOKEN TYPE:",
        type(token).__name__
    )
    print("=" * 70)

    # ========================================================
    # NOW IT IS SAFE TO HANDLE OLD FLASK-LOGIN STATE
    #
    # OAuth state has already been consumed.
    #
    # ========================================================

    try:

        if current_user.is_authenticated:

            current_token = str(
                session.get(
                    "session_token"
                )
                or ""
            ).strip()

            # ------------------------------------------------
            # Check whether current authentication is valid.
            # ------------------------------------------------

            if current_token:

                try:

                    active_session = (
                        user_sessions_collection()
                        .find_one(
                            {
                                "session_token":
                                    current_token,

                                "user_id":
                                    str(
                                        current_user.id
                                    ),

                                "is_active":
                                    True
                            }
                        )
                    )

                except Exception as e:

                    print(
                        "GOOGLE EXISTING SESSION CHECK ERROR:",
                        repr(e)
                    )

                    active_session = None

                if active_session:

                    print(
                        "GOOGLE CALLBACK: "
                        "USER ALREADY AUTHENTICATED"
                    )

                    return redirect(
                        url_for(
                            "main.dashboard"
                        )
                    )

            # ------------------------------------------------
            # Stale Flask-Login authentication.
            # ------------------------------------------------

            print(
                "GOOGLE CALLBACK: "
                "CLEARING STALE FLASK LOGIN"
            )

            try:

                logout_user()

            except Exception as e:

                print(
                    "GOOGLE STALE LOGOUT ERROR:",
                    repr(e)
                )

            # ------------------------------------------------
            # IMPORTANT:
            #
            # Do NOT clear the whole session here.
            #
            # We only remove OUR application keys.
            # ------------------------------------------------

            session.pop(
                "session_token",
                None
            )

            session.pop(
                "auth_provider",
                None
            )

            session.modified = True

    except Exception as e:

        print(
            "GOOGLE OLD AUTH STATE ERROR:",
            repr(e)
        )

        try:

            logout_user()

        except Exception:

            pass

        session.pop(
            "session_token",
            None
        )

        session.pop(
            "auth_provider",
            None
        )

        session.modified = True

    # ========================================================
    # GET USERINFO FROM TOKEN
    # ========================================================

    user_info = None

    try:

        user_info = (
            token.get(
                "userinfo"
            )
        )

    except Exception as e:

        print(
            "GOOGLE TOKEN USERINFO ERROR:",
            repr(e)
        )

    # ========================================================
    # FALLBACK USERINFO
    # ========================================================

    if not user_info:

        try:

            user_info = (
                google.userinfo()
            )

        except Exception as e:

            print("=" * 70)
            print("GOOGLE USERINFO ERROR")
            print(
                repr(e)
            )
            print("=" * 70)

            flash(
                "Google account information lama heli karin.",
                "danger"
            )

            return redirect(
                url_for(
                    "main.login"
                )
            )

    # ========================================================
    # VALIDATE USERINFO
    # ========================================================

    if not user_info:

        flash(
            "Google account information lama helin.",
            "danger"
        )

        return redirect(
            url_for(
                "main.login"
            )
        )

    # ========================================================
    # GOOGLE DATA
    # ========================================================

    google_id = str(
        user_info.get(
            "sub"
        )
        or ""
    ).strip()

    email = str(
        user_info.get(
            "email"
        )
        or ""
    ).strip().lower()

    fullname = str(
        user_info.get(
            "name"
        )
        or ""
    ).strip()

    if not fullname:

        fullname = str(
            user_info.get(
                "given_name"
            )
            or ""
        ).strip()

    picture = str(
        user_info.get(
            "picture"
        )
        or ""
    ).strip()

    # ========================================================
    # REQUIRED GOOGLE ID
    # ========================================================

    if not google_id:

        flash(
            "Google account ID lama helin.",
            "danger"
        )

        return redirect(
            url_for(
                "main.login"
            )
        )

    # ========================================================
    # REQUIRED EMAIL
    # ========================================================

    if not email:

        flash(
            "Google account email lama helin.",
            "danger"
        )

        return redirect(
            url_for(
                "main.login"
            )
        )

    # ========================================================
    # FIND USER BY GOOGLE ID
    # ========================================================

    raw_user = None

    try:

        raw_user = (
            mongo.db.users.find_one(
                {
                    "google":
                        google_id
                }
            )
        )

    except Exception as e:

        print(
            "GOOGLE ID SEARCH ERROR:",
            repr(e)
        )

        flash(
            "Database error ayaa dhacay.",
            "danger"
        )

        return redirect(
            url_for(
                "main.login"
            )
        )

    # ========================================================
    # FALLBACK: FIND BY EMAIL
    # ========================================================

    if raw_user is None:

        try:

            raw_user = (
                mongo.db.users.find_one(
                    {
                        "email":
                            email
                    }
                )
            )

        except Exception as e:

            print(
                "GOOGLE EMAIL SEARCH ERROR:",
                repr(e)
            )

            flash(
                "Database error ayaa dhacay.",
                "danger"
            )

            return redirect(
                url_for(
                    "main.login"
                )
            )

    # ========================================================
    # NEW USER FLAG
    # ========================================================

    is_new_user = (
        raw_user is None
    )

    # ========================================================
    # CREATE NEW USER
    # ========================================================

    if is_new_user:

        # ----------------------------------------------------
        # BASE USERNAME
        # ----------------------------------------------------

        base_username = (
            email
            .split("@")[0]
            .strip()
            .lower()
        )

        allowed_chars = (
            "abcdefghijklmnopqrstuvwxyz"
            "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
            "0123456789"
            "_."
        )

        base_username = "".join(
            char
            for char in base_username
            if char in allowed_chars
        )

        if not base_username:

            base_username = (
                "google_user"
            )

        base_username = (
            base_username[:30]
        )

        username = (
            base_username
        )

        counter = 1

        while True:

            existing_username = (
                mongo.db.users.find_one(
                    {
                        "username":
                            username
                    },
                    {
                        "_id": 1
                    }
                )
            )

            if not existing_username:

                break

            suffix = (
                f"_{counter}"
            )

            max_base_length = (
                30 - len(suffix)
            )

            username = (
                base_username[
                    :max_base_length
                ]
                + suffix
            )

            counter += 1

        # ----------------------------------------------------
        # CREATE USER DOCUMENT
        # ----------------------------------------------------

        new_user = {

            "username":
                username,

            "fullname":
                fullname,

            "email":
                email,

            "password":
                None,

            "google":
                google_id,

            "google_email":
                email,

            "google_name":
                fullname,

            "google_picture":
                picture,

            "auth_provider":
                "google",

            "auth_status":
                "login",

            "is_verified":
                True,

            # Change to "user" if normal
            # Google registrations should not
            # automatically become admin.
            "role":
                "admin",

            "role_id":
                None,

            "status":
                True,

            "failed_login_attempts":
                0,

            # Latest login metadata only.
            # user_sessions is source of truth.
            "session_token":
                None,

            "login_time":
                now,

            "last_seen":
                now,

            "last_active":
                now,

            "last_login_ip":
                ip_address,

            "device":
                device,

            "browser":
                browser,

            "platform":
                platform,

            "user_agent":
                user_agent,

            "phone":
                None,

            "phone_verified":
                False,

            "two_factor_enabled":
                False,

            "two_factor_code":
                None,

            "two_factor_expires_at":
                None,

            "country":
                None,

            "city":
                None,

            "state":
                None,

            "address":
                None,

            "bio":
                None,

            "photo":
                picture or None,

            "gender":
                None,

            "photo_visibility":
                "everyone",

            "facebook":
                None,

            "twitter":
                None,

            "whatsapp":
                None,

            "instagram":
                None,

            "github":
                None,

            "github_id":
                None,

            "remember_token":
                None,

            "user_logs":
                [],

            "sessions":
                [],

            "user_permissions":
                [],

            "patient_appointments":
                [],

            "doctor_appointments":
                [],

            "created_at":
                now,

            "updated_at":
                now
        }

        try:

            result = (
                mongo.db.users.insert_one(
                    new_user
                )
            )

            raw_user = (
                mongo.db.users.find_one(
                    {
                        "_id":
                            result.inserted_id
                    }
                )
            )

        except Exception as e:

            print(
                "GOOGLE CREATE USER ERROR:",
                repr(e)
            )

            flash(
                "Google account lama abuuri karin database-ka.",
                "danger"
            )

            return redirect(
                url_for(
                    "main.login"
                )
            )

    # ========================================================
    # USER ID
    # ========================================================

    user_id = raw_user.get(
        "_id"
    )

    if not user_id:

        flash(
            "User ID lama helin.",
            "danger"
        )

        return redirect(
            url_for(
                "main.login"
            )
        )

    # ========================================================
    # ACCOUNT STATUS
    # ========================================================

    status = raw_user.get(
        "status",
        True
    )

    disabled_values = {
        False,
        0,
        "false",
        "False",
        "inactive",
        "disabled",
        "blocked"
    }

    if status in disabled_values:

        flash(
            "Account-kaaga waa disabled ama blocked.",
            "danger"
        )

        return redirect(
            url_for(
                "main.login"
            )
        )

    # ========================================================
    # CREATE UNIQUE SESSION TOKEN
    # ========================================================

    session_token = str(
        uuid4()
    )

    # ========================================================
    # CREATE MONGODB SESSION
    #
    # user_sessions = SOURCE OF TRUTH
    # ========================================================

    try:

        create_user_session(
            user_id=str(
                user_id
            ),

            session_token=session_token,

            ip_address=ip_address,

            user_agent=user_agent,

            device=device,

            browser=browser,

            platform=platform,

            payload={
                "auth_provider":
                    "google",

                "google_id":
                    google_id,

                "login_type":
                    "google",

                "email":
                    email
            }
        )

    except Exception as e:

        print("=" * 70)
        print("GOOGLE SESSION CREATE ERROR")
        print(
            repr(e)
        )
        print("=" * 70)

        flash(
            "Google login session lama kaydin karin. Fadlan mar kale isku day.",
            "danger"
        )

        return redirect(
            url_for(
                "main.login"
            )
        )

    # ========================================================
    # UPDATE USER LOGIN METADATA
    # ========================================================

    update_data = {

        "google":
            google_id,

        "google_email":
            email,

        "google_name":
            (
                fullname
                or raw_user.get(
                    "google_name"
                )
                or raw_user.get(
                    "fullname"
                )
                or ""
            ),

        "google_picture":
            (
                picture
                or raw_user.get(
                    "google_picture"
                )
                or ""
            ),

        "auth_provider":
            "google",

        "auth_status":
            "login",

        "is_verified":
            True,

        "session_token":
            session_token,

        "login_time":
            now,

        "last_seen":
            now,

        "last_active":
            now,

        "last_login_ip":
            ip_address,

        "device":
            device,

        "browser":
            browser,

        "platform":
            platform,

        "user_agent":
            user_agent,

        "updated_at":
            now
    }

    if picture:

        update_data[
            "photo"
        ] = picture

    try:

        mongo.db.users.update_one(
            {
                "_id":
                    user_id
            },
            {
                "$set":
                    update_data
            }
        )

    except Exception as e:

        print(
            "GOOGLE USER UPDATE ERROR:",
            repr(e)
        )

        # Session already exists in Mongo.
        # If user metadata update failed, rollback.
        try:

            deactivate_session(
                session_token
            )

        except Exception as rollback_error:

            print(
                "GOOGLE USER UPDATE ROLLBACK ERROR:",
                repr(rollback_error)
            )

        flash(
            "Google account-ka lama cusboonaysiin karin.",
            "danger"
        )

        return redirect(
            url_for(
                "main.login"
            )
        )

    # ========================================================
    # REFRESH USER
    # ========================================================

    try:

        updated_user = (
            mongo.db.users.find_one(
                {
                    "_id":
                        user_id
                }
            )
        )

    except Exception as e:

        print(
            "GOOGLE USER REFRESH ERROR:",
            repr(e)
        )

        updated_user = None

    if not updated_user:

        updated_user = raw_user

    # ========================================================
    # CREATE FLASK LOGIN USER
    # ========================================================

    try:

        user_obj = User(
            updated_user
        )

    except Exception as e:

        print(
            "GOOGLE USER OBJECT ERROR:",
            repr(e)
        )

        try:

            deactivate_session(
                session_token
            )

        except Exception:
            pass

        flash(
            "Google user account lama diyaarin karin.",
            "danger"
        )

        return redirect(
            url_for(
                "main.login"
            )
        )

    # ========================================================
    # FLASK LOGIN
    # ========================================================

    try:

        login_user(
            user_obj,
            remember=True
        )

    except Exception as e:

        print(
            "GOOGLE FLASK LOGIN ERROR:",
            repr(e)
        )

        try:

            deactivate_session(
                session_token
            )

        except Exception:
            pass

        # At this point OAuth state has already been consumed,
        # so clearing authentication state is safe.

        session.clear()

        flash(
            "Login session lama abuuri karin.",
            "danger"
        )

        return redirect(
            url_for(
                "main.login"
            )
        )

    # ========================================================
    # SAVE OUR CUSTOM SESSION TOKEN
    #
    # IMPORTANT:
    # MUST BE AFTER login_user()
    # ========================================================

    try:

        session[
            "session_token"
        ] = session_token

        session[
            "auth_provider"
        ] = "google"

        session.modified = True

    except Exception as e:

        print("=" * 70)
        print(
            "GOOGLE SESSION TOKEN SAVE ERROR"
        )
        print(
            repr(e)
        )
        print("=" * 70)

        try:

            logout_user()

        except Exception:
            pass

        try:

            deactivate_session(
                session_token
            )

        except Exception as rollback_error:

            print(
                "GOOGLE SESSION ROLLBACK ERROR:",
                repr(rollback_error)
            )

        session.clear()

        flash(
            "Google login session lama kaydin karin.",
            "danger"
        )

        return redirect(
            url_for(
                "main.login"
            )
        )

    # ========================================================
    # VERIFY FLASK SESSION TOKEN
    # ========================================================

    saved_token = str(
        session.get(
            "session_token"
        )
        or ""
    ).strip()

    if saved_token != session_token:

        print("=" * 70)
        print(
            "GOOGLE SESSION TOKEN VERIFICATION FAILED"
        )
        print(
            "EXPECTED:",
            session_token
        )
        print(
            "SAVED:",
            saved_token
        )
        print("=" * 70)

        try:

            logout_user()

        except Exception:
            pass

        try:

            deactivate_session(
                session_token
            )

        except Exception:
            pass

        session.clear()

        flash(
            "Login session lama xaqiijin karin. Fadlan mar kale isku day.",
            "danger"
        )

        return redirect(
            url_for(
                "main.login"
            )
        )

    # ========================================================
    # VERIFY MONGODB SESSION
    # ========================================================

    try:

        verified_session = (
            user_sessions_collection()
            .find_one(
                {
                    "session_token":
                        session_token,

                    "user_id":
                        str(
                            user_id
                        ),

                    "is_active":
                        True
                }
            )
        )

    except Exception as e:

        print(
            "GOOGLE SESSION VERIFY DB ERROR:",
            repr(e)
        )

        verified_session = None

    if not verified_session:

        print(
            "GOOGLE SESSION VERIFICATION FAILED"
        )

        try:

            logout_user()

        except Exception:
            pass

        session.clear()

        flash(
            "Google login session database-ka lagama xaqiijin karin.",
            "danger"
        )

        return redirect(
            url_for(
                "main.login"
            )
        )

    # ========================================================
    # UPDATE ACTIVITY ONE FINAL TIME
    # ========================================================

    try:

        update_session_activity(
            session_token
        )

    except Exception as e:

        print(
            "GOOGLE FINAL SESSION ACTIVITY ERROR:",
            repr(e)
        )

    # ========================================================
    # SUCCESS DEBUG
    # ========================================================

    print("=" * 70)
    print(
        "GOOGLE LOGIN SUCCESS"
    )
    print(
        "USER ID:",
        user_id
    )
    print(
        "EMAIL:",
        email
    )
    print(
        "SESSION TOKEN:",
        session_token
    )
    print(
        "SESSION SAVED:",
        bool(
            session.get(
                "session_token"
            )
        )
    )
    print(
        "DEVICE:",
        device
    )
    print(
        "BROWSER:",
        browser
    )
    print(
        "PLATFORM:",
        platform
    )
    print("=" * 70)

    # ========================================================
    # SUCCESS MESSAGE
    # ========================================================

    if is_new_user:

        flash(
            "Google account cusub ayaa la sameeyay, si guul leh ayaadna u gashay.",
            "success"
        )

    else:

        flash(
            "Google login si guul leh ayuu u dhacay.",
            "success"
        )

    # ========================================================
    # DASHBOARD
    # ========================================================

    return redirect(
        url_for(
            "main.dashboard"
        )
    )

@bp.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():

    if request.method == 'POST':
        email = request.form.get('email')

        if not email:
            flash("Email waa mandatory!", "danger")
            return redirect(url_for('main.forgot_password'))

        user = mongo.db.users.find_one({"email": email})

        flash("If this email is registered, you will receive password reset instructions shortly.", "info")

        if not user:
            return redirect(url_for('main.forgot_password'))

        # Generate OTP
        otp_code = str(random.randint(100000, 999999))

        # ✅ SAVE IN SESSION (IMPORTANT FIX)
        session['forgot_password_email'] = email
        session['forgot_password_otp'] = otp_code
        session['otp_created_at'] = datetime.now(pytz.timezone("Africa/Nairobi")).isoformat()

        try:
            send_otp_email(
                user_email=email,
                otp_code=otp_code,
                username=user.get("username")
            )

            flash("OTP sent to your email. Please check your inbox.", "success")

        except Exception as e:
            flash(f"Failed to send OTP email. ({str(e)})", "danger")

        return redirect(url_for('main.forgot_password_verify_otp'))

    return render_template('backend/auth/auth-reset-creative.html')


def send_otp_email(user_email, otp_code, username, reset_link=None,
                   sender_name=None, sender_email=None):

    try:
        # Defaults
        group_name = "My App"
        system_name = "My System"
        email_support = "support@example.com"

        # Current year
        current_year = datetime.now(pytz.timezone("Africa/Nairobi")).year

        # Sender info (safe fallback)
        sender_email = sender_email or current_app.config.get("MAIL_USERNAME")
        sender_name = sender_name or group_name
        sender_full = f"{sender_name} <{sender_email}>"

        # =====================================
        # 🔥 AUTO RESET LINK (IMPORTANT FIX)
        # =====================================
        if not reset_link:
            reset_link = url_for(
                'main.forgot_password_verify_otp',
                otp=otp_code,
                email=user_email,
                _external=True
            )

        # Create message
        msg = Message(
            subject=f"{group_name} - OTP Verification Code",
            sender=sender_full,
            recipients=[user_email]
        )

        # HTML body
        msg.html = render_template(
            "backend/auth/auth-sms-verify.html",
            otp_code=otp_code,
            username=username,
            email=user_email,
            reset_link=reset_link,
            current_year=current_year,
            group_name=group_name,
            system_name=system_name,
            email_support=email_support
        )

        # Send email
        mail.send(msg)

        print("✅ OTP email sent successfully")

    except Exception as e:
        print(f"❌ Error sending OTP email: {str(e)}")
        raise

@bp.route('/forgot-password/verify-otp', methods=['GET', 'POST'])
def forgot_password_verify_otp():

    if current_user.is_authenticated:
        flash("You are already logged in.", "info")
        return redirect(url_for("main.dashboard"))

    # ===============================
    # 🔥 AUTO-FILL FROM EMAIL LINK
    # ===============================
    url_otp = request.args.get('otp')
    url_email = request.args.get('email')

    if url_email:
        session['forgot_password_email'] = url_email

    if url_otp:
        session['forgot_password_otp'] = url_otp

    # ===============================
    # SESSION CHECK
    # ===============================
    email = session.get('forgot_password_email')
    saved_otp = session.get('forgot_password_otp')
    otp_created_at = session.get('otp_created_at')

    if not email or not saved_otp:
        flash("Session expired. Please start the password reset again.", "error")
        return redirect(url_for('main.forgot_password'))

    # ===============================
    # POST VERIFY OTP
    # ===============================
    if request.method == 'POST':
        input_otp = request.form.get('otp_code')

        if not input_otp:
            flash("OTP is required!", "error")
            return redirect(url_for('main.forgot_password_verify_otp'))

        # OTP expiry check
        if otp_created_at:
            try:
                otp_time = datetime.fromisoformat(otp_created_at)
            except:
                session.clear()
                flash("Session error. Please request OTP again.", "error")
                return redirect(url_for('main.forgot_password'))

            current_time = datetime.now(pytz.timezone("Africa/Nairobi"))

            if otp_time.tzinfo is None:
                otp_time = pytz.timezone("Africa/Nairobi").localize(otp_time)

            if current_time - otp_time > timedelta(minutes=5):
                session.clear()
                flash("OTP expired. Please request a new password reset.", "error")
                return redirect(url_for('main.forgot_password'))

        # OTP validation
        if str(input_otp).strip() == str(saved_otp).strip():

            user = mongo.db.users.find_one({"email": email})

            if not user:
                flash("User not found for this email.", "error")
                return redirect(url_for('main.forgot_password'))

            session['forgot_password_verified_email'] = email

            session.pop('forgot_password_otp', None)
            session.pop('otp_created_at', None)

            flash("OTP verified successfully. Please change your password.", "success")
            return redirect(url_for('main.forgot_password_change_password'))

        else:
            flash("Invalid OTP. Please try again.", "error")
            return redirect(url_for('main.forgot_password_verify_otp'))

    # ===============================
    # GET PAGE RENDER (AUTO OTP PASS)
    # ===============================
    return render_template(
        'backend/auth/auth-verify-creative.html',
        email=email,
        auto_otp=url_otp
    )


@bp.route('/forgot-password/change-password', methods=['GET', 'POST'])
def forgot_password_change_password():

    # =========================
    # SESSION CHECK
    # =========================
    email = session.get('forgot_password_verified_email')

    if not email:
        flash("Session expired. Please start the password reset again.", "error")
        return redirect(url_for('main.forgot_password'))

    # =========================
    # POST (CHANGE PASSWORD)
    # =========================
    if request.method == 'POST':

        new_password = request.form.get('password')
        confirm_password = request.form.get('confirm_password')

        if not new_password or not confirm_password:
            flash("All fields are required!", "error")
            return redirect(url_for('main.forgot_password_change_password'))

        if new_password != confirm_password:
            flash("Passwords do not match!", "error")
            return redirect(url_for('main.forgot_password_change_password'))

        if len(new_password) < 6:
            flash("Password must be at least 6 characters!", "error")
            return redirect(url_for('main.forgot_password_change_password'))

        # =========================
        # HASH PASSWORD
        # =========================
        from werkzeug.security import generate_password_hash

        hashed_password = generate_password_hash(new_password)

        # =========================
        # UPDATE MONGO USER
        # =========================
        mongo.db.users.update_one(
            {"email": email},
            {"$set": {
                "password": hashed_password
            }}
        )

        # =========================
        # CLEAN SESSION
        # =========================
        session.pop('forgot_password_email', None)
        session.pop('forgot_password_verified_email', None)
        session.pop('forgot_password_otp', None)
        session.pop('otp_created_at', None)

        flash("Password changed successfully. Please login.", "success")
        return redirect(url_for('main.login'))

    # =========================
    # GET PAGE
    # =========================
    return render_template('backend/auth/auth-change-password.html', email=email)

