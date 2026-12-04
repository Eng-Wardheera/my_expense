
import os
import traceback
import logging
from datetime import datetime

import pytz
from app.personal_plan import now_local
import cloudinary

from dotenv import load_dotenv
from flask import (
    Flask,
    flash,
    redirect,
    render_template,
    url_for,
    request
)
from flask_cors import CORS
from flask_login import LoginManager, current_user
from authlib.integrations.flask_client import OAuth
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db, migrate, mail
from datetime import datetime
from zoneinfo import ZoneInfo


load_dotenv()

# --------------------------------------------------
# Global configuration
# --------------------------------------------------

login_manager = LoginManager()
oauth = OAuth()

google = None
github = None

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg"}

UPLOAD_FOLDER = "static/backend/uploads"

TIMEZONE = pytz.timezone("Africa/Mogadishu")



EAT = ZoneInfo("Africa/Mogadishu")

def now_eat():
    return datetime.now(EAT)


# --------------------------------------------------
# Cloudinary
# --------------------------------------------------

cloudinary.config(
    cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME"),
    api_key=os.getenv("CLOUDINARY_API_KEY"),
    api_secret=os.getenv("CLOUDINARY_API_SECRET"),
    secure=True
)


# --------------------------------------------------
# Settings helper
# --------------------------------------------------

def get_site_settings():
    """
    Reads the existing settings table from PostgreSQL.
    Returns None if the table has not yet been migrated.
    """

    try:
        inspector = db.inspect(db.engine)

        if "settings" not in inspector.get_table_names():
            return None

        result = db.session.execute(
            text("SELECT * FROM settings LIMIT 1")
        ).mappings().first()

        return dict(result) if result else None

    except SQLAlchemyError:
        db.session.rollback()
        logging.exception("Could not load site settings")
        return None


# --------------------------------------------------
# Create Flask application
# --------------------------------------------------

def create_app():

    app = Flask(
        __name__,
        template_folder="../templates",
        static_folder="../static"
    )

    # --------------------------------------------------
    # Security
    # --------------------------------------------------

    secret_key = os.getenv("SECRET_KEY")

    if not secret_key:
        raise RuntimeError(
            "SECRET_KEY environment variable is missing"
        )

    app.config.update(
        SECRET_KEY=secret_key,
        DEBUG=False,
        PROPAGATE_EXCEPTIONS=False,
        MAX_CONTENT_LENGTH=16 * 1024 * 1024
    )

    # --------------------------------------------------
    # PostgreSQL / Neon
    # --------------------------------------------------

    database_url = os.getenv("DATABASE_URL")

    if database_url:
        if database_url.startswith("postgres://"):
            database_url = database_url.replace(
                "postgres://",
                "postgresql+psycopg://",
                1
            )
        elif database_url.startswith("postgresql://"):
            database_url = database_url.replace(
                "postgresql://",
                "postgresql+psycopg://",
                1
            )

    app.config["SQLALCHEMY_DATABASE_URI"] = database_url


    app.config.update(
        SQLALCHEMY_DATABASE_URI=database_url,
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SQLALCHEMY_ENGINE_OPTIONS={
            "pool_pre_ping": True,
            "pool_recycle": 300,
            "pool_size": 5,
            "max_overflow": 10,
            "connect_args": {
                "connect_timeout": 10
            }
        },
        UPLOAD_FOLDER=UPLOAD_FOLDER
    )

    db.init_app(app)
    migrate.init_app(app, db)

    # --------------------------------------------------
    # Flask Mail
    # --------------------------------------------------

    app.config.update(
        MAIL_SERVER=os.getenv(
            "MAIL_SERVER",
            "smtp.gmail.com"
        ),
        MAIL_PORT=int(
            os.getenv("MAIL_PORT", "587")
        ),
        MAIL_USE_TLS=os.getenv(
            "MAIL_USE_TLS", "True"
        ).lower() == "true",
        MAIL_USE_SSL=os.getenv(
            "MAIL_USE_SSL", "False"
        ).lower() == "true",
        MAIL_USERNAME=os.getenv("MAIL_USERNAME"),
        MAIL_PASSWORD=os.getenv("MAIL_PASSWORD"),
        MAIL_DEFAULT_SENDER=(
            os.getenv("MAIL_DEFAULT_SENDER")
            or os.getenv("MAIL_USERNAME")
        ),
        PUBLIC_BASE_URL=os.getenv(
            "APP_BASE_URL", ""
        ).rstrip("/")
    )

    mail.init_app(app)

    # --------------------------------------------------
    # CORS
    # --------------------------------------------------

    port = int(os.getenv("PORT", 7000))

    frontend_origin = os.getenv(
        "FRONTEND_ORIGIN",
        f"http://127.0.0.1:{port}"
    )

    CORS(
        app,
        resources={
            r"/*": {
                "origins": frontend_origin
            }
        },
        supports_credentials=True
    )

    # --------------------------------------------------
    # OAuth
    # --------------------------------------------------

    oauth.init_app(app)

    global google, github

    google = oauth.register(
        name="google",
        client_id=os.getenv("GOOGLE_OAUTH_CLIENT_ID"),
        client_secret=os.getenv("GOOGLE_OAUTH_CLIENT_SECRET"),
        server_metadata_url=(
            "https://accounts.google.com/"
            ".well-known/openid-configuration"
        ),
        client_kwargs={
            "scope": "openid email profile"
        }
    )

    github = oauth.register(
        name="github",
        client_id=os.getenv("GITHUB_CLIENT_ID"),
        client_secret=os.getenv("GITHUB_CLIENT_SECRET"),
        access_token_url=(
            "https://github.com/login/oauth/access_token"
        ),
        authorize_url=(
            "https://github.com/login/oauth/authorize"
        ),
        api_base_url="https://api.github.com/",
        client_kwargs={
            "scope": "user:email"
        }
    )

    # --------------------------------------------------
    # Login Manager
    # --------------------------------------------------

    login_manager.init_app(app)
    login_manager.login_view = "main.login"
    login_manager.login_message = (
        "Fadlan marka hore soo gal nidaamka."
    )

    # --------------------------------------------------
    # Template filters
    # --------------------------------------------------

    @app.template_filter("getattr")
    def getattr_filter(obj, name):
        if isinstance(obj, dict):
            return obj.get(name)

        return getattr(obj, name, None)

    @app.template_filter("datetimeformat_input")
    def datetimeformat_input(value):
        if not value:
            return ""

        return value.strftime("%Y-%m-%dT%H:%M")

    @app.template_filter("datetimeformat_input_dateOnly")
    def datetimeformat_input_dateOnly(value):
        if not value:
            return ""

        return value.strftime("%Y-%m-%d")

    @app.template_filter("time_since")
    def time_since_filter(seconds):

        seconds = int(seconds or 0)

        intervals = (
            ("month", 2592000),
            ("week", 604800),
            ("day", 86400),
            ("hour", 3600),
            ("minute", 60),
            ("second", 1),
        )

        for name, count in intervals:

            value = seconds // count

            if value:
                return (
                    f"{value} {name}"
                    f"{'s' if value > 1 else ''} ago"
                )

        return "just now"

    # --------------------------------------------------
    # Context processors
    # --------------------------------------------------

    @app.context_processor
    def inject_year():
        return {
            "current_year": now_local().year
        }

    @app.context_processor
    def inject_settings():
        return {
            "settings": get_site_settings()
        }

    # --------------------------------------------------
    # Import SQLAlchemy models
    # --------------------------------------------------

    # IMPORTANT:
    # Import every model here so Flask-Migrate can discover
    # all tables and relationships.

    from app.modal import User

    # Import the rest of your SQLAlchemy models here.
    # Example:
    # from app.models import (
    #     Transaction,
    #     Person,
    #     PersonOpeningTransaction,
    #     YearlyRate,
    #     PersonalTimeline,
    #     UserSession
    # )

    # --------------------------------------------------
    # User loader - PostgreSQL
    # --------------------------------------------------

    @login_manager.user_loader
    def load_user(user_id):

        try:
            # Assumes User.id is an integer primary key.
            return db.session.get(User, int(user_id))

        except (ValueError, TypeError):
            return None

        except SQLAlchemyError:
            db.session.rollback()
            logging.exception("User loading failed")
            return None

    # --------------------------------------------------
    # Main blueprint
    # --------------------------------------------------

    from app.routes import bp

    app.register_blueprint(bp)

    # --------------------------------------------------
    # Personal Timeline
    # --------------------------------------------------

   

    # --------------------------------------------------
    # 404 Error Handler
    # --------------------------------------------------

    @app.errorhandler(404)
    def not_found_error(error):

        return render_template(
            "backend/errors/auth-404-creative.html",
            settings=get_site_settings()
        ), 404

    # --------------------------------------------------
    # 500 Error Handler
    # --------------------------------------------------

    @app.errorhandler(500)
    def internal_error(error):

        current_time = now_local().strftime(
            "%Y-%m-%d %H:%M:%S"
        )

        user_info = (
            current_user.username
            if current_user.is_authenticated
            else "Guest"
        )

        error_message = str(error)

        error_trace = (
            traceback.format_exc()
            if app.debug
            else None
        )

        db.session.rollback()

        return render_template(
            "backend/errors/auth-500-creative.html",
            settings=get_site_settings(),
            time=current_time,
            user=user_info,
            url=request.url,
            message=error_message,
            trace=error_trace,
            debug=app.debug
        ), 500

    # --------------------------------------------------
    # Unauthorized Handler
    # --------------------------------------------------

    @login_manager.unauthorized_handler
    def unauthorized():

        flash(
            "Fadlan marka hore soo gal nidaamka.",
            "warning"
        )

        return redirect(url_for("main.login"))

    # --------------------------------------------------
    # Database health check
    # --------------------------------------------------

    @app.get("/health/database")
    def database_health():

        try:
            db.session.execute(text("SELECT 1"))

            return {
                "status": "success",
                "database": "PostgreSQL",
                "connected": True
            }, 200

        except SQLAlchemyError:
            db.session.rollback()

            logging.exception(
                "PostgreSQL health check failed"
            )

            return {
                "status": "error",
                "database": "PostgreSQL",
                "connected": False
            }, 503

    return app
