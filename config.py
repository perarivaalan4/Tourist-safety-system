import os

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

class Config:
    SECRET_KEY = 'sih2025-tourist-safety-secret-key-ultra-secure'
    SQLALCHEMY_DATABASE_URI = 'sqlite:///' + os.path.join(BASE_DIR, 'database.db')
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    UPLOAD_FOLDER = os.path.join(BASE_DIR, 'uploads')
    MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16MB max
    ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}
    # Google Maps is retained for map rendering. Do not replace this key.
    GOOGLE_MAPS_API_KEY = "AIzaSyB0iZb1P6qLdxI4efbmiRQNuzY94AMGQUA"
    # Geoapify supplies nearby-service data; its key stays on the server.
    GEOAPIFY_API_KEY = os.environ.get("GEOAPIFY_API_KEY", "b644a24411e844708d596ad66e4d3595")
