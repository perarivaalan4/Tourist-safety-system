from datetime import datetime, timezone

def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)
import re

import mongoengine
from flask import abort
from flask_login import UserMixin
from mongoengine import (
    BooleanField,
    DateTimeField,
    DictField,
    Document,
    FloatField,
    IntField,
    ListField,
    StringField,
)
from pymongo import ReturnDocument
from werkzeug.security import check_password_hash, generate_password_hash


class QueryProxy:
    def __init__(self, model, queryset=None):
        self.model = model
        self.queryset = queryset if queryset is not None else model.objects

    def filter_by(self, **criteria):
        return QueryProxy(self.model, self.queryset.filter(**criteria))

    def search(self, value, *fields):
        expression = re.escape(value)
        conditions = [
            {field: {"$regex": expression, "$options": "i"}}
            for field in fields
        ]
        return QueryProxy(
            self.model,
            self.queryset.filter(__raw__={"$or": conditions}),
        )

    def order_by(self, *fields):
        return QueryProxy(self.model, self.queryset.order_by(*fields))

    def limit(self, count):
        return QueryProxy(self.model, self.queryset.limit(count))

    def all(self):
        return list(self.queryset)

    def first(self):
        return self.queryset.first()

    def count(self):
        return self.queryset.count()

    def get_or_404(self, identifier):
        item = self.model.objects(id=identifier).first()
        if item is None:
            abort(404)
        return item


class QueryManager:
    def __get__(self, instance, owner):
        return QueryProxy(owner)


class MongoSession:
    def add(self, document):
        document.save()

    def add_all(self, documents):
        for document in documents:
            document.save()

    def delete(self, document):
        model_name = document.__class__.__name__
        if model_name == "User":
            for child in (
                LiveLocation, CurrentLocation, SOSAlert, Incident, EmergencyContact, Review,
                Favourite, TravelHistory, Notification, SupportRequest,
            ):
                child.objects(user_id=document.id).delete()
            Notification.objects(related_user_id=document.id).delete()
        elif model_name == "TouristPlace":
            for child in (Review, Favourite, TravelHistory):
                child.objects(place_id=document.id).delete()
        document.delete()

    def commit(self):
        # MongoDB writes are persisted by save/delete rather than a later commit.
        return None


class MongoDatabase:
    def __init__(self):
        self.session = MongoSession()
        self.client = None

    def init_app(self, app):
        uri = app.config.get("MONGODB_URI")
        if not uri:
            raise RuntimeError(
                "MONGODB_URI is required. Set it in the environment or .env file."
            )
        self.client = mongoengine.connect(
            db=app.config["MONGODB_DB"],
            host=uri,
            alias="default",
            serverSelectionTimeoutMS=app.config.get(
                "MONGODB_SERVER_SELECTION_TIMEOUT_MS", 10000
            ),
            connectTimeoutMS=app.config.get("MONGODB_CONNECT_TIMEOUT_MS", 10000),
            socketTimeoutMS=app.config.get("MONGODB_SOCKET_TIMEOUT_MS", 20000),
            waitQueueTimeoutMS=app.config.get(
                "MONGODB_WAIT_QUEUE_TIMEOUT_MS", 10000
            ),
            maxPoolSize=app.config.get("MONGODB_MAX_POOL_SIZE", 50),
            minPoolSize=0,
            retryReads=True,
            appName="SAFORA",
        )

    def create_all(self):
        for model in DOCUMENT_MODELS:
            model.ensure_indexes()


db = MongoDatabase()


class BaseDocument(Document):
    id = IntField(primary_key=True)
    query = QueryManager()

    meta = {"abstract": True}

    def save(self, *args, **kwargs):
        if self.id is None:
            collection = mongoengine.get_db().get_collection("_sequences")
            sequence = collection.find_one_and_update(
                {"_id": self._get_collection_name()},
                {"$inc": {"value": 1}},
                upsert=True,
                return_document=ReturnDocument.AFTER,
            )
            self.id = sequence["value"]
        return super().save(*args, **kwargs)


class User(UserMixin, BaseDocument):
    meta = {"collection": "users"}

    name = StringField(required=True, max_length=100)
    email = StringField(required=True, unique=True, max_length=120)
    phone = StringField(max_length=20)
    password_hash = StringField(required=True, max_length=256)
    role = StringField(default="tourist", max_length=10)
    is_active_user = BooleanField(default=True)
    profile_pic = StringField(default="default.png", max_length=255)
    created_at = DateTimeField(default=utcnow)
    last_seen = DateTimeField(default=utcnow)
    last_lat = FloatField()
    last_lng = FloatField()
    zone_ids = ListField()
    last_location_at = DateTimeField()
    notification_preferences = DictField(default=lambda: {
        "safety": True,
        "sos": True,
        "general": True,
    })
    location_sharing_enabled = BooleanField(default=True)
    accessibility_preferences = DictField(default=lambda: {
        "text_size": "normal",
        "high_contrast": False,
    })

    @property
    def is_active(self):
        # Flask-Login checks this property before creating an authenticated session.
        return bool(self.is_active_user)

    @property
    def locations(self):
        return LiveLocation.objects(user_id=self.id)

    @property
    def sos_alerts(self):
        return SOSAlert.objects(user_id=self.id)

    @property
    def incidents(self):
        return Incident.objects(user_id=self.id)

    @property
    def reviews(self):
        return Review.objects(user_id=self.id)

    @property
    def emergency_contacts(self):
        return EmergencyContact.objects(user_id=self.id)

    @property
    def favourites(self):
        return Favourite.objects(user_id=self.id)

    @property
    def travel_history(self):
        return TravelHistory.objects(user_id=self.id)

    @property
    def notifications(self):
        return Notification.objects(user_id=self.id)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def __repr__(self):
        return f"<User {self.email}>"


class TouristPlace(BaseDocument):
    meta = {"collection": "tourist_places"}

    name = StringField(required=True, max_length=200)
    description = StringField()
    category = StringField(max_length=50)
    address = StringField(max_length=300)
    latitude = FloatField()
    longitude = FloatField()
    image = StringField(default="place_default.jpg", max_length=255)
    safety_score = FloatField(default=85.0)
    entry_fee = StringField(default="Free", max_length=50)
    timing = StringField(max_length=100)
    contact = StringField(max_length=50)
    created_at = DateTimeField(default=utcnow)

    @property
    def reviews(self):
        return Review.objects(place_id=self.id)

    @property
    def favourites(self):
        return Favourite.objects(place_id=self.id)

    @property
    def travel_history(self):
        return TravelHistory.objects(place_id=self.id)

    def avg_rating(self):
        ratings = [review.rating for review in self.reviews]
        if not ratings:
            return 0
        return round(sum(ratings) / len(ratings), 1)


class LiveLocation(BaseDocument):
    meta = {"collection": "live_locations"}

    user_id = IntField(required=True)
    latitude = FloatField(required=True)
    longitude = FloatField(required=True)
    accuracy = FloatField()
    timestamp = DateTimeField(default=utcnow)

    @property
    def user(self):
        return User.objects(id=self.user_id).first()


class CurrentLocation(BaseDocument):
    """Single latest location per tourist; keeps dashboard reads bounded."""
    meta = {
        "collection": "current_locations",
        "indexes": [{"fields": ["user_id"], "unique": True}],
    }

    user_id = IntField(required=True)
    latitude = FloatField(required=True)
    longitude = FloatField(required=True)
    accuracy = FloatField()
    timestamp = DateTimeField(default=utcnow)

    @property
    def user(self):
        return User.objects(id=self.user_id).first()


class SOSAlert(BaseDocument):
    meta = {"collection": "sos_alerts"}

    user_id = IntField(required=True)
    latitude = FloatField()
    longitude = FloatField()
    message = StringField(default="Emergency SOS Alert!")
    status = StringField(default="active", max_length=20)
    created_at = DateTimeField(default=utcnow)
    resolved_at = DateTimeField()
    resolved_by = IntField()

    @property
    def user(self):
        return User.objects(id=self.user_id).first()


class Incident(BaseDocument):
    meta = {"collection": "incidents"}

    user_id = IntField(required=True)
    incident_type = StringField(max_length=50)
    description = StringField()
    latitude = FloatField()
    longitude = FloatField()
    photo = StringField(max_length=255)
    status = StringField(default="pending", max_length=20)
    created_at = DateTimeField(default=utcnow)
    updated_at = DateTimeField(default=utcnow)
    admin_note = StringField()

    @property
    def user(self):
        return User.objects(id=self.user_id).first()


class DangerZone(BaseDocument):
    meta = {"collection": "danger_zones"}

    name = StringField(required=True, max_length=200)
    description = StringField()
    latitude = FloatField(required=True)
    longitude = FloatField(required=True)
    radius = FloatField(default=500)
    risk_level = StringField(default="medium", max_length=20)
    is_active = BooleanField(default=True)
    created_at = DateTimeField(default=utcnow)


class EmergencyContact(BaseDocument):
    meta = {"collection": "emergency_contacts"}

    user_id = IntField(required=True)
    name = StringField(required=True, max_length=100)
    phone = StringField(required=True, max_length=20)
    relation = StringField(max_length=50)
    email = StringField(max_length=120)
    is_primary = BooleanField(default=False)
    created_at = DateTimeField(default=utcnow)


class Review(BaseDocument):
    meta = {"collection": "reviews"}

    user_id = IntField(required=True)
    place_id = IntField(required=True)
    rating = IntField(required=True)
    comment = StringField()
    created_at = DateTimeField(default=utcnow)

    @property
    def user(self):
        return User.objects(id=self.user_id).first()

    @property
    def place(self):
        return TouristPlace.objects(id=self.place_id).first()


class Favourite(BaseDocument):
    meta = {
        "collection": "favourites",
        "indexes": [{"fields": ["user_id", "place_id"], "unique": True}],
    }

    user_id = IntField(required=True)
    place_id = IntField(required=True)
    created_at = DateTimeField(default=utcnow)

    @property
    def place(self):
        return TouristPlace.objects(id=self.place_id).first()


class TravelHistory(BaseDocument):
    meta = {"collection": "travel_history"}

    user_id = IntField(required=True)
    place_id = IntField(required=True)
    visited_at = DateTimeField(default=utcnow)

    @property
    def place(self):
        return TouristPlace.objects(id=self.place_id).first()


class Notification(BaseDocument):
    meta = {"collection": "notifications"}

    user_id = IntField(required=True)
    title = StringField(required=True, max_length=200)
    message = StringField()
    notif_type = StringField(default="info", max_length=30)
    category = StringField(default="general", max_length=20)
    is_read = BooleanField(default=False)
    related_user_id = IntField()
    created_at = DateTimeField(default=utcnow)


class SupportRequest(BaseDocument):
    meta = {"collection": "support_requests"}

    user_id = IntField(required=True)
    category = StringField(required=True, max_length=30)
    subject = StringField(required=True, max_length=120)
    message = StringField(required=True, max_length=4000)
    status = StringField(default="new", max_length=20)
    created_at = DateTimeField(default=utcnow)


DOCUMENT_MODELS = (
    User, TouristPlace, LiveLocation, CurrentLocation, SOSAlert, Incident, DangerZone,
    EmergencyContact, Review, Favourite, TravelHistory, Notification, SupportRequest,
)
