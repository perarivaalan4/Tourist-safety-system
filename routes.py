from datetime import datetime, timedelta, timezone


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _parse_float(value, default=None, min_val=None, max_val=None):
    if value is None or str(value).strip() == '':
        return default
    num = float(value)
    if not math.isfinite(num):
        raise ValueError('Value must be finite')
    if min_val is not None and num < min_val:
        raise ValueError(f'Value must be >= {min_val}')
    if max_val is not None and num > max_val:
        raise ValueError(f'Value must be <= {max_val}')
    return num


def _csv_safe(value):
    s = '' if value is None else str(value)
    if s and s[0] in ('=', '+', '-', '@', '\t', '\r'):
        return "'" + s
    return s
from collections import Counter
from functools import wraps
import csv
import io
import json
import math
import os
import urllib.error
import urllib.parse
import urllib.request

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    send_file,
    send_from_directory,
    url_for,
)
from flask_login import current_user, login_required, login_user, logout_user
from mongoengine.errors import NotUniqueError
from pymongo.errors import ConnectionFailure
from models import (
    CurrentLocation,
    DangerZone,
    EmergencyContact,
    Favourite,
    Incident,
    LiveLocation,
    Notification,
    Review,
    SOSAlert,
    SupportRequest,
    TouristPlace,
    TravelHistory,
    User,
    db,
)
from services.google_places_service import api_keys as api_keys_from_service
from services.google_places_service import get_nearby, get_reviews
from utils.validators import haversine, password_strength_error, validate_email, validate_phone
from utils.uploads import allowed_file, delete_upload as _delete_upload, save_upload

main = Blueprint('main', __name__)

# â”€â”€â”€ Helpers â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

_validate_email = validate_email
_validate_phone = validate_phone
_password_strength_error = password_strength_error


def _notification_enabled(user_id, category):
    user = User.objects(id=user_id).first()
    preferences = (user.notification_preferences or {}) if user else {}
    return preferences.get(category, True) is not False


def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated or current_user.role != 'admin':
            flash('Admin access required.', 'danger')
            return redirect(url_for('main.index'))
        return f(*args, **kwargs)
    return decorated

def add_notification(user_id, title, message, notif_type='info', category='general',
                     related_user_id=None):
    if not _notification_enabled(user_id, category):
        return
    Notification(
        user_id=user_id, title=title, message=message, notif_type=notif_type,
        category=category, related_user_id=related_user_id,
    ).save()


def _logout_and_clear_session():
    logout_user()
    remember_state = session.get('_remember')
    session.clear()
    if remember_state:
        session['_remember'] = remember_state


# â”€â”€â”€ Auth â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

@main.route('/healthz')
def healthz():
    try:
        import mongoengine
        mongoengine.get_connection(alias='default').admin.command('ping')
        return jsonify({'status': 'ok'}), 200
    except ConnectionFailure as exc:
        current_app.logger.warning(
            'MongoDB health check failed (%s).', type(exc).__name__
        )
        return jsonify({
            'status': 'error',
            'error': 'MongoDB is temporarily unavailable.',
        }), 503


@main.route('/')
def index():
    if current_user.is_authenticated:
        if current_user.role == 'admin':
            return redirect(url_for('main.admin_dashboard'))
        return redirect(url_for('main.tourist_dashboard'))
    return render_template('index.html')

@main.route('/register', methods=['GET','POST'])
def register():
    if request.method == 'POST':
        name = request.form.get('name','').strip()
        try:
            email = _validate_email(request.form.get('email'))
            phone = _validate_phone(request.form.get('phone'))
        except ValueError as exc:
            flash(str(exc), 'danger')
            return render_template('register.html')
        password = request.form.get('password','')
        if not name or not email or not password:
            flash('All fields are required.', 'danger')
            return render_template('register.html')
        if len(name) > 100 or len(password) < 10:
            flash('Enter valid details. Password must be at least 10 characters.', 'danger')
            return render_template('register.html')
        if User.query.filter_by(email=email).first():
            flash('Email already registered.', 'danger')
            return render_template('register.html')
        ec_name = request.form.get('ecName', '').strip()
        ec_phone = request.form.get('ecPhone', '').strip()
        ec_relation = request.form.get('ecRelation', '').strip()[:50]
        if not ec_name or len(ec_name) > 100:
            flash('Enter an emergency contact name of up to 100 characters.', 'danger')
            return render_template('register.html')
        try:
            ec_phone = _validate_phone(ec_phone, required=True)
        except ValueError as exc:
            flash(str(exc), 'danger')
            return render_template('register.html')
        u = User(name=name, email=email, phone=phone, role='tourist')
        u.set_password(password)
        db.session.add(u)
        db.session.add(EmergencyContact(
            user_id=u.id,
            name=ec_name,
            phone=ec_phone,
            relation=ec_relation or 'Emergency Contact',
            is_primary=True,
        ))
        db.session.commit()
        flash('Registration successful! Please login.', 'success')
        return redirect(url_for('main.login'))
    return render_template('register.html')

@main.route('/login', methods=['GET','POST'])
def login():
    if request.method == 'POST':
        email = request.form.get('email','').strip().lower()
        password = request.form.get('password','')
        u = User.query.filter_by(email=email).first()
        if u and u.is_active_user and u.check_password(password):
            login_user(u)
            u.last_seen = utcnow()
            u.save()
            if u.role == 'admin':
                return redirect(url_for('main.admin_dashboard'))
            return redirect(url_for('main.tourist_dashboard'))
        flash('Invalid credentials.', 'danger')
    return render_template('login.html')

@main.route('/logout', methods=['POST'])
@login_required
def logout():
    _logout_and_clear_session()
    flash('Logged out successfully.', 'info')
    return redirect(url_for('main.login'))

# â”€â”€â”€ Tourist Dashboard â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

@main.route('/dashboard')
@login_required
def tourist_dashboard():
    # Dashboard recommendations are loaded live from Google Places using the
    # visitor's browser location; do not use seeded TouristPlace records here.
    recent_incidents = Incident.query.filter_by(user_id=current_user.id).order_by('-created_at').limit(5).all()
    notifications = Notification.query.filter_by(user_id=current_user.id, is_read=False).order_by('-created_at').limit(5).all()
    fav_count = Favourite.query.filter_by(user_id=current_user.id).count()
    history_count = TravelHistory.query.filter_by(user_id=current_user.id).count()
    return render_template('tourist/dashboard.html',
                           recent_incidents=recent_incidents, notifications=notifications,
                           fav_count=fav_count, history_count=history_count)

# â”€â”€â”€ Tourist Places â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

@main.route('/places')
@login_required
def places():
    # Live discovery only. Do not load seeded TouristPlace documents here.
    return render_template('tourist/places.html')


@main.route('/places/discover')
@login_required
def discover_destination():
    # Destination cards may provide a live Places result's coordinates, while
    # curated destination entry points are resolved by Google Places in-page.
    name = (request.args.get('name') or '').strip()[:160]
    if not name:
        abort(400, description='A destination name is required.')
    try:
        lat = float(request.args.get('lat', ''))
        lng = float(request.args.get('lng', ''))
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            raise ValueError
    except (TypeError, ValueError):
        lat = lng = None
    return render_template(
        'tourist/place_explore.html',
        destination_name=name,
        destination_address=request.args.get('address', '')[:300],
        destination_lat=lat,
        destination_lng=lng,
        destination_photo=request.args.get('photo', '')[:500],
    )

@main.route('/places/<int:place_id>')
@login_required
def place_detail(place_id):
    place = TouristPlace.query.get_or_404(place_id)
    reviews = Review.query.filter_by(place_id=place_id).order_by('-created_at').all()
    is_fav = Favourite.query.filter_by(user_id=current_user.id, place_id=place_id).first() is not None
    user_review = Review.query.filter_by(user_id=current_user.id, place_id=place_id).first()
    # log travel history
    exists = TravelHistory.query.filter_by(user_id=current_user.id, place_id=place_id).first()
    if not exists:
        db.session.add(TravelHistory(user_id=current_user.id, place_id=place_id))
        db.session.commit()
    return render_template('tourist/place_detail.html', place=place, reviews=reviews,
                           is_fav=is_fav, user_review=user_review,
                           api_key=current_app.config['GOOGLE_MAPS_API_KEY'])

# â”€â”€â”€ Reviews â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

@main.route('/places/<int:place_id>/review', methods=['POST'])
@login_required
def add_review(place_id):
    TouristPlace.query.get_or_404(place_id)
    try:
        rating = int(request.form.get('rating', 3))
        if not 1 <= rating <= 5:
            raise ValueError()
    except (TypeError, ValueError):
        flash('Rating must be a number between 1 and 5.', 'danger')
        return redirect(url_for('main.place_detail', place_id=place_id))
    comment = request.form.get('comment', '').strip()[:2000]
    existing = Review.query.filter_by(user_id=current_user.id, place_id=place_id).first()
    if existing:
        existing.rating = rating
        existing.comment = comment
    else:
        db.session.add(Review(user_id=current_user.id, place_id=place_id, rating=rating, comment=comment))
    db.session.commit()
    flash('Review submitted!', 'success')
    return redirect(url_for('main.place_detail', place_id=place_id))

@main.route('/review/<int:review_id>/delete', methods=['POST'])
@login_required
def delete_review(review_id):
    r = Review.query.get_or_404(review_id)
    if r.user_id != current_user.id and current_user.role != 'admin':
        flash('Unauthorized.', 'danger')
        return redirect(url_for('main.places'))
    place_id = r.place_id
    db.session.delete(r)
    db.session.commit()
    flash('Review deleted.', 'info')
    return redirect(url_for('main.place_detail', place_id=place_id))

# â”€â”€â”€ Favourites â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

@main.route('/favourite/<int:place_id>', methods=['POST'])
@login_required
def toggle_favourite(place_id):
    fav = Favourite.query.filter_by(user_id=current_user.id, place_id=place_id).first()
    if fav:
        db.session.delete(fav)
        db.session.commit()
        return jsonify({'status': 'removed'})
    db.session.add(Favourite(user_id=current_user.id, place_id=place_id))
    db.session.commit()
    return jsonify({'status': 'added'})

@main.route('/favourites')
@login_required
def favourites():
    favs = Favourite.query.filter_by(user_id=current_user.id).all()
    places = [f.place for f in favs]
    return render_template('tourist/favourites.html', places=places)

# â”€â”€â”€ Travel History â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

@main.route('/travel-history')
@login_required
def travel_history():
    history = TravelHistory.query.filter_by(user_id=current_user.id).order_by('-visited_at').all()
    return render_template('tourist/travel_history.html', history=history)

# â”€â”€â”€ Maps â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

@main.route('/map')
@login_required
def map_view():
    places = TouristPlace.query.all()
    danger_zones = DangerZone.query.filter_by(is_active=True).all()
    return render_template('tourist/map.html', places=places, danger_zones=danger_zones,
                           api_key=current_app.config['GOOGLE_MAPS_API_KEY'])

# â”€â”€â”€ SOS â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

@main.route('/sos', methods=['GET','POST'])
@login_required
def sos():
    if request.method == 'POST':
        lat, lng = (
            (request.form.get('latitude'), request.form.get('longitude'))
            if current_user.location_sharing_enabled else (None, None)
        )
        try:
            lat = float(lat) if lat not in (None, '') else None
            lng = float(lng) if lng not in (None, '') else None
            if lat is not None and not -90 <= lat <= 90: raise ValueError()
            if lng is not None and not -180 <= lng <= 180: raise ValueError()
            if (lat is None) != (lng is None): raise ValueError()
        except (TypeError, ValueError):
            flash('Invalid location coordinates. Please try again.', 'danger')
            return redirect(url_for('main.sos'))
        msg = (request.form.get('message') or 'Emergency SOS!').strip()[:500]
        alert = SOSAlert(user_id=current_user.id, latitude=lat, longitude=lng, message=msg)
        db.session.add(alert)
        db.session.commit()
        admins = User.query.filter_by(role='admin', is_active_user=True).all()
        for admin in admins:
            add_notification(
                admin.id, f'SOS from {current_user.name}',
                'A tourist has triggered an emergency SOS. Open the SOS console for details.',
                'danger', category='sos', related_user_id=current_user.id,
            )
        my_sos = SOSAlert.query.filter_by(user_id=current_user.id).order_by('-created_at').all()
        flash('SOS alert recorded. If you are in immediate danger, contact local emergency services too.', 'success')
        return redirect(url_for('main.sos'))
    my_sos = SOSAlert.query.filter_by(user_id=current_user.id).order_by('-created_at').all()
    return render_template('tourist/sos.html', my_sos=my_sos)

@main.route('/sos/quick', methods=['POST'])
@login_required
def quick_sos():
    data = request.get_json(silent=True) or {}
    if not current_user.location_sharing_enabled:
        data = {}
    try:
        lat = float(data['lat']) if data.get('lat') is not None else None
        lng = float(data['lng']) if data.get('lng') is not None else None
        if lat is not None and not -90 <= lat <= 90: raise ValueError()
        if lng is not None and not -180 <= lng <= 180: raise ValueError()
        if (lat is None) != (lng is None): raise ValueError()
    except (KeyError, TypeError, ValueError):
        return jsonify({'status': 'error', 'message': 'Invalid coordinates.'}), 400
    alert = SOSAlert(user_id=current_user.id, latitude=lat, longitude=lng,
                     message='Quick SOS - Emergency!')
    db.session.add(alert)
    db.session.commit()
    admins = User.query.filter_by(role='admin', is_active_user=True).all()
    for admin in admins:
        add_notification(
            admin.id, f'QUICK SOS from {current_user.name}',
            'A tourist has triggered an emergency SOS. Open the SOS console for details.',
            'danger', category='sos', related_user_id=current_user.id,
        )
    return jsonify({'status': 'ok', 'id': alert.id}), 201

# â”€â”€â”€ Incident Reporting â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

@main.route('/incidents')
@login_required
def incidents():
    my_incidents = Incident.query.filter_by(user_id=current_user.id).order_by('-created_at').all()
    return render_template('tourist/incidents.html', incidents=my_incidents)

@main.route('/incidents/report', methods=['GET','POST'])
@login_required
def report_incident():
    if request.method == 'POST':
        itype = request.form.get('incident_type')
        desc = request.form.get('description')
        lat = request.form.get('latitude')
        lng = request.form.get('longitude')
        photo_file = request.files.get('photo')
        photo = save_upload(photo_file, 'incident') if photo_file and photo_file.filename else None
        try:
            lat_val = _parse_float(lat, default=None, min_val=-90, max_val=90)
            lng_val = _parse_float(lng, default=None, min_val=-180, max_val=180)
            if (lat_val is None) != (lng_val is None):
                raise ValueError('Both latitude and longitude are required.')
        except (TypeError, ValueError):
            flash('Invalid location coordinates.', 'danger')
            return render_template('tourist/report_incident.html')
        inc = Incident(user_id=current_user.id, incident_type=itype, description=desc,
                       latitude=lat_val, longitude=lng_val, photo=photo)
        db.session.add(inc)
        db.session.commit()
        flash('Incident reported successfully!', 'success')
        return redirect(url_for('main.incidents'))
    return render_template('tourist/report_incident.html')

# â”€â”€â”€ Emergency Contacts â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

@main.route('/emergency-contacts')
@login_required
def emergency_contacts():
    contacts = EmergencyContact.query.filter_by(user_id=current_user.id).all()
    return render_template('tourist/emergency_contacts.html', contacts=contacts)


def _emergency_contact_values(form):
    name = (form.get('name') or '').strip()
    if not name or len(name) > 100:
        raise ValueError('Enter a contact name of up to 100 characters.')
    phone = _validate_phone(form.get('phone'), required=True)
    relation = (form.get('relation') or '').strip()
    email = _validate_email(form.get('email'), required=False)
    if len(relation) > 50:
        raise ValueError('Relationship must be 50 characters or fewer.')
    return {
        'name': name,
        'phone': phone,
        'relation': relation,
        'email': email,
        'is_primary': 'is_primary' in form,
    }


def _save_primary_contact(user_id, contact):
    if contact.is_primary:
        EmergencyContact.objects(user_id=user_id, is_primary=True).update(
            set__is_primary=False
        )
    contact.save()


@main.route('/emergency-contacts/add', methods=['GET','POST'])
@login_required
def add_emergency_contact():
    if request.method == 'POST':
        try:
            values = _emergency_contact_values(request.form)
        except ValueError as exc:
            flash(str(exc), 'danger')
            return render_template('tourist/emergency_contact_form.html',
                                   contact=request.form)
        c = EmergencyContact(user_id=current_user.id, **values)
        _save_primary_contact(current_user.id, c)
        flash('Contact added!', 'success')
        return redirect(url_for('main.emergency_contacts'))
    return render_template('tourist/emergency_contact_form.html', contact=None)

@main.route('/emergency-contacts/<int:cid>/edit', methods=['GET','POST'])
@login_required
def edit_emergency_contact(cid):
    c = EmergencyContact.query.get_or_404(cid)
    if c.user_id != current_user.id:
        abort(404)
    if request.method == 'POST':
        try:
            values = _emergency_contact_values(request.form)
        except ValueError as exc:
            flash(str(exc), 'danger')
            return render_template('tourist/emergency_contact_form.html',
                                   contact=request.form)
        for field, value in values.items():
            setattr(c, field, value)
        _save_primary_contact(current_user.id, c)
        flash('Contact updated!', 'success')
        return redirect(url_for('main.emergency_contacts'))
    return render_template('tourist/emergency_contact_form.html', contact=c)

@main.route('/emergency-contacts/<int:cid>/delete', methods=['POST'])
@login_required
def delete_emergency_contact(cid):
    c = EmergencyContact.query.get_or_404(cid)
    if c.user_id != current_user.id:
        abort(404)
    db.session.delete(c)
    flash('Contact deleted.', 'info')
    return redirect(url_for('main.emergency_contacts'))

# â”€â”€â”€ Notifications â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

@main.route('/notifications')
@login_required
def notifications():
    notifs = Notification.query.filter_by(user_id=current_user.id).order_by('-created_at').all()
    Notification.objects(user_id=current_user.id, is_read=False).update(set__is_read=True)
    return render_template('tourist/notifications.html', notifications=notifs)

@main.route('/notifications/count')
@login_required
def notif_count():
    count = Notification.query.filter_by(user_id=current_user.id, is_read=False).count()
    return jsonify({'count': count})

# â”€â”€â”€ Live Location â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

@main.route('/location/update', methods=['POST'])
@login_required
def update_location():
    if not current_user.location_sharing_enabled:
        return jsonify({'error': 'Location sharing is disabled in your profile settings.'}), 403
    data = request.get_json(silent=True) or {}
    try:
        lat, lng = float(data['lat']), float(data['lng'])
        accuracy = float(data['accuracy']) if data.get('accuracy') is not None else None
        if not -90 <= lat <= 90 or not -180 <= lng <= 180:
            raise ValueError()
    except (KeyError, TypeError, ValueError):
        return jsonify({'error': 'Valid latitude and longitude are required.'}), 400

    # Keep one current location per tourist instead of retaining a tracking trail.
    loc = CurrentLocation.objects(user_id=current_user.id).first()
    if loc is None:
        loc = CurrentLocation(user_id=current_user.id, latitude=lat, longitude=lng,
                              accuracy=accuracy, timestamp=utcnow())
    else:
        loc.latitude, loc.longitude, loc.accuracy = lat, lng, accuracy
        loc.timestamp = utcnow()
    loc.save()
    current_user.last_seen = utcnow()
    current_user.save()

    zones = DangerZone.query.filter_by(is_active=True).all()
    warnings = []
    for zone in zones:
        distance = haversine(lat, lng, zone.latitude, zone.longitude)
        if distance <= zone.radius:
            warnings.append({'name': zone.name, 'risk': zone.risk_level, 'description': zone.description})
            title = f'Danger Zone: {zone.name}'
            recent = Notification.objects(user_id=current_user.id, title=title,
                created_at__gte=utcnow() - timedelta(minutes=30)).first()
            if recent is None and _notification_enabled(current_user.id, 'safety'):
                Notification(user_id=current_user.id, title=title,
                    message=f'You are inside a {zone.risk_level} risk zone: {zone.name}',
                    notif_type='warning', category='safety').save()
    return jsonify({'status': 'ok', 'warnings': warnings})

# â”€â”€â”€ Safe Route Check â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

@main.route('/safe-route', methods=['POST'])
@login_required
def safe_route():
    if not current_user.location_sharing_enabled:
        return jsonify({'error': 'Location sharing is disabled in your profile settings.'}), 403
    data = request.get_json(silent=True) or {}
    # Simple check: destination in danger zone?
    try:
        dest_lat, dest_lng = float(data['dest_lat']), float(data['dest_lng'])
        if not -90 <= dest_lat <= 90 or not -180 <= dest_lng <= 180: raise ValueError()
    except (KeyError, TypeError, ValueError):
        return jsonify({'error': 'Valid destination coordinates are required.'}), 400
    zones = DangerZone.query.filter_by(is_active=True).all()
    dangers = []
    for z in zones:
        dist = haversine(dest_lat, dest_lng, z.latitude, z.longitude)
        if dist <= z.radius * 2:
            dangers.append({'name': z.name, 'risk': z.risk_level})
    score = max(0, 100 - len(dangers) * 25)
    return jsonify({'score': score, 'dangers': dangers})

# â”€â”€â”€ Nearby Services â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

@main.route('/nearby-services')
@login_required
def nearby_services():
    # Google Maps renders the map; Google Places supplies POI data.
    return render_template(
        'tourist/nearby_services.html',
        api_key=current_app.config.get('GOOGLE_MAPS_API_KEY', '')
    )

# Compatibility wrappers: route/test callers remain unchanged while the
# provider implementation lives in the service layer.
def _google_places_api_keys():
    return api_keys_from_service()


def _google_places(lat, lon, radius, dataset):
    return get_nearby(lat, lon, radius, dataset, opener=urllib.request.urlopen)


def _google_place_reviews(place_id):
    return get_reviews(place_id, opener=urllib.request.urlopen)


@main.route('/api/google-place-reviews')
@login_required
def api_google_place_reviews():
    place_id = request.args.get('place_id', '').strip()
    if (not place_id or len(place_id) > 256 or place_id in ('.', '..')
            or '/' in place_id or '\\' in place_id
            or any(ord(character) < 32 for character in place_id)):
        return jsonify({'error': 'A valid Google Place ID is required.'}), 400
    data, error_response = _google_place_reviews(place_id)
    if error_response:
        return error_response
    return jsonify(data)


@main.route('/api/destination-search')
@login_required
def api_destination_search():
    """Search real destinations/places with Google Places Text Search (New)."""
    query = (request.args.get('q') or '').strip()
    if len(query) < 2 or len(query) > 160:
        return jsonify({'error': 'Enter at least 2 characters (maximum 160).'}), 400
    api_keys = _google_places_api_keys()
    if not api_keys:
        return jsonify({'error': 'Google Places API key is not configured.'}), 503

    body = json.dumps({'textQuery': query, 'pageSize': 12}).encode('utf-8')
    field_mask = 'places.id,places.displayName,places.formattedAddress,places.location,places.types,places.rating,places.userRatingCount,places.photos'
    last_http_error = None
    last_request_error = None
    for api_key in api_keys:
        req = urllib.request.Request(
            'https://places.googleapis.com/v1/places:searchText',
            data=body,
            headers={
                'Content-Type': 'application/json',
                'X-Goog-Api-Key': api_key,
                'X-Goog-FieldMask': field_mask,
                'User-Agent': 'SAFORA-Tourist-Safety/1.0',
            },
            method='POST',
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as response:
                payload = json.loads(response.read().decode('utf-8'))
            results = []
            for place in payload.get('places') or []:
                location = place.get('location') or {}
                if location.get('latitude') is None or location.get('longitude') is None:
                    continue
                photos = place.get('photos') or []
                photo_name = next((photo.get('name') for photo in photos if isinstance(photo, dict) and photo.get('name')), None)
                results.append({
                    'id': place.get('id'),
                    'name': (place.get('displayName') or {}).get('text') or 'Unnamed place',
                    'address': place.get('formattedAddress') or '',
                    'lat': location['latitude'],
                    'lng': location['longitude'],
                    'rating': place.get('rating'),
                    'rating_count': place.get('userRatingCount'),
                    'types': place.get('types') or [],
                    'photo_name': photo_name,
                })
            return jsonify({'results': results, 'count': len(results), 'provider': 'Google Places'})
        except urllib.error.HTTPError as exc:
            last_http_error = exc
            current_app.logger.warning('Destination text search failed (HTTP %s).', exc.code)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_request_error = exc
            current_app.logger.warning('Destination text search request failed: %s', exc)
    if last_http_error is not None:
        status = 503 if last_http_error.code in (429, 502, 503, 504) else 502
        return jsonify({'error': f'Google Places rejected the destination search (HTTP {last_http_error.code}).'}), status
    current_app.logger.warning('Destination search unavailable: %s', last_request_error)
    return jsonify({'error': 'Google Places is temporarily unavailable. Please try again.'}), 503

def _nearby_api(dataset):
    if not current_user.location_sharing_enabled:
        return jsonify({'error': 'Enable location sharing in your profile settings to search nearby.'}), 403
    try:
        lat = float(request.args.get('lat', ''))
        lon = float(request.args.get('lng', ''))
        default_radius = 10000 if dataset == 'tourism' else 3000
        radius = min(max(int(request.args.get('radius', default_radius)), 250), 20000)
    except (TypeError, ValueError):
        return jsonify({'error': 'Valid latitude, longitude and radius are required.'}), 400
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return jsonify({'error': 'Coordinates are outside valid ranges.'}), 400
    data, error_response = _google_places(lat, lon, radius, dataset)
    if error_response:
        return error_response
    return jsonify(data)


@main.route('/api/google-place-photo')
@login_required
def api_google_place_photo():
    """Proxy a Google Places photo so the API key stays server-side."""
    photo_name = request.args.get('name', '').strip()
    if not photo_name.startswith('places/') or '/photos/' not in photo_name or '..' in photo_name:
        return jsonify({'error': 'Invalid Google Places photo reference.'}), 400
    api_keys = _google_places_api_keys()
    if not api_keys:
        return jsonify({'error': 'Google Places API key is not configured.'}), 503
    image_data = None
    content_type = 'image/jpeg'
    last_http_error = None
    last_request_error = None
    for api_key in api_keys:
        photo_url = 'https://places.googleapis.com/v1/' + urllib.parse.quote(photo_name, safe='/') + '/media?maxWidthPx=640&key=' + urllib.parse.quote(api_key, safe='')
        try:
            req = urllib.request.Request(photo_url, headers={'User-Agent': 'SAFORA-Tourist-Safety/1.0'})
            with urllib.request.urlopen(req, timeout=20) as response:
                image_data = response.read(5 * 1024 * 1024 + 1)
                content_type = response.headers.get('Content-Type', 'image/jpeg').split(';', 1)[0].lower()
            break
        except urllib.error.HTTPError as exc:
            last_http_error = exc
            current_app.logger.warning('Google Places photo request failed (HTTP %s); trying another configured key.', exc.code)
        except (urllib.error.URLError, TimeoutError) as exc:
            last_request_error = exc
            current_app.logger.warning('Google Places photo request failed; trying another configured key: %s', exc)
    if image_data is None and last_http_error is not None:
        current_app.logger.warning('Google Places photo request failed after trying configured keys (HTTP %s).', last_http_error.code)
        return jsonify({'error': f'Google Places photo request failed (HTTP {last_http_error.code}). Check Places API (New) photo access and key restrictions.'}), 502
    if image_data is None:
        current_app.logger.warning('Google Places photo request failed after trying configured keys: %s', last_request_error)
        return jsonify({'error': 'Photo temporarily unavailable.'}), 502
    if len(image_data) > 5 * 1024 * 1024 or not content_type.startswith('image/'):
        current_app.logger.warning('Google Places photo endpoint returned non-image content type: %s', content_type)
        return jsonify({'error': 'Google Places did not return an image. Check Places API (New) photo access and API key restrictions.'}), 502
    result = send_file(io.BytesIO(image_data), mimetype=content_type, max_age=86400)
    result.headers['X-Content-Type-Options'] = 'nosniff'
    return result


@main.route('/api/nearby-services')
@login_required
def api_nearby_services():
    return _nearby_api('services')


@main.route('/api/nearby-hospitality')
@login_required
def api_nearby_hospitality():
    return _nearby_api('hospitality')


@main.route('/api/nearby-places')
@login_required
def api_nearby_places():
    return _nearby_api('tourism')

# â”€â”€â”€ Nearby Places â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

@main.route('/nearby-places')
@login_required
def nearby_places():
    # Tourist attractions are discovered live from Google Places using visitor GPS.
    return render_template(
        'tourist/nearby_places.html',
        api_key=current_app.config.get('GOOGLE_MAPS_API_KEY', '')
    )

# â”€â”€â”€ Profile â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

@main.route('/profile', methods=['GET','POST'])
@login_required
def profile():
    if request.method == 'POST':
        return _update_personal_information('main.profile')
    return render_template('tourist/profile.html')


def _update_personal_information(success_endpoint):
    name = (request.form.get('name') or '').strip()
    try:
        email = _validate_email(request.form.get('email'))
        phone = _validate_phone(request.form.get('phone'))
    except ValueError as exc:
        flash(str(exc), 'danger')
        return redirect(url_for(success_endpoint))
    if not name or len(name) > 100:
        flash('Enter your full name (up to 100 characters).', 'danger')
        return redirect(url_for(success_endpoint))
    if email != current_user.email:
        if not current_user.check_password(request.form.get('current_password', '')):
            flash('Verify your current password to change your email address.', 'danger')
            return redirect(url_for(success_endpoint))
        existing = User.query.filter_by(email=email).first()
        if existing and existing.id != current_user.id:
            flash('That email address is already associated with an account.', 'danger')
            return redirect(url_for(success_endpoint))
    current_user.name = name
    current_user.email = email
    current_user.phone = phone
    try:
        current_user.save()
    except NotUniqueError:
        flash('That email address is already associated with an account.', 'danger')
        return redirect(url_for(success_endpoint))
    flash('Personal information saved.', 'success')
    return redirect(url_for(success_endpoint))


@main.route('/profile/personal', methods=['GET', 'POST'])
@login_required
def profile_personal():
    if request.method == 'POST':
        return _update_personal_information('main.profile_personal')
    return render_template('tourist/profile_personal.html')


@main.route('/profile/photo', methods=['POST'])
@login_required
def profile_photo():
    action = request.form.get('action')
    old_photo = current_user.profile_pic
    if action == 'remove':
        current_user.profile_pic = 'default.png'
        current_user.save()
        _delete_upload(old_photo, required_prefix='profile_')
        flash('Profile picture removed.', 'success')
        return redirect(url_for('main.profile'))
    if action != 'upload':
        abort(400, description='Choose whether to upload or remove your profile picture.')
    image = request.files.get('profile_photo')
    if not image or not image.filename:
        flash('Choose an image to upload.', 'danger')
        return redirect(url_for('main.profile'))
    filename = save_upload(image, 'profile', max_bytes=5 * 1024 * 1024)
    if not filename:
        flash('Use a valid PNG, JPEG or WebP image smaller than 5 MB.', 'danger')
        return redirect(url_for('main.profile'))
    current_user.profile_pic = filename
    current_user.save()
    if old_photo != filename:
        _delete_upload(old_photo, required_prefix='profile_')
    flash('Profile picture updated.', 'success')
    return redirect(url_for('main.profile'))


@main.route('/profile/security', methods=['GET'])
@login_required
def profile_security():
    return render_template('tourist/profile_security.html')


@main.route('/profile/password', methods=['POST'])
@login_required
def change_password():
    current_password = request.form.get('current_password', '')
    new_password = request.form.get('new_password', '')
    confirmation = request.form.get('confirm_password', '')
    if not current_user.check_password(current_password):
        flash('Current password is incorrect.', 'danger')
        return redirect(url_for('main.profile_security'))
    strength_error = _password_strength_error(new_password)
    if strength_error:
        flash(strength_error, 'danger')
        return redirect(url_for('main.profile_security'))
    if new_password != confirmation:
        flash('The new passwords do not match.', 'danger')
        return redirect(url_for('main.profile_security'))
    current_user.set_password(new_password)
    current_user.save()
    _logout_and_clear_session()
    flash('Password changed. Please sign in again.', 'success')
    return redirect(url_for('main.login'))


@main.route('/profile/delete', methods=['POST'])
@login_required
def delete_account():
    if not current_user.check_password(request.form.get('current_password', '')):
        flash('Current password is incorrect. Your account was not deleted.', 'danger')
        return redirect(url_for('main.profile_security'))
    if request.form.get('confirm_delete', '').strip() != 'DELETE':
        flash('Type DELETE to confirm account deletion.', 'danger')
        return redirect(url_for('main.profile_security'))
    user_id = current_user.id
    profile_image = current_user.profile_pic
    incident_images = [
        incident.photo for incident in Incident.objects(user_id=user_id)
        if incident.photo
    ]
    db.session.delete(current_user)
    _logout_and_clear_session()
    _delete_upload(profile_image, required_prefix='profile_')
    for image in incident_images:
        _delete_upload(image, required_prefix='incident_')
    flash('Your account and account-linked data have been deleted.', 'success')
    return redirect(url_for('main.login'))


@main.route('/profile/notifications', methods=['GET', 'POST'])
@login_required
def profile_notifications():
    if request.method == 'POST':
        current_user.notification_preferences = {
            category: category in request.form
            for category in ('safety', 'sos', 'general')
        }
        current_user.save()
        flash('Notification preferences saved.', 'success')
        return redirect(url_for('main.profile_notifications'))
    preferences = current_user.notification_preferences or {}
    return render_template('tourist/profile_notifications.html',
                           notification_preferences=preferences)


@main.route('/profile/location', methods=['GET', 'POST'])
@login_required
def profile_location():
    if request.method == 'POST':
        enabled = request.form.get('location_sharing_enabled') == 'on'
        current_user.location_sharing_enabled = enabled
        if not enabled:
            CurrentLocation.objects(user_id=current_user.id).delete()
            LiveLocation.objects(user_id=current_user.id).delete()
            current_user.last_lat = None
            current_user.last_lng = None
            current_user.last_location_at = None
            current_user.zone_ids = []
        current_user.save()
        flash(
            'Location sharing enabled.' if enabled else
            'Location sharing disabled and stored location records cleared.',
            'success',
        )
        return redirect(url_for('main.profile_location'))
    return render_template('tourist/profile_location.html')


@main.route('/profile/accessibility', methods=['GET', 'POST'])
@login_required
def profile_accessibility():
    if request.method == 'POST':
        text_size = request.form.get('text_size', 'normal')
        if text_size not in ('normal', 'large'):
            flash('Choose a supported text size.', 'danger')
            return redirect(url_for('main.profile_accessibility'))
        current_user.accessibility_preferences = {
            'text_size': text_size,
            'high_contrast': request.form.get('high_contrast') == 'on',
        }
        current_user.save()
        flash('Accessibility preferences saved.', 'success')
        return redirect(url_for('main.profile_accessibility'))
    preferences = current_user.accessibility_preferences or {}
    return render_template('tourist/profile_accessibility.html',
                           accessibility_preferences=preferences)


@main.route('/profile/support', methods=['GET', 'POST'])
@login_required
def profile_support():
    categories = {
        'technical_issue': 'Technical issue',
        'question': 'Question',
    }
    if request.method == 'POST':
        return _submit_support_request(
            request.form.get('category', ''), categories, 'main.profile_support'
        )
    return render_template(
        'tourist/profile_support.html',
        support_email=current_app.config.get('SAFORA_SUPPORT_EMAIL', ''),
        categories=categories,
    )


@main.route('/profile/feedback', methods=['GET', 'POST'])
@login_required
def profile_feedback():
    if request.method == 'POST':
        return _submit_support_request('feedback', {'feedback': 'Feedback'}, 'main.profile_feedback')
    return render_template('tourist/profile_feedback.html')


def _submit_support_request(category, categories, return_endpoint):
    subject = (request.form.get('subject') or '').strip()
    message = (request.form.get('message') or '').strip()
    if category not in categories:
        flash('Choose a supported request type.', 'danger')
        return redirect(url_for(return_endpoint))
    if not 3 <= len(subject) <= 120:
        flash('Enter a subject of 3 to 120 characters.', 'danger')
        return redirect(url_for(return_endpoint))
    if not 10 <= len(message) <= 4000:
        flash('Your message must be between 10 and 4000 characters.', 'danger')
        return redirect(url_for(return_endpoint))
    SupportRequest(
        user_id=current_user.id,
        category=category,
        subject=subject,
        message=message,
    ).save()
    flash('Your message was recorded. Support email delivery is not configured.', 'success')
    return redirect(url_for(return_endpoint))


@main.route('/profile/about')
@login_required
def profile_about():
    return render_template(
        'tourist/profile_about.html',
        app_version=current_app.config.get('APP_VERSION', 'Unreleased'),
        team_name=current_app.config.get('SAFORA_TEAM_NAME', ''),
        support_email=current_app.config.get('SAFORA_SUPPORT_EMAIL', ''),
    )


LEGAL_DOCUMENTS = {
    'privacy': 'Privacy Policy',
    'terms': 'Terms & Conditions',
    'safety': 'Safety Disclaimer',
    'licenses': 'Open-source Licenses',
}


@main.route('/legal')
@login_required
def legal_index():
    return render_template('tourist/legal_index.html', documents=LEGAL_DOCUMENTS)


@main.route('/legal/<slug>')
@login_required
def legal_document(slug):
    title = LEGAL_DOCUMENTS.get(slug)
    if title is None:
        abort(404)
    return render_template(
        'tourist/legal.html',
        slug=slug,
        title=title,
        support_email=current_app.config.get('SAFORA_SUPPORT_EMAIL', ''),
    )


# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
# ADMIN ROUTES
# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•

@main.route('/admin/dashboard')
@login_required
@admin_required
def admin_dashboard():
    total_tourists = User.query.filter_by(role='tourist').count()
    active_tourists = User.query.filter_by(role='tourist', is_active_user=True).count()
    total_places = TouristPlace.query.count()
    total_incidents = Incident.query.count()
    active_sos = SOSAlert.query.filter_by(status='active').count()
    recent_sos = SOSAlert.query.filter_by(status='active').order_by('-created_at').limit(5).all()
    recent_incidents = Incident.query.order_by('-created_at').limit(5).all()
    pending_incidents = Incident.query.filter_by(status='pending').count()
    return render_template('admin/dashboard.html',
                           total_tourists=total_tourists, active_tourists=active_tourists,
                           total_places=total_places, total_incidents=total_incidents,
                           active_sos=active_sos, recent_sos=recent_sos,
                           recent_incidents=recent_incidents, pending_incidents=pending_incidents)

# Admin: Tourist Management
@main.route('/admin/tourists')
@login_required
@admin_required
def admin_tourists():
    tourists = User.query.filter_by(role='tourist').all()
    return render_template('admin/tourists.html', tourists=tourists)

@main.route('/admin/tourists/<int:uid>/toggle', methods=['POST'])
@login_required
@admin_required
def toggle_tourist(uid):
    u = User.query.get_or_404(uid)
    if u.role != 'tourist' or u.id == current_user.id:
        return jsonify({'status': 'error', 'message': 'Only other tourist accounts can be toggled.'}), 403
    u.is_active_user = not u.is_active_user
    db.session.commit()
    return jsonify({'status': 'ok', 'active': u.is_active_user})

@main.route('/admin/tourists/<int:uid>/delete', methods=['POST'])
@login_required
@admin_required
def delete_tourist(uid):
    u = User.query.get_or_404(uid)
    if u.role != 'tourist' or u.id == current_user.id:
        flash('Only tourist accounts can be deleted here.', 'danger')
        return redirect(url_for('main.admin_tourists'))
    db.session.delete(u)
    db.session.commit()
    flash('Tourist deleted.', 'info')
    return redirect(url_for('main.admin_tourists'))

@main.route('/admin/tourists/<int:uid>/location')
@login_required
@admin_required
def tourist_location(uid):
    u = User.query.get_or_404(uid)
    loc = (
        CurrentLocation.query.filter_by(user_id=uid).first()
        if u.location_sharing_enabled else None
    )
    return jsonify({
        'name': u.name, 'email': u.email,
        'lat': loc.latitude if loc else None,
        'lng': loc.longitude if loc else None,
        'updated': loc.timestamp.strftime('%Y-%m-%d %H:%M:%S') if loc else 'Never'
    })

# Admin: Places Management
@main.route('/admin/places')
@login_required
@admin_required
def admin_places():
    places = TouristPlace.query.all()
    return render_template('admin/places.html', places=places)

@main.route('/admin/places/add', methods=['GET','POST'])
@login_required
@admin_required
def admin_add_place():
    if request.method == 'POST':
        img = request.files.get('image')
        img_name = save_upload(img, 'place') or 'place_default.jpg'
        try:
            p = TouristPlace(
            name=request.form.get('name'),
            description=request.form.get('description'),
            category=request.form.get('category'),
            address=request.form.get('address'),
            latitude=_parse_float(request.form.get('latitude'), default=0.0, min_val=-90, max_val=90),
            longitude=_parse_float(request.form.get('longitude'), default=0.0, min_val=-180, max_val=180),
            safety_score=_parse_float(request.form.get('safety_score'), default=85.0, min_val=0, max_val=100),
            entry_fee=request.form.get('entry_fee'),
            timing=request.form.get('timing'),
            contact=request.form.get('contact'),
            image=img_name
        )
        except (TypeError, ValueError):
            flash('Invalid coordinates or safety score.', 'danger')
            return render_template('admin/place_form.html', place=None)
        db.session.add(p)
        db.session.commit()
        flash('Place added!', 'success')
        return redirect(url_for('main.admin_places'))
    return render_template('admin/place_form.html', place=None)

@main.route('/admin/places/<int:pid>/edit', methods=['GET','POST'])
@login_required
@admin_required
def admin_edit_place(pid):
    p = TouristPlace.query.get_or_404(pid)
    if request.method == 'POST':
        img = request.files.get('image')
        if img and img.filename:
            p.image = save_upload(img, 'place') or p.image
        p.name = request.form.get('name')
        p.description = request.form.get('description')
        p.category = request.form.get('category')
        p.address = request.form.get('address')
        try:
            p.latitude = _parse_float(request.form.get('latitude'), default=p.latitude, min_val=-90, max_val=90)
            p.longitude = _parse_float(request.form.get('longitude'), default=p.longitude, min_val=-180, max_val=180)
            p.safety_score = _parse_float(request.form.get('safety_score'), default=p.safety_score, min_val=0, max_val=100)
        except (TypeError, ValueError):
            flash('Invalid coordinates or safety score.', 'danger')
            return render_template('admin/place_form.html', place=p)
        p.entry_fee = request.form.get('entry_fee')
        p.timing = request.form.get('timing')
        p.contact = request.form.get('contact')
        db.session.commit()
        flash('Place updated!', 'success')
        return redirect(url_for('main.admin_places'))
    return render_template('admin/place_form.html', place=p)

@main.route('/admin/places/<int:pid>/delete', methods=['POST'])
@login_required
@admin_required
def admin_delete_place(pid):
    p = TouristPlace.query.get_or_404(pid)
    db.session.delete(p)
    db.session.commit()
    flash('Place deleted.', 'info')
    return redirect(url_for('main.admin_places'))

# Admin: Incidents
@main.route('/admin/incidents')
@login_required
@admin_required
def admin_incidents():
    status_filter = request.args.get('status','')
    query = Incident.query
    if status_filter:
        query = query.filter_by(status=status_filter)
    incidents = query.order_by('-created_at').all()
    return render_template('admin/incidents.html', incidents=incidents, status_filter=status_filter)

@main.route('/admin/incidents/<int:iid>/update', methods=['POST'])
@login_required
@admin_required
def update_incident(iid):
    inc = Incident.query.get_or_404(iid)
    inc.status = request.form.get('status', inc.status)
    inc.admin_note = request.form.get('admin_note', '')
    inc.updated_at = utcnow()
    db.session.commit()
    add_notification(inc.user_id, f'Incident #{inc.id} Updated',
                     f'Status changed to {inc.status}. {inc.admin_note}', 'info')
    flash('Incident updated!', 'success')
    return redirect(url_for('main.admin_incidents'))

# Admin: SOS Management
@main.route('/admin/sos')
@login_required
@admin_required
def admin_sos():
    sos_alerts = SOSAlert.query.order_by('status', '-created_at').all()
    return render_template('admin/sos.html', sos_alerts=sos_alerts)

@main.route('/admin/sos/<int:sid>/resolve', methods=['POST'])
@login_required
@admin_required
def resolve_sos(sid):
    s = SOSAlert.query.get_or_404(sid)
    s.status = 'resolved'
    s.resolved_at = utcnow()
    s.resolved_by = current_user.id
    db.session.commit()
    add_notification(
        s.user_id, 'SOS Resolved',
        'Your SOS alert has been resolved by admin.', 'success',
        category='sos', related_user_id=s.user_id,
    )
    return jsonify({'status': 'ok'})

# Admin: Danger Zones
@main.route('/admin/danger-zones')
@login_required
@admin_required
def admin_danger_zones():
    zones = DangerZone.query.all()
    return render_template('admin/danger_zones.html', zones=zones,
                           api_key=current_app.config['GOOGLE_MAPS_API_KEY'])

@main.route('/admin/danger-zones/add', methods=['GET','POST'])
@login_required
@admin_required
def admin_add_danger_zone():
    if request.method == 'POST':
        try:
            lat = _parse_float(request.form.get('latitude'), min_val=-90, max_val=90)
            lng = _parse_float(request.form.get('longitude'), min_val=-180, max_val=180)
            radius = _parse_float(request.form.get('radius'), default=500.0, min_val=1)
            if lat is None or lng is None:
                raise ValueError()
        except (TypeError, ValueError):
            flash('Enter valid coordinates and a positive radius.', 'danger')
            return render_template('admin/danger_zone_form.html', zone=None, api_key=current_app.config['GOOGLE_MAPS_API_KEY'])
        z = DangerZone(
            name=request.form.get('name'),
            description=request.form.get('description'),
            latitude=lat,
            longitude=lng,
            radius=radius,
            risk_level=request.form.get('risk_level', 'medium'),
            is_active='is_active' in request.form
        )
        db.session.add(z)
        db.session.commit()
        flash('Danger zone created!', 'success')
        return redirect(url_for('main.admin_danger_zones'))
    return render_template('admin/danger_zone_form.html', zone=None,
                           api_key=current_app.config['GOOGLE_MAPS_API_KEY'])

@main.route('/admin/danger-zones/<int:zid>/edit', methods=['GET','POST'])
@login_required
@admin_required
def admin_edit_danger_zone(zid):
    z = DangerZone.query.get_or_404(zid)
    if request.method == 'POST':
        z.name = request.form.get('name')
        z.description = request.form.get('description')
        try:
            lat = _parse_float(request.form.get('latitude'), min_val=-90, max_val=90)
            lng = _parse_float(request.form.get('longitude'), min_val=-180, max_val=180)
            radius = _parse_float(request.form.get('radius'), default=z.radius, min_val=1)
            if lat is None or lng is None:
                raise ValueError()
        except (TypeError, ValueError):
            flash('Enter valid coordinates and a positive radius.', 'danger')
            return render_template('admin/danger_zone_form.html', zone=z, api_key=current_app.config['GOOGLE_MAPS_API_KEY'])
        z.latitude = lat
        z.longitude = lng
        z.radius = radius
        z.risk_level = request.form.get('risk_level', 'medium')
        z.is_active = 'is_active' in request.form
        db.session.commit()
        flash('Danger zone updated!', 'success')
        return redirect(url_for('main.admin_danger_zones'))
    return render_template('admin/danger_zone_form.html', zone=z,
                           api_key=current_app.config['GOOGLE_MAPS_API_KEY'])

@main.route('/admin/danger-zones/<int:zid>/delete', methods=['POST'])
@login_required
@admin_required
def admin_delete_danger_zone(zid):
    z = DangerZone.query.get_or_404(zid)
    db.session.delete(z)
    db.session.commit()
    flash('Zone deleted.', 'info')
    return redirect(url_for('main.admin_danger_zones'))

# Admin: Live Map
@main.route('/admin/live-map')
@login_required
@admin_required
def admin_live_map():
    tourists = User.query.filter_by(role='tourist').all()
    tourist_data = []
    for t in tourists:
        loc = (
            CurrentLocation.query.filter_by(user_id=t.id).first()
            if t.location_sharing_enabled else None
        )
        tourist_data.append({
            'id': t.id, 'name': t.name, 'email': t.email,
            'lat': loc.latitude if loc else None,
            'lng': loc.longitude if loc else None,
            'updated': loc.timestamp.strftime('%H:%M:%S') if loc else 'Never'
        })
    zones = DangerZone.query.filter_by(is_active=True).all()
    return render_template('admin/live_map.html', tourist_data=tourist_data, zones=zones,
                           api_key=current_app.config['GOOGLE_MAPS_API_KEY'])

# Admin: Analytics
@main.route('/admin/analytics')
@login_required
@admin_required
def admin_analytics():
    tourist_months = Counter(
        user.created_at.strftime('%Y-%m')
        for user in User.query.filter_by(role='tourist').all()
        if user.created_at
    )
    tourists_by_month = sorted(tourist_months.items())

    incidents_by_type = sorted(Counter(
        incident.incident_type
        for incident in Incident.query.all()
    ).items(), key=lambda item: str(item[0]))

    sos_months = Counter(
        alert.created_at.strftime('%Y-%m')
        for alert in SOSAlert.query.all()
        if alert.created_at
    )
    sos_by_month = sorted(sos_months.items())

    visits_by_place = Counter(item.place_id for item in TravelHistory.query.all())
    popular_places = sorted(
        (
            (place.name, visits)
            for place_id, visits in visits_by_place.items()
            if (place := TouristPlace.objects(id=place_id).first()) is not None
        ),
        key=lambda item: item[1],
        reverse=True,
    )[:5]

    return render_template('admin/analytics.html',
                           tourists_by_month=tourists_by_month,
                           incidents_by_type=incidents_by_type,
                           sos_by_month=sos_by_month,
                           popular_places=popular_places)

# Admin: Reports (PDF + CSV)
@main.route('/admin/reports')
@login_required
@admin_required
def admin_reports():
    return render_template('admin/reports.html')

@main.route('/admin/reports/incidents/pdf')
@login_required
@admin_required
def report_incidents_pdf():
    from reportlab.lib.pagesizes import letter, landscape
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib.units import inch
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(letter))
    styles = getSampleStyleSheet()
    elements = [Paragraph("Incident Report - Smart Tourist Safety", styles['Title']),
                Spacer(1, 0.2*inch)]
    data = [['ID','Tourist','Type','Status','Location','Date']]
    for i in Incident.query.order_by('-created_at').all():
        data.append([str(i.id), i.user.name if i.user else 'Deleted User', i.incident_type or '', i.status,
                     f"{i.latitude:.4f},{i.longitude:.4f}" if i.latitude else 'N/A',
                     i.created_at.strftime('%Y-%m-%d %H:%M')])
    t = Table(data, repeatRows=1)
    t.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#1a73e8')),
        ('TEXTCOLOR', (0,0), (-1,0), colors.white),
        ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
        ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, colors.HexColor('#f8f9fa')]),
        ('GRID', (0,0), (-1,-1), 0.5, colors.grey),
        ('FONTSIZE', (0,0), (-1,-1), 9),
        ('PADDING', (0,0), (-1,-1), 6),
    ]))
    elements.append(t)
    doc.build(elements)
    buf.seek(0)
    return send_file(buf, download_name='incidents_report.pdf', mimetype='application/pdf')

@main.route('/admin/reports/tourists/csv')
@login_required
@admin_required
def report_tourists_csv():
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(['ID','Name','Email','Phone','Registered','Last Seen','Active'])
    for u in User.query.filter_by(role='tourist').all():
        w.writerow([u.id, _csv_safe(u.name), _csv_safe(u.email), _csv_safe(u.phone or ''),
                    u.created_at.strftime('%Y-%m-%d') if u.created_at else '',
                    u.last_seen.strftime('%Y-%m-%d') if u.last_seen else '',
                    u.is_active_user])
    buf.seek(0)
    return send_file(io.BytesIO(buf.getvalue().encode()), download_name='tourists.csv', mimetype='text/csv')

@main.route('/admin/reports/sos/csv')
@login_required
@admin_required
def report_sos_csv():
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(['ID','Tourist','Latitude','Longitude','Message','Status','Created','Resolved'])
    for s in SOSAlert.query.order_by('-created_at').all():
        w.writerow([s.id, _csv_safe(s.user.name if s.user else 'Deleted User'),
                    s.latitude if s.latitude is not None else '',
                    s.longitude if s.longitude is not None else '',
                    _csv_safe(s.message), _csv_safe(s.status),
                    s.created_at.strftime('%Y-%m-%d %H:%M') if s.created_at else '',
                    s.resolved_at.strftime('%Y-%m-%d %H:%M') if s.resolved_at else ''])
    buf.seek(0)
    return send_file(io.BytesIO(buf.getvalue().encode()), download_name='sos_report.csv', mimetype='text/csv')

# Serve uploaded files
@main.route('/uploads/<filename>')
@login_required
def uploaded_file(filename):
    safe_name = os.path.basename(filename)
    if safe_name != filename:
        abort(404)
    if current_user.role != 'admin':
        incident = Incident.objects(photo=safe_name).first()
        owns_profile_photo = User.objects(
            id=current_user.id, profile_pic=safe_name
        ).first() is not None
        if incident is not None:
            if incident.user_id != current_user.id:
                abort(403)
        elif not owns_profile_photo and TouristPlace.objects(image=safe_name).first() is None:
            abort(404)
    return send_from_directory(current_app.config['UPLOAD_FOLDER'], safe_name)

# API: get all danger zones
@main.route('/api/danger-zones')
@login_required
def api_danger_zones():
    zones = DangerZone.query.filter_by(is_active=True).all()
    return jsonify([{
        'id': z.id, 'name': z.name, 'lat': z.latitude, 'lng': z.longitude,
        'radius': z.radius, 'risk': z.risk_level, 'description': z.description
    } for z in zones])

# API: get all places
@main.route('/api/places')
@login_required
def api_places():
    places = TouristPlace.query.all()
    return jsonify([{
        'id': p.id, 'name': p.name, 'lat': p.latitude, 'lng': p.longitude,
        'category': p.category, 'safety_score': p.safety_score, 'image': p.image
    } for p in places])
