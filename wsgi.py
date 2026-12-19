"""WSGI entry point for production servers (e.g. Waitress, Gunicorn)."""
from app import app

__all__ = ["app"]
