import os

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY")
    MONGODB_URI = os.environ.get("MONGODB_URI")
    MONGODB_DB = os.environ.get("MONGODB_DB", "tourist_safety")
    MONGODB_SERVER_SELECTION_TIMEOUT_MS = 5000
    UPLOAD_FOLDER = os.path.join(BASE_DIR, 'uploads')
    MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16MB max
    ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}
    # Google Maps is retained for map rendering. Do not replace this key.
    GOOGLE_MAPS_API_KEY = os.environ.get("GOOGLE_MAPS_API_KEY", "")
    # Geoapify supplies nearby-service data; its key stays on the server.
    GEOAPIFY_API_KEY = os.environ.get("GEOAPIFY_API_KEY", "")
