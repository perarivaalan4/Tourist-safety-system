import logging
import os
import secrets
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, Response, abort, jsonify, render_template, request, session
from flask_login import LoginManager
from pymongo.errors import ConnectionFailure

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from .config import Config
from .models import User, db
from .routes import main


def create_app():
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config.from_object(Config)
    is_production = os.environ.get(
        "APP_ENV", os.environ.get("FLASK_ENV", "development")
    ).lower() == "production"
    logging.basicConfig(
        level=logging.INFO if is_production else logging.DEBUG,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    for logger_name in (
        "pymongo",
        "pymongo.topology",
        "pymongo.serverSelection",
        "pymongo.connection",
    ):
        logging.getLogger(logger_name).setLevel(logging.WARNING)

    if not app.config.get("SECRET_KEY"):
        if is_production:
            raise RuntimeError("SECRET_KEY must be set in production.")
        app.config["SECRET_KEY"] = secrets.token_hex(32)
        logging.warning("Using an ephemeral development SECRET_KEY; set SECRET_KEY in .env.")

    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    db.init_app(app)

    login_manager = LoginManager()
    login_manager.login_view = "main.login"
    login_manager.login_message = "Please login to access this page."
    login_manager.login_message_category = "warning"
    login_manager.init_app(app)

    @login_manager.user_loader
    def load_user(user_id):
        try:
            return User.objects(id=int(user_id)).first()
        except (TypeError, ValueError):
            return None

    app.register_blueprint(main)

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Referrer-Policy", "strict-origin-when-cross-origin"
        )
        response.headers.setdefault(
            "Permissions-Policy", "geolocation=(self), camera=(), microphone=()"
        )
        if app.config.get("SESSION_COOKIE_SECURE"):
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )
        return response

    import hmac

    @app.errorhandler(ConnectionFailure)
    def handle_mongodb_connection_failure(error):
        app.logger.warning(
            "MongoDB request failed (%s). Check Atlas cluster status, Network Access, and database-user configuration.",
            type(error).__name__,
        )
        message = (
            "SAFORA cannot reach its database right now. Check MongoDB Atlas "
            "cluster status, Network Access, and database-user configuration, "
            "then retry."
        )
        if request.is_json or request.path.startswith("/api/"):
            return jsonify({"error": message}), 503
        return Response(
            "<!doctype html><html lang=\"en\"><meta charset=\"utf-8\">"
            "<title>Database temporarily unavailable</title>"
            "<main style=\"font:16px system-ui;max-width:42rem;margin:10vh auto;padding:2rem\">"
            "<h1>Database temporarily unavailable</h1>"
            "<p>SAFORA cannot reach MongoDB Atlas right now. Check the cluster, "
            "Network Access allowlist, and database-user configuration, then retry.</p>"
            "</main></html>",
            status=503,
            mimetype="text/html",
        )

    @app.before_request
    def protect_state_changes():
        if request.method in {"GET", "HEAD", "OPTIONS", "TRACE"}:
            return
        expected = session.get("_csrf_token")
        supplied = request.headers.get("X-CSRFToken") or request.form.get("csrf_token")
        if not expected or not supplied or not hmac.compare_digest(
            str(expected), str(supplied)
        ):
            abort(400, description="CSRF validation failed. Refresh the page and try again.")

    @app.before_request
    def reject_deactivated_accounts():
        from flask import flash, redirect, url_for
        from flask_login import current_user, logout_user

        if current_user.is_authenticated and not getattr(
            current_user, "is_active_user", True
        ):
            logout_user()
            if request.is_json or request.path.startswith("/api/"):
                return jsonify({"error": "This account has been deactivated."}), 403
            flash(
                "This account has been deactivated. Contact an administrator.",
                "danger",
            )
            return redirect(url_for("main.login"))

    @app.context_processor
    def inject_csrf_token():
        def csrf_token():
            token = session.get("_csrf_token")
            if not token:
                token = secrets.token_urlsafe(32)
                session["_csrf_token"] = token
            return token

        return {"csrf_token": csrf_token}

    @app.context_processor
    def inject_globals():
        from flask_login import current_user
        from .models import Notification

        unread = 0
        if current_user.is_authenticated:
            unread = Notification.query.filter_by(
                user_id=current_user.id, is_read=False
            ).count()
        return {
            "now": datetime.now(timezone.utc).replace(tzinfo=None),
            "unread_count": unread,
        }

    for code, title, message in (
        (400, "Bad request", "The request could not be processed. Please refresh and try again."),
        (403, "Access denied", "You do not have permission to view this resource."),
        (404, "Page not found", "The page or resource you requested does not exist."),
        (500, "Server error", "Something went wrong on our side. Please try again shortly."),
    ):
        def make_handler(error_code, error_title, error_message):
            def handler(error):
                if request.is_json or request.path.startswith("/api/"):
                    return jsonify(
                        {
                            "error": getattr(error, "description", None)
                            or error_message
                        }
                    ), error_code
                return render_template(
                    "error.html",
                    code=error_code,
                    title=error_title,
                    message=error_message,
                ), error_code

            return handler

        app.errorhandler(code)(make_handler(code, title, message))

    with app.app_context():
        try:
            db.create_all()
        except ConnectionFailure as exc:
            app.logger.warning(
                "MongoDB was unavailable during index initialization (%s). "
                "The app will start; MongoClient will keep monitoring and retrying.",
                type(exc).__name__,
            )
        if os.environ.get("SEED_DEMO_DATA", "0") == "1" and not is_production:
            try:
                seed_data()
            except ConnectionFailure as exc:
                app.logger.warning(
                    "Optional demo seeding skipped because MongoDB is unavailable (%s).",
                    type(exc).__name__,
                )

    return app


def seed_data():
    from .models import DangerZone, TouristPlace

    if TouristPlace.query.count() == 0:
        db.session.add_all(
            [
                TouristPlace(
                    name="Taj Mahal",
                    description="One of the Seven Wonders of the World, built by Mughal Emperor Shah Jahan.",
                    category="Heritage",
                    address="Dharmapuri, Forest Colony, Tajganj, Agra, UP 282001",
                    latitude=27.1751,
                    longitude=78.0421,
                    safety_score=92.0,
                    entry_fee="₹50 (Indians), ₹1100 (Foreigners)",
                    timing="Sunrise to Sunset (Closed Fri)",
                ),
                TouristPlace(
                    name="Gateway of India",
                    description="Iconic arch monument built during the British Raj in Mumbai.",
                    category="Monument",
                    address="Apollo Bandar, Colaba, Mumbai, MH 400001",
                    latitude=18.9220,
                    longitude=72.8347,
                    safety_score=88.0,
                    entry_fee="Free",
                    timing="24 Hours",
                ),
                TouristPlace(
                    name="Jaipur City Palace",
                    description="A complex of courtyards, gardens and buildings in the heart of Jaipur.",
                    category="Heritage",
                    address="Tulsi Marg, Gangori Bazaar, Jaipur, RJ 302002",
                    latitude=26.9258,
                    longitude=75.8237,
                    safety_score=90.0,
                    entry_fee="₹200",
                    timing="9:30 AM – 5:00 PM",
                ),
                TouristPlace(
                    name="Goa Beaches",
                    description="Famous beaches with golden sand and vibrant nightlife.",
                    category="Beach",
                    address="Calangute, North Goa, Goa 403516",
                    latitude=15.5493,
                    longitude=73.7523,
                    safety_score=75.0,
                    entry_fee="Free",
                    timing="24 Hours",
                ),
                TouristPlace(
                    name="Kerala Backwaters",
                    description="Network of lagoons and lakes lying parallel to the Arabian Sea coast.",
                    category="Nature",
                    address="Alleppey, Kerala 688001",
                    latitude=9.4981,
                    longitude=76.3388,
                    safety_score=85.0,
                    entry_fee="Varies",
                    timing="All Day",
                ),
                TouristPlace(
                    name="Mysore Palace",
                    description="Historical palace and royal residence, one of the largest palaces in India.",
                    category="Heritage",
                    address="Sayyaji Rao Rd, Agrahara, Mysuru, KA 570001",
                    latitude=12.3052,
                    longitude=76.6552,
                    safety_score=91.0,
                    entry_fee="₹70",
                    timing="10:00 AM – 5:30 PM",
                ),
                TouristPlace(
                    name="Varanasi Ghats",
                    description="Ancient city on the banks of the Ganges, one of the oldest living cities in the world.",
                    category="Spiritual",
                    address="Varanasi, Uttar Pradesh 221001",
                    latitude=25.3176,
                    longitude=82.9739,
                    safety_score=72.0,
                    entry_fee="Free",
                    timing="24 Hours",
                ),
                TouristPlace(
                    name="Qutub Minar",
                    description="UNESCO World Heritage Site, the tallest brick minaret in the world.",
                    category="Heritage",
                    address="Mehrauli, New Delhi 110030",
                    latitude=28.5244,
                    longitude=77.1855,
                    safety_score=89.0,
                    entry_fee="₹35 (Indians), ₹550 (Foreigners)",
                    timing="7:00 AM – 5:00 PM",
                ),
            ]
        )

    if DangerZone.query.count() == 0:
        db.session.add_all(
            [
                DangerZone(
                    name="High Crime Area - Zone A",
                    description="High theft and scam reports in this area.",
                    latitude=28.6139,
                    longitude=77.2090,
                    radius=800,
                    risk_level="high",
                ),
                DangerZone(
                    name="Flood Prone Area",
                    description="Area prone to flooding during monsoon season.",
                    latitude=19.0760,
                    longitude=72.8777,
                    radius=1200,
                    risk_level="medium",
                ),
                DangerZone(
                    name="Restricted Forest Zone",
                    description="Restricted wildlife area. Do not enter.",
                    latitude=15.4909,
                    longitude=73.8278,
                    radius=2000,
                    risk_level="high",
                ),
            ]
        )

    db.session.commit()


def register_cli(app):
    import click

    @app.cli.command("create-admin")
    def create_admin_command():
        """Create an administrator account interactively."""
        email = click.prompt("Admin email").strip().lower()
        name = click.prompt("Admin name").strip()
        phone = click.prompt("Phone number", default="")
        password = click.prompt(
            "Password (minimum 12 characters)",
            hide_input=True,
            confirmation_prompt=fit True,
        )
        if len(password) < 12:
            raise click.ClickException("Password must contain at least 12 characters.")
        if User.query.filter_by(email=email).first():
            raise click.ClickException("An account with this email already exists.")
        user = User(name=name, email=email, phone=phone, role="admin", is_active_user=True)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        click.echo("Administrator created successfully.")
