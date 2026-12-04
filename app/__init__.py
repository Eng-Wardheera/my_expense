
import os
import logging
import traceback
from datetime import datetime
from zoneinfo import ZoneInfo

import cloudinary
from dotenv import load_dotenv

from flask import (
    Flask,
    flash,
    redirect,
    render_template,
    render_template_string,
    request,
    url_for,
    current_app,
)

from flask_cors import CORS
from flask_login import (
    LoginManager,
    current_user,
)
from authlib.integrations.flask_client import OAuth
from jinja2 import TemplateNotFound

from app.extensions import db, mail, migrate


# ============================================================
# ENVIRONMENT
# ============================================================

load_dotenv()

BASE_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..")
)

TEMPLATE_DIR = os.path.join(BASE_DIR, "templates")
STATIC_DIR = os.path.join(BASE_DIR, "static")

TIMEZONE_NAME = "Africa/Mogadishu"
TIMEZONE = ZoneInfo(TIMEZONE_NAME)

EAT = TIMEZONE

UPLOAD_FOLDER = os.path.join(
    STATIC_DIR,
    "backend",
    "uploads",
)

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg"}

MAX_RETRIES = 5


# ============================================================
# EXTENSIONS
# ============================================================

login_manager = LoginManager()
oauth = OAuth()

google = None
github = None


# ============================================================
# TIME HELPERS
# ============================================================

def now_local():
    return datetime.now(TIMEZONE)


def now_eat():
    return now_local()


# ============================================================
# DATABASE URL - POSTGRESQL ONLY
# ============================================================

def get_database_url():

    database_url = (
        os.getenv("DATABASE_URL")
        or os.getenv("POSTGRES_URL")
        or os.getenv("DATABASE_URL_UNPOOLED")
        or os.getenv("POSTGRES_URL_NON_POOLING")
    )

    if not database_url:
        raise RuntimeError(
            "DATABASE_URL is missing from environment variables."
        )

    database_url = database_url.strip()

    if database_url.startswith("postgres://"):
        database_url = database_url.replace(
            "postgres://",
            "postgresql+psycopg://",
            1,
        )

    elif database_url.startswith("postgresql://"):
        database_url = database_url.replace(
            "postgresql://",
            "postgresql+psycopg://",
            1,
        )

    elif database_url.startswith("postgresql+psycopg2://"):
        database_url = database_url.replace(
            "postgresql+psycopg2://",
            "postgresql+psycopg://",
            1,
        )

    return database_url


# ============================================================
# CLOUDINARY
# ============================================================


def configure_cloudinary():

    cloud_name = os.getenv("CLOUDINARY_CLOUD_NAME")
    api_key = os.getenv("CLOUDINARY_API_KEY")
    api_secret = os.getenv("CLOUDINARY_API_SECRET")

    if all([cloud_name, api_key, api_secret]):

        cloudinary.config(
            cloud_name=cloud_name,
            api_key=api_key,
            api_secret=api_secret,
            secure=True,
        )

        logging.info("Cloudinary configured successfully.")

    else:
        logging.warning(
            "Cloudinary credentials are incomplete."
        )

# ============================================================
# OAUTH
# ============================================================

def configure_oauth(app):

    global google, github

    oauth.init_app(app)

    google = None
    github = None

    google_id = os.getenv("GOOGLE_OAUTH_CLIENT_ID")
    google_secret = os.getenv("GOOGLE_OAUTH_CLIENT_SECRET")

    if google_id and google_secret:

        google = oauth.register(
            name="google",
            client_id=google_id,
            client_secret=google_secret,
            server_metadata_url=(
                "https://accounts.google.com/"
                ".well-known/openid-configuration"
            ),
            client_kwargs={
                "scope": "openid email profile"
            },
        )

    github_id = os.getenv("GITHUB_CLIENT_ID")
    github_secret = os.getenv("GITHUB_CLIENT_SECRET")

    if github_id and github_secret:

        github = oauth.register(
            name="github",
            client_id=github_id,
            client_secret=github_secret,
            access_token_url=(
                "https://github.com/login/oauth/access_token"
            ),
            authorize_url=(
                "https://github.com/login/oauth/authorize"
            ),
            api_base_url="https://api.github.com/",
            client_kwargs={
                "scope": "user:email"
            },
        )


# ============================================================
# TEMPLATE FILTERS
# ============================================================

def datetimeformat_input(value):

    if not value:
        return ""

    try:

        if isinstance(value, str):
            value = datetime.fromisoformat(
                value.replace("Z", "+00:00")
            )

        if value.tzinfo is None:
            value = value.replace(tzinfo=TIMEZONE)

        return value.astimezone(
            TIMEZONE
        ).strftime("%Y-%m-%dT%H:%M")

    except (ValueError, TypeError, AttributeError):
        return ""


def datetimeformat_input_dateOnly(value):

    if not value:
        return ""

    try:

        if isinstance(value, str):
            value = datetime.fromisoformat(
                value.replace("Z", "+00:00")
            )

        return value.strftime("%Y-%m-%d")

    except (ValueError, TypeError, AttributeError):
        return ""


def time_since(value):

    if not value:
        return ""

    try:

        if isinstance(value, str):
            value = datetime.fromisoformat(
                value.replace("Z", "+00:00")
            )

        if value.tzinfo is None:
            value = value.replace(tzinfo=TIMEZONE)

        seconds = int(
            (now_local() - value.astimezone(TIMEZONE))
            .total_seconds()
        )

        if seconds < 60:
            return "Just now"

        if seconds < 3600:
            return f"{seconds // 60} minutes ago"

        if seconds < 86400:
            return f"{seconds // 3600} hours ago"

        if seconds < 604800:
            return f"{seconds // 86400} days ago"

        return value.strftime("%d %b %Y")

    except (ValueError, TypeError, AttributeError):
        return ""


# ============================================================
# ERROR TEMPLATE FALLBACK
# ============================================================

def render_error_template(
    template_name,
    status_code,
    title,
    message,
):

    try:

        return render_template(
            template_name,
            error_code=status_code,
            error_title=title,
            error_message=message,
            settings=None,
        ), status_code

    except TemplateNotFound:

        html = """
        <!DOCTYPE html>
        <html lang="en">
        <head>
            <meta charset="UTF-8">
            <meta name="viewport"
                  content="width=device-width, initial-scale=1">

            <title>{{ error_code }} - Maareeye</title>

            <style>
                * { box-sizing: border-box; }

                body {
                    margin: 0;
                    min-height: 100vh;
                    display: grid;
                    place-items: center;
                    padding: 20px;
                    background: #f4f6fb;
                    color: #172554;
                    font-family: Arial, sans-serif;
                }

                .container {
                    max-width: 520px;
                    width: 100%;
                    padding: 45px 30px;
                    text-align: center;
                    background: white;
                    border-radius: 18px;
                    box-shadow: 0 12px 40px rgba(0,0,0,.08);
                }

                h1 {
                    margin: 0;
                    font-size: 76px;
                    color: #06245f;
                }

                p {
                    color: #64748b;
                    line-height: 1.7;
                }

                a {
                    display: inline-block;
                    margin-top: 20px;
                    padding: 12px 25px;
                    color: white;
                    background: #06245f;
                    border-radius: 9px;
                    text-decoration: none;
                }
            </style>
        </head>

        <body>
            <div class="container">
                <h1>{{ error_code }}</h1>
                <h2>{{ error_title }}</h2>
                <p>{{ error_message }}</p>
                <a href="/">Go to Homepage</a>
            </div>
        </body>
        </html>
        """

        return render_template_string(
            html,
            error_code=status_code,
            error_title=title,
            error_message=message,
        ), status_code


# ============================================================
# APPLICATION FACTORY
# ============================================================

def create_app(config_object=None):

    app = Flask(
        __name__,
        template_folder=TEMPLATE_DIR,
        static_folder=STATIC_DIR,
        static_url_path="/static",
    )

    # --------------------------------------------------------
    # BASIC CONFIGURATION
    # --------------------------------------------------------

    secret_key = os.getenv("SECRET_KEY")

    if not secret_key:
        raise RuntimeError(
            "SECRET_KEY environment variable is missing."
        )

    app.config.update(

        SECRET_KEY=secret_key,

        DEBUG=False,
        TESTING=False,
        PROPAGATE_EXCEPTIONS=False,

        MAX_CONTENT_LENGTH=16 * 1024 * 1024,

        UPLOAD_FOLDER=UPLOAD_FOLDER,

        TIMEZONE=TIMEZONE_NAME,

        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",

        SESSION_COOKIE_SECURE=(
            os.getenv("COOKIE_SECURE", "false").lower()
            == "true"
        ),

        PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 30,

        PUBLIC_BASE_URL=os.getenv(
            "APP_BASE_URL", ""
        ).rstrip("/"),
    )

    if config_object:
        app.config.from_object(config_object)

    os.makedirs(UPLOAD_FOLDER, exist_ok=True)

    # --------------------------------------------------------
    # POSTGRESQL
    # --------------------------------------------------------

    app.config["SQLALCHEMY_DATABASE_URI"] = (
        get_database_url()
    )

    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {

        "pool_pre_ping": True,

        "pool_recycle": 300,

        "pool_size": 2,

        "max_overflow": 0,

        "connect_args": {
            "connect_timeout": 10,
        },
    }

    # --------------------------------------------------------
    # DATABASE EXTENSIONS
    # --------------------------------------------------------

    db.init_app(app)

    migrate.init_app(
        app,
        db,
    )

    # --------------------------------------------------------
    # MAIL
    # --------------------------------------------------------

    app.config.update(

        MAIL_SERVER=os.getenv(
            "MAIL_SERVER",
            "smtp.gmail.com",
        ),

        MAIL_PORT=int(
            os.getenv("MAIL_PORT", "587")
        ),

        MAIL_USE_TLS=(
            os.getenv("MAIL_USE_TLS", "true").lower()
            == "true"
        ),

        MAIL_USE_SSL=(
            os.getenv("MAIL_USE_SSL", "false").lower()
            == "true"
        ),

        MAIL_USERNAME=os.getenv("MAIL_USERNAME"),

        MAIL_PASSWORD=os.getenv("MAIL_PASSWORD"),

        MAIL_DEFAULT_SENDER=(
            os.getenv("MAIL_DEFAULT_SENDER")
            or os.getenv("MAIL_USERNAME")
        ),
    )

    mail.init_app(app)

    # --------------------------------------------------------
    # CORS
    # --------------------------------------------------------

    cors_raw = os.getenv("CORS_ORIGINS", "").strip()

    if cors_raw:

        cors_origins = [
            origin.strip()
            for origin in cors_raw.split(",")
            if origin.strip()
        ]

    else:

        cors_origins = [
            "http://localhost:7000",
            "http://127.0.0.1:7000",
        ]

    CORS(
        app,
        resources={
            r"/api/*": {
                "origins": cors_origins,
            }
        },
        supports_credentials=True,
    )

    # --------------------------------------------------------
    # CLOUDINARY
    # --------------------------------------------------------

    configure_cloudinary()

    # --------------------------------------------------------
    # OAUTH
    # --------------------------------------------------------

    configure_oauth(app)

    # --------------------------------------------------------
    # LOGIN MANAGER
    # --------------------------------------------------------

    login_manager.init_app(app)

    login_manager.login_message = (
        "Fadlan marka hore gal account-kaaga."
    )

    login_manager.login_message_category = "warning"

    # --------------------------------------------------------
    # MAIN BLUEPRINT
    # --------------------------------------------------------

    from app.routes import bp

    app.register_blueprint(bp)

    # --------------------------------------------------------
    # DETECT REAL LOGIN ENDPOINT
    # --------------------------------------------------------

    login_endpoint = None

    for rule in app.url_map.iter_rules():

        if (
            rule.rule.rstrip("/") == "/login"
            and "GET" in rule.methods
        ):

            login_endpoint = rule.endpoint
            break

    if login_endpoint:

        login_manager.login_view = login_endpoint

        app.logger.info(
            "Login endpoint detected: %s",
            login_endpoint,
        )

    else:

        login_manager.login_view = None

        app.logger.error(
            "No GET /login route is registered."
        )

    # --------------------------------------------------------
    # USER MODEL
    # --------------------------------------------------------

    # IMPORTANT:
    # This assumes your SQLAlchemy User model is in app.modal.
    # If your actual file is app/model.py, change this import.

    from app.modal import User

    # --------------------------------------------------------
    # USER LOADER - POSTGRESQL
    # --------------------------------------------------------

    @login_manager.user_loader
    def load_user(user_id):

        try:

            user_id = int(user_id)

            return db.session.get(
                User,
                user_id,
            )

        except (ValueError, TypeError):
            return None

        except Exception:

            app.logger.exception(
                "PostgreSQL user loader failed."
            )

            db.session.rollback()

            return None

    # --------------------------------------------------------
    # TEMPLATE FILTERS
    # --------------------------------------------------------

    app.jinja_env.filters[
        "datetimeformat_input"
    ] = datetimeformat_input

    app.jinja_env.filters[
        "datetimeformat_input_dateOnly"
    ] = datetimeformat_input_dateOnly

    app.jinja_env.filters[
        "time_since"
    ] = time_since

    # --------------------------------------------------------
    # GLOBAL TEMPLATE CONTEXT
    # --------------------------------------------------------

    @app.context_processor
    def inject_global_context():

        return {
            "current_year": now_local().year,
            "now_local": now_local,
            "app_timezone": TIMEZONE_NAME,
            "EAT": TIMEZONE,
            "settings": None,
        }

    # --------------------------------------------------------
    # PERSONAL TIMELINE
    # --------------------------------------------------------

   

    # --------------------------------------------------------
    # 404 ERROR
    # --------------------------------------------------------

    @app.errorhandler(404)
    def not_found_error(error):

        return render_error_template(
            "backend/errors/auth-404-creative.html",
            404,
            "Page Not Found",
            "The page you are looking for does not exist.",
        )

    # --------------------------------------------------------
    # 500 ERROR
    # --------------------------------------------------------

    @app.errorhandler(500)
    def internal_error(error):

        db.session.rollback()

        current_time = now_local().strftime(
            "%Y-%m-%d %H:%M:%S"
        )

        user_info = (
            getattr(current_user, "username", "Guest")
            if current_user.is_authenticated
            else "Guest"
        )

        error_message = str(error)

        error_trace = (
            traceback.format_exc()
            if app.debug
            else None
        )

        app.logger.error(
            "Internal server error at %s | User: %s | URL: %s | Error: %s",
            current_time,
            user_info,
            request.url,
            error_message,
        )

        return render_error_template(
            "backend/errors/auth-500-creative.html",
            500,
            "Internal Server Error",
            "Something went wrong. Please try again later.",
        )

    # --------------------------------------------------------
    # UNAUTHORIZED HANDLER
    # --------------------------------------------------------

    @login_manager.unauthorized_handler
    def unauthorized():

        flash(
            "Fadlan marka hore soo gal nidaamka.",
            "warning",
        )

        if login_endpoint:

            return redirect(
                url_for(
                    login_endpoint,
                    next=request.url,
                )
            )

        return (
            "Login route is not registered. "
            "Please configure GET /login.",
            401,
        )

    # --------------------------------------------------------
    # ROUTE DIAGNOSTICS
    # --------------------------------------------------------

    app.logger.info(
        "========== REGISTERED ROUTES =========="
    )

    for rule in app.url_map.iter_rules():

        app.logger.info(
            "Endpoint: %-35s URL: %-35s Methods: %s",
            rule.endpoint,
            rule.rule,
            sorted(rule.methods),
        )

    app.logger.info(
        "========================================"
    )

    # --------------------------------------------------------
    # STARTUP LOGGING
    # --------------------------------------------------------

    app.logger.setLevel(logging.INFO)

    app.logger.info(
        "Maareeye initialized successfully."
    )

    app.logger.info(
        "Database: PostgreSQL"
    )

    app.logger.info(
        "Timezone: %s",
        TIMEZONE_NAME,
    )

    return app
