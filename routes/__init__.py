"""Blueprint registration package."""

from routes.admin import admin_bp
from routes.certificates import certificates_bp
from routes.community import community_bp
from routes.events import events_bp
from routes.main import main_bp
from routes.membership import membership_bp


def register_blueprints(app) -> None:
    """Attach all public and admin blueprints to the Flask application."""
    app.register_blueprint(main_bp)
    app.register_blueprint(events_bp)
    app.register_blueprint(community_bp)
    app.register_blueprint(certificates_bp)
    app.register_blueprint(membership_bp)
    app.register_blueprint(admin_bp)
