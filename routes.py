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
    send_file,
    send_from_directory,
    url_for,
)
from flask_login import current_user, login_required, login_user, logout_user
from models import (
    CurrentLocation,
    DangerZone,
    EmergencyContact,
    Favourite,
    Incident,
    Notification,
    Review,
    SOSAlert,
    TouristPlace,
    TravelHistory,
    User,
    db,
)
from werkzeug.utils import secure_filename

main = Blueprint('main', __name__)

# ─── Helpers ───────────────────────────────────────────────────────────────

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in current_app.config['ALLOWED_EXTENSIONS']

def save_upload(file, prefix='file'):
    if file and allowed_file(file.filename):
        header = file.stream.read(12)
        file.stream.seek(0)
        valid_signatures = (header.startswith(b'\x89PNG\r\n\x1a\n') or header.startswith(b'\xff\xd8\xff') or header.startswith(b'RIFF') and header[8:12] == b'WEBP')
        if not valid_signatures:
            return None
        original = secure_filename(file.filename)
        if not original:
            return None
        import secrets
        filename = secure_filename(f"{prefix}_{secrets.token_hex(12)}_{original}")
        path = os.path.join(current_app.config['UPLOAD_FOLDER'], filename)
        file.save(path)
        return filename
    return None

def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated or current_user.role != 'admin':
            flash('Admin access required.', 'danger')
            return redirect(url_for('main.index'))
        return f(*args, **kwargs)
    return decorated

def haversine(lat1, lon1, lat2, lon2):
    R = 6371000
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi/2)**2 + math.cos(phi1)*math.cos(phi2)*math.sin(dlambda/2)**2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1-a))

def add_notification(user_id, title, message, notif_type='info'):
    n = Notification(user_id=user_id, title=title, message=message, notif_type=notif_type)
    db.session.add(n)
    db.session.commit()

# ─── Auth ──────────────────────────────────────────────────────────────────

@main.route('/healthz')
def healthz():
    try:
        import mongoengine
        mongoengine.get_connection().admin.command('ping')
        return jsonify({'status': 'ok'}), 200
    except Exception:
        current_app.logger.exception('Health check failed')
        return jsonify({'status': 'error'}), 503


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
        email = request.form.get('email','').strip().lower()
        phone = request.form.get('phone','').strip()
        password = request.form.get('password','')
        if not name or not email or not password:
            flash('All fields are required.', 'danger')
            return render_template('register.html')
        if len(name) > 100 or len(email) > 120 or '@' not in email or len(password) < 10:
            flash('Enter valid details. Password must be at least 10 characters.', 'danger')
            return render_template('register.html')
        if User.query.filter_by(email=email).first():
            flash('Email already registered.', 'danger')
            return render_template('register.html')
        u = User(name=name, email=email, phone=phone, role='tourist')
        u.set_password(password)
        db.session.add(u)
        ec_name = request.form.get('ecName', '').strip()[:100]
        ec_phone = request.form.get('ecPhone', '').strip()[:20]
        ec_relation = request.form.get('ecRelation', '').strip()[:50]
        if ec_name and ec_phone:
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
            db.session.commit()
            if u.role == 'admin':
                return redirect(url_for('main.admin_dashboard'))
            return redirect(url_for('main.tourist_dashboard'))
        flash('Invalid credentials.', 'danger')
    return render_template('login.html')

@main.route('/logout', methods=['POST'])
@login_required
def logout():
    logout_user()
    flash('Logged out successfully.', 'info')
    return redirect(url_for('main.index'))

# ─── Tourist Dashboard ─────────────────────────────────────────────────────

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

# ─── Tourist Places ─────────────────────────────────────────────────────────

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

# ─── Reviews ────────────────────────────────────────────────────────────────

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

# ─── Favourites ─────────────────────────────────────────────────────────────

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

# ─── Travel History ──────────────────────────────────────────────────────────

@main.route('/travel-history')
@login_required
def travel_history():
    history = TravelHistory.query.filter_by(user_id=current_user.id).order_by('-visited_at').all()
    return render_template('tourist/travel_history.html', history=history)

# ─── Maps ────────────────────────────────────────────────────────────────────

@main.route('/map')
@login_required
def map_view():
    places = TouristPlace.query.all()
    danger_zones = DangerZone.query.filter_by(is_active=True).all()
    return render_template('tourist/map.html', places=places, danger_zones=danger_zones,
                           api_key=current_app.config['GOOGLE_MAPS_API_KEY'])

# ─── SOS ─────────────────────────────────────────────────────────────────────

@main.route('/sos', methods=['GET','POST'])
@login_required
def sos():
    if request.method == 'POST':
        lat, lng = request.form.get('latitude'), request.form.get('longitude')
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
            Notification(user_id=admin.id, title=f'SOS from {current_user.name}',
                         message='A tourist has triggered an emergency SOS. Open the SOS console for details.',
                         notif_type='danger').save()
        my_sos = SOSAlert.query.filter_by(user_id=current_user.id).order_by('-created_at').all()
        flash('SOS alert recorded. If you are in immediate danger, contact local emergency services too.', 'success')
        return redirect(url_for('main.sos'))
    my_sos = SOSAlert.query.filter_by(user_id=current_user.id).order_by('-created_at').all()
    return render_template('tourist/sos.html', my_sos=my_sos)

@main.route('/sos/quick', methods=['POST'])
@login_required
def quick_sos():
    data = request.get_json(silent=True) or {}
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
        Notification(user_id=admin.id, title=f'QUICK SOS from {current_user.name}',
                     message='A tourist has triggered an emergency SOS. Open the SOS console for details.',
                     notif_type='danger').save()
    return jsonify({'status': 'ok', 'id': alert.id}), 201

# ─── Incident Reporting ───────────────────────────────────────────────────────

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

# ─── Emergency Contacts ───────────────────────────────────────────────────────

@main.route('/emergency-contacts')
@login_required
def emergency_contacts():
    contacts = EmergencyContact.query.filter_by(user_id=current_user.id).all()
    return render_template('tourist/emergency_contacts.html', contacts=contacts)

@main.route('/emergency-contacts/add', methods=['GET','POST'])
@login_required
def add_emergency_contact():
    if request.method == 'POST':
        c = EmergencyContact(
            user_id=current_user.id,
            name=request.form.get('name'),
            phone=request.form.get('phone'),
            relation=request.form.get('relation'),
            email=request.form.get('email'),
            is_primary='is_primary' in request.form
        )
        db.session.add(c)
        db.session.commit()
        flash('Contact added!', 'success')
        return redirect(url_for('main.emergency_contacts'))
    return render_template('tourist/emergency_contact_form.html', contact=None)

@main.route('/emergency-contacts/<int:cid>/edit', methods=['GET','POST'])
@login_required
def edit_emergency_contact(cid):
    c = EmergencyContact.query.get_or_404(cid)
    if c.user_id != current_user.id:
        flash('Unauthorized.', 'danger')
        return redirect(url_for('main.emergency_contacts'))
    if request.method == 'POST':
        c.name = request.form.get('name')
        c.phone = request.form.get('phone')
        c.relation = request.form.get('relation')
        c.email = request.form.get('email')
        c.is_primary = 'is_primary' in request.form
        db.session.commit()
        flash('Contact updated!', 'success')
        return redirect(url_for('main.emergency_contacts'))
    return render_template('tourist/emergency_contact_form.html', contact=c)

@main.route('/emergency-contacts/<int:cid>/delete', methods=['POST'])
@login_required
def delete_emergency_contact(cid):
    c = EmergencyContact.query.get_or_404(cid)
    if c.user_id != current_user.id:
        flash('Unauthorized.', 'danger')
    else:
        db.session.delete(c)
        db.session.commit()
        flash('Contact deleted.', 'info')
    return redirect(url_for('main.emergency_contacts'))

# ─── Notifications ────────────────────────────────────────────────────────────

@main.route('/notifications')
@login_required
def notifications():
    notifs = Notification.query.filter_by(user_id=current_user.id).order_by('-created_at').all()
    for n in notifs:
        n.is_read = True
    db.session.commit()
    return render_template('tourist/notifications.html', notifications=notifs)

@main.route('/notifications/count')
@login_required
def notif_count():
    count = Notification.query.filter_by(user_id=current_user.id, is_read=False).count()
    return jsonify({'count': count})

# ─── Live Location ────────────────────────────────────────────────────────────

@main.route('/location/update', methods=['POST'])
@login_required
def update_location():
    data = request.get_json(silent=True) or {}
    try:
        lat, lng = float(data['lat']), float(data['lng'])
        accuracy = float(data['accuracy']) if data.get('accuracy') is not None else None
        if not -90 <= lat <= 90 or not -180 <= lng <= 180:
            raise ValueError()
    except (KeyError, TypeError, ValueError):
        return jsonify({'error': 'Valid latitude and longitude are required.'}), 400

    # Update one current-location record per tourist. Existing historical LiveLocation
    # documents are left untouched; this avoids destructive cleanup of older data.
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
            if recent is None:
                Notification(user_id=current_user.id, title=title,
                    message=f'You are inside a {zone.risk_level} risk zone: {zone.name}',
                    notif_type='warning').save()
    return jsonify({'status': 'ok', 'warnings': warnings})

# ─── Safe Route Check ─────────────────────────────────────────────────────────

@main.route('/safe-route', methods=['POST'])
@login_required
def safe_route():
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

# ─── Nearby Services ──────────────────────────────────────────────────────────

@main.route('/nearby-services')
@login_required
def nearby_services():
    # Google Maps renders the map; Google Places supplies POI data.
    return render_template(
        'tourist/nearby_services.html',
        api_key=current_app.config.get('GOOGLE_MAPS_API_KEY', '')
    )

def _google_places_api_keys():
    keys = []
    for value in (
        current_app.config.get('GOOGLE_PLACES_API_KEY'),
        current_app.config.get('GOOGLE_PLACES_API_KEY_FALLBACK'),
        current_app.config.get('GOOGLE_MAPS_API_KEY'),
    ):
        key = value.strip() if isinstance(value, str) else ''
        if key and key not in keys:
            keys.append(key)
    return keys


def _google_places(lat, lon, radius, dataset):
    """Fetch Google Places API (New) POIs server-side and normalize them."""
    api_keys = _google_places_api_keys()
    if not api_keys:
        return None, (jsonify({'error': 'Google Places API key is not configured. Add GOOGLE_PLACES_API_KEY to your .env file.'}), 503)

    if dataset == 'tourism':
        type_categories = (
            ('tourist_attraction', 'attraction'),
            ('museum', 'museum'),
            ('park', 'nature'),
        )
    elif dataset == 'hospitality':
        type_categories = (
            ('lodging', 'hotel'),
            ('restaurant', 'restaurant'),
        )
    else:
        type_categories = (
            ('hospital', 'hospital'),
            ('pharmacy', 'pharmacy'),
            ('police', 'police'),
            ('atm', 'atm'),
            ('gas_station', 'gas_station'),
            ('lodging', 'hotel'),
            ('restaurant', 'restaurant'),
        )

    output = []
    seen = set()
    for google_type, category in type_categories:
        url = 'https://places.googleapis.com/v1/places:searchNearby'
        body = json.dumps({
            'includedTypes': [google_type],
            'locationRestriction': {
                'circle': {
                    'center': {'latitude': lat, 'longitude': lon},
                    'radius': float(radius),
                }
            },
            'maxResultCount': 20,
        }).encode('utf-8')
        # Photos are requested for both attractions and essential services.
        # Google returns an empty/missing photos array for places without imagery.
        field_mask = 'places.id,places.displayName,places.formattedAddress,places.location,places.types,places.rating,places.userRatingCount,places.photos'
        data = None
        last_http_error = None
        last_request_error = None
        succeeded = False
        for api_key in api_keys:
            try:
                req = urllib.request.Request(
                    url,
                    data=body,
                    headers={
                        'Content-Type': 'application/json',
                        'X-Goog-Api-Key': api_key,
                        'X-Goog-FieldMask': field_mask,
                        'User-Agent': 'SAFORA-Tourist-Safety/1.0',
                    },
                    method='POST',
                )
                with urllib.request.urlopen(req, timeout=20) as response:
                    data = json.loads(response.read().decode('utf-8'))
                succeeded = True
                break
            except urllib.error.HTTPError as exc:
                last_http_error = exc
                current_app.logger.warning('Google Places (New) HTTP %s (%s); trying another configured key.', exc.code, google_type)
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
                last_request_error = exc
                current_app.logger.warning('Google Places %s request failed; trying another configured key: %s', google_type, exc)
        if not succeeded and last_http_error is not None:
            exc = last_http_error
            detail = ''
            try:
                payload = json.loads(exc.read().decode('utf-8', errors='replace'))
                detail = payload.get('error', {}).get('message') or payload.get('message') or ''
            except (TypeError, ValueError, json.JSONDecodeError):
                pass
            current_app.logger.warning('Google Places (New) HTTP %s (%s): %s', exc.code, google_type, detail)
            status = 503 if exc.code in (429, 502, 503, 504) else 502
            return None, (jsonify({'error': f'Google Places rejected the {dataset} search (HTTP {exc.code}).', 'provider_status': exc.code}), status)
        if not succeeded:
            current_app.logger.warning('Google Places %s request failed after trying configured keys: %s', google_type, last_request_error)
            return None, (jsonify({'error': 'Google Places is temporarily unavailable. Please retry shortly.'}), 503)
        if not isinstance(data, dict):
            return None, (jsonify({'error': 'Google Places returned an invalid response.'}), 502)

        for place in data.get('places', []):
            place_id = place.get('id')
            location = place.get('location') or {}
            lat_value = location.get('latitude')
            lng_value = location.get('longitude')
            if lat_value is None or lng_value is None:
                continue
            google_types = place.get('types') or []
            if dataset != 'tourism' and google_type not in google_types:
                continue
            unique_id = place_id or f"{lng_value}:{lat_value}:{category}"
            if unique_id in seen:
                continue
            seen.add(unique_id)

            if dataset == 'tourism':
                if 'museum' in google_types:
                    result_category = 'museum'
                elif 'park' in google_types:
                    result_category = 'nature'
                else:
                    result_category = category
            else:
                result_category = category

            defaults = {
                'hospital': 'Hospital / Clinic',
                'pharmacy': 'Pharmacy',
                'police': 'Police Station',
                'atm': 'ATM',
                'gas_station': 'Petrol Pump',
                'hotel': 'Hotel',
                'restaurant': 'Restaurant',
            }
            labels = {
                'attraction': 'Tourist Attraction',
                'heritage': 'Heritage Site',
                'nature': 'Park / Garden',
                'museum': 'Museum',
            }
            photos = place.get('photos') or []
            first_photo = next((photo for photo in photos if isinstance(photo, dict) and photo.get('name')), {})
            photo_attributions = [
                {
                    'display_name': item.get('displayName'),
                    'uri': item.get('uri'),
                }
                for item in (first_photo.get('authorAttributions') or [])
                if isinstance(item, dict) and item.get('displayName')
            ]
            output.append({
                'properties': {
                    'id': unique_id,
                    'name': (
                        (place.get('displayName') or {}).get('text')
                        or labels.get(result_category)
                        or defaults.get(result_category)
                        or 'Place'
                    ),
                    'address': place.get('formattedAddress') or 'Address not available',
                    'category': result_category,
                    'categories': google_types,
                    'rating': place.get('rating'),
                    'user_rating_count': place.get('userRatingCount'),
                    'place_id': place_id,
                    'photo_name': first_photo.get('name'),
                    'photo_attributions': photo_attributions,
                    'google_maps_url': f"https://www.google.com/maps/place/?q=place_id:{place_id}" if place_id else None,
                },
                'geometry': {'coordinates': [float(lng_value), float(lat_value)]}
            })
    return {'features': output, 'count': len(output), 'provider': 'Google Places'}, None


def _google_place_reviews(place_id):
    """Fetch current Google Places rating and reviews for one place."""
    api_keys = _google_places_api_keys()
    if not api_keys:
        return None, (jsonify({'error': 'Google Places API key is not configured.'}), 503)

    url = 'https://places.googleapis.com/v1/places/' + urllib.parse.quote(place_id, safe='')
    data = None
    last_http_error = None
    last_request_error = None
    succeeded = False
    for api_key in api_keys:
        req = urllib.request.Request(
            url,
            headers={
                'X-Goog-Api-Key': api_key,
                'X-Goog-FieldMask': 'rating,userRatingCount,reviews',
                'User-Agent': 'SAFORA-Tourist-Safety/1.0',
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as response:
                data = json.loads(response.read().decode('utf-8'))
            succeeded = True
            break
        except urllib.error.HTTPError as exc:
            last_http_error = exc
            current_app.logger.warning('Google Places review request failed (HTTP %s); trying another configured key.', exc.code)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_request_error = exc
            current_app.logger.warning('Google Places review request failed; trying another configured key: %s', exc)
    if not succeeded and last_http_error is not None:
        exc = last_http_error
        current_app.logger.warning('Google Places review request failed (HTTP %s).', exc.code)
        status = 503 if exc.code in (429, 502, 503, 504) else 502
        return None, (jsonify({'error': f'Google Places rejected the reviews request (HTTP {exc.code}).'}), status)
    if not succeeded:
        current_app.logger.warning('Google Places review request failed after trying configured keys: %s', last_request_error)
        return None, (jsonify({'error': 'Google Places reviews are temporarily unavailable. Please retry shortly.'}), 503)
    if not isinstance(data, dict):
        return None, (jsonify({'error': 'Google Places returned an invalid reviews response.'}), 502)

    reviews = []
    for review in data.get('reviews') or []:
        if not isinstance(review, dict):
            continue
        author = review.get('authorAttribution') or {}
        review_text = review.get('text') or {}
        reviews.append({
            'rating': review.get('rating'),
            'text': review_text.get('text') if isinstance(review_text, dict) else '',
            'relative_publish_time': review.get('relativePublishTimeDescription'),
            'author_name': author.get('displayName') if isinstance(author, dict) else None,
            'author_uri': author.get('uri') if isinstance(author, dict) else None,
            'google_maps_uri': review.get('googleMapsUri'),
        })

    return {
        'rating': data.get('rating'),
        'user_rating_count': data.get('userRatingCount'),
        'reviews': reviews,
    }, None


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

# ─── Nearby Places ────────────────────────────────────────────────────────────

@main.route('/nearby-places')
@login_required
def nearby_places():
    # Tourist attractions are discovered live from Google Places using visitor GPS.
    return render_template(
        'tourist/nearby_places.html',
        api_key=current_app.config.get('GOOGLE_MAPS_API_KEY', '')
    )

# ─── Profile ──────────────────────────────────────────────────────────────────

@main.route('/profile', methods=['GET','POST'])
@login_required
def profile():
    if request.method == 'POST':
        current_user.name = request.form.get('name', current_user.name)
        current_user.phone = request.form.get('phone', current_user.phone)
        new_pw = request.form.get('new_password', '')
        if new_pw:
            current_pw = request.form.get('current_password', '')
            if not current_user.check_password(current_pw):
                flash('Current password is incorrect.', 'danger')
                return redirect(url_for('main.profile'))
            if len(new_pw) < 10:
                flash('New password must be at least 10 characters.', 'danger')
                return redirect(url_for('main.profile'))
            current_user.set_password(new_pw)
        db.session.commit()
        flash('Profile updated!', 'success')
        return redirect(url_for('main.profile'))
    return render_template('tourist/profile.html')

# ═══════════════════════════════════════════════════════════════════════════════
# ADMIN ROUTES
# ═══════════════════════════════════════════════════════════════════════════════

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
    loc = CurrentLocation.query.filter_by(user_id=uid).first()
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
    add_notification(s.user_id, '✅ SOS Resolved', 'Your SOS alert has been resolved by admin.', 'success')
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
        loc = CurrentLocation.query.filter_by(user_id=t.id).first()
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
        if incident is not None and incident.user_id != current_user.id:
            abort(403)
        if incident is None and TouristPlace.objects(image=safe_name).first() is None:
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
