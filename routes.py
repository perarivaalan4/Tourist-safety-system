from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify, send_file, current_app
from flask_login import login_user, logout_user, login_required, current_user
from models import db, User, TouristPlace, LiveLocation, SOSAlert, Incident, DangerZone, EmergencyContact, Review, Favourite, TravelHistory, Notification
from datetime import datetime
from functools import wraps
import os, csv, io, math, json, urllib.parse, urllib.request, urllib.error
from werkzeug.utils import secure_filename

main = Blueprint('main', __name__)

# ─── Helpers ───────────────────────────────────────────────────────────────

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in current_app.config['ALLOWED_EXTENSIONS']

def save_upload(file, prefix='file'):
    if file and allowed_file(file.filename):
        filename = secure_filename(f"{prefix}_{int(datetime.utcnow().timestamp())}_{file.filename}")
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
        if User.query.filter_by(email=email).first():
            flash('Email already registered.', 'danger')
            return render_template('register.html')
        u = User(name=name, email=email, phone=phone, role='tourist')
        u.set_password(password)
        db.session.add(u)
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
        if u and u.check_password(password):
            login_user(u)
            u.last_seen = datetime.utcnow()
            db.session.commit()
            if u.role == 'admin':
                return redirect(url_for('main.admin_dashboard'))
            return redirect(url_for('main.tourist_dashboard'))
        flash('Invalid credentials.', 'danger')
    return render_template('login.html')

@main.route('/logout')
@login_required
def logout():
    logout_user()
    flash('Logged out successfully.', 'info')
    return redirect(url_for('main.index'))

# ─── Tourist Dashboard ─────────────────────────────────────────────────────

@main.route('/dashboard')
@login_required
def tourist_dashboard():
    places = TouristPlace.query.limit(6).all()
    recent_incidents = Incident.query.filter_by(user_id=current_user.id).order_by(Incident.created_at.desc()).limit(5).all()
    notifications = Notification.query.filter_by(user_id=current_user.id, is_read=False).order_by(Notification.created_at.desc()).limit(5).all()
    fav_count = Favourite.query.filter_by(user_id=current_user.id).count()
    history_count = TravelHistory.query.filter_by(user_id=current_user.id).count()
    return render_template('tourist/dashboard.html', places=places,
                           recent_incidents=recent_incidents, notifications=notifications,
                           fav_count=fav_count, history_count=history_count)

# ─── Tourist Places ─────────────────────────────────────────────────────────

@main.route('/places')
@login_required
def places():
    q = request.args.get('q','')
    cat = request.args.get('category','')
    query = TouristPlace.query
    if q:
        query = query.filter(TouristPlace.name.ilike(f'%{q}%') | TouristPlace.address.ilike(f'%{q}%'))
    if cat:
        query = query.filter_by(category=cat)
    places = query.all()
    categories = db.session.query(TouristPlace.category).distinct().all()
    fav_ids = [f.place_id for f in Favourite.query.filter_by(user_id=current_user.id).all()]
    return render_template('tourist/places.html', places=places, categories=[c[0] for c in categories],
                           fav_ids=fav_ids, q=q, cat=cat)

@main.route('/places/<int:place_id>')
@login_required
def place_detail(place_id):
    place = TouristPlace.query.get_or_404(place_id)
    reviews = Review.query.filter_by(place_id=place_id).order_by(Review.created_at.desc()).all()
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
    rating = int(request.form.get('rating', 3))
    comment = request.form.get('comment','')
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
    history = TravelHistory.query.filter_by(user_id=current_user.id).order_by(TravelHistory.visited_at.desc()).all()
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
        lat = request.form.get('latitude')
        lng = request.form.get('longitude')
        msg = request.form.get('message','Emergency SOS!')
        alert = SOSAlert(user_id=current_user.id,
                         latitude=float(lat) if lat else None,
                         longitude=float(lng) if lng else None,
                         message=msg)
        db.session.add(alert)
        # notify all admins
        admins = User.query.filter_by(role='admin').all()
        for admin in admins:
            add_notification(admin.id, f'🆘 SOS from {current_user.name}',
                             f'{current_user.name} triggered SOS at {datetime.utcnow().strftime("%H:%M")}', 'danger')
        db.session.commit()
        flash('SOS Alert sent! Help is on the way.', 'success')
        return redirect(url_for('main.sos'))
    my_sos = SOSAlert.query.filter_by(user_id=current_user.id).order_by(SOSAlert.created_at.desc()).all()
    return render_template('tourist/sos.html', my_sos=my_sos)

@main.route('/sos/quick', methods=['POST'])
@login_required
def quick_sos():
    data = request.json
    alert = SOSAlert(user_id=current_user.id,
                     latitude=data.get('lat'), longitude=data.get('lng'),
                     message='Quick SOS - Emergency!')
    db.session.add(alert)
    admins = User.query.filter_by(role='admin').all()
    for admin in admins:
        add_notification(admin.id, f'🆘 QUICK SOS from {current_user.name}', f'Lat:{data.get("lat")} Lng:{data.get("lng")}', 'danger')
    db.session.commit()
    return jsonify({'status': 'ok', 'id': alert.id})

# ─── Incident Reporting ───────────────────────────────────────────────────────

@main.route('/incidents')
@login_required
def incidents():
    my_incidents = Incident.query.filter_by(user_id=current_user.id).order_by(Incident.created_at.desc()).all()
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
        inc = Incident(user_id=current_user.id, incident_type=itype, description=desc,
                       latitude=float(lat) if lat else None,
                       longitude=float(lng) if lng else None, photo=photo)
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
    notifs = Notification.query.filter_by(user_id=current_user.id).order_by(Notification.created_at.desc()).all()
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
    data = request.json
    loc = LiveLocation(user_id=current_user.id, latitude=data['lat'], longitude=data['lng'],
                       accuracy=data.get('accuracy'))
    db.session.add(loc)
    current_user.last_seen = datetime.utcnow()
    db.session.commit()
    # Check danger zones
    zones = DangerZone.query.filter_by(is_active=True).all()
    warnings = []
    for z in zones:
        dist = haversine(data['lat'], data['lng'], z.latitude, z.longitude)
        if dist <= z.radius:
            warnings.append({'name': z.name, 'risk': z.risk_level, 'description': z.description})
            add_notification(current_user.id, f'⚠️ Danger Zone: {z.name}',
                             f'You entered a {z.risk_level} risk zone: {z.name}', 'warning')
    return jsonify({'status': 'ok', 'warnings': warnings})

# ─── Safe Route Check ─────────────────────────────────────────────────────────

@main.route('/safe-route', methods=['POST'])
@login_required
def safe_route():
    data = request.json
    # Simple check: destination in danger zone?
    dest_lat = data.get('dest_lat')
    dest_lng = data.get('dest_lng')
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
    # Google Maps remains responsible for map display. Geoapify supplies POI data.
    return render_template(
        'tourist/nearby_services.html',
        api_key=current_app.config.get('GOOGLE_MAPS_API_KEY', '')
    )


def _geoapify_places(lat, lon, radius, dataset):
    """Fetch Geoapify POIs server-side; return normalized GeoJSON features."""
    api_key = current_app.config.get('GEOAPIFY_API_KEY', '')
    if not api_key:
        return None, (jsonify({'error': 'Geoapify API key is not configured. Add GEOAPIFY_API_KEY to your .env file.'}), 503)

    if dataset == 'tourism':
        categories = ','.join([
            'tourism.attraction', 'tourism.sights', 'entertainment.museum',
            'leisure.park'
        ])
    else:
        # Use documented Geoapify category identifiers. healthcare.doctor was
        # intentionally removed because it can cause a 400 on category validation.
        categories = ','.join([
            'healthcare.hospital', 'healthcare.clinic_or_praxis', 'healthcare.pharmacy',
            'service.police', 'service.financial.atm', 'service.vehicle.fuel'
        ])

    params = urllib.parse.urlencode({
        'categories': categories,
        'filter': f'circle:{lon},{lat},{radius}',
        'bias': f'proximity:{lon},{lat}',
        'limit': 100,
        'apiKey': api_key
    })
    url = 'https://api.geoapify.com/v2/places?' + params
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'SAFORA-Tourist-Safety/1.0'})
        with urllib.request.urlopen(req, timeout=20) as response:
            data = json.loads(response.read().decode('utf-8'))
    except urllib.error.HTTPError as exc:
        # Geoapify often returns a useful JSON explanation for HTTP 400.
        detail = ''
        try:
            payload = json.loads(exc.read().decode('utf-8', errors='replace'))
            detail = payload.get('message') or payload.get('status') or payload.get('error') or ''
        except Exception:
            pass
        current_app.logger.warning('Geoapify HTTP %s (%s): %s', exc.code, dataset, detail)
        status = 400 if exc.code == 400 else (503 if exc.code in (429, 502, 503, 504) else 502)
        message = f'Geoapify rejected the {dataset} search (HTTP {exc.code}).'
        if detail:
            message += f' Details: {str(detail)[:240]}'
        return None, (jsonify({'error': message, 'provider_status': exc.code}), status)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        current_app.logger.warning('Geoapify %s request failed: %s', dataset, exc)
        return None, (jsonify({'error': 'Geoapify is temporarily unavailable. Please retry shortly.'}), 503)

    output = []
    for feature in data.get('features', []):
        props = feature.get('properties') or {}
        coords = ((feature.get('geometry') or {}).get('coordinates') or [])
        if len(coords) < 2:
            continue
        cats = props.get('categories') or []
        if dataset == 'tourism':
            if any(c.startswith('entertainment.museum') for c in cats):
                category = 'museum'
            elif any(c.startswith('leisure.park') for c in cats):
                category = 'nature'
            elif any(c.startswith(('heritage.', 'historic.')) for c in cats):
                category = 'heritage'
            else:
                category = 'attraction'
            defaults = {'attraction': 'Tourist Attraction', 'heritage': 'Heritage Site', 'nature': 'Park / Garden', 'museum': 'Museum'}
        else:
            if any(c.startswith(('healthcare.hospital', 'healthcare.clinic_or_praxis')) for c in cats): category = 'hospital'
            elif any(c.startswith('healthcare.pharmacy') for c in cats): category = 'pharmacy'
            elif any(c.startswith('service.police') for c in cats): category = 'police'
            elif any(c.startswith('service.financial.atm') for c in cats): category = 'atm'
            elif any(c.startswith('service.vehicle.fuel') for c in cats): category = 'gas_station'
            else: continue
            defaults = {'hospital':'Hospital / Clinic','pharmacy':'Pharmacy','police':'Police Station','atm':'ATM','gas_station':'Petrol Pump'}
        output.append({
            'properties': {
                'id': props.get('place_id') or f"{coords[0]}:{coords[1]}",
                'name': props.get('name') or props.get('address_line1') or defaults[category],
                'address': props.get('formatted') or props.get('address_line2') or 'Address not available',
                'category': category,
                'categories': cats
            },
            'geometry': {'coordinates': [coords[0], coords[1]]}
        })
    return {'features': output, 'count': len(output), 'provider': 'Geoapify'}, None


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
    data, error_response = _geoapify_places(lat, lon, radius, dataset)
    if error_response:
        return error_response
    return jsonify(data)


@main.route('/api/nearby-services')
@login_required
def api_nearby_services():
    return _nearby_api('services')


@main.route('/api/nearby-places')
@login_required
def api_nearby_places():
    return _nearby_api('tourism')

# ─── Nearby Places ────────────────────────────────────────────────────────────

@main.route('/nearby-places')
@login_required
def nearby_places():
    # Tourist attractions are discovered live from Geoapify using visitor GPS.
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
        new_pw = request.form.get('new_password')
        if new_pw:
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
    recent_sos = SOSAlert.query.order_by(SOSAlert.created_at.desc()).limit(5).all()
    recent_incidents = Incident.query.order_by(Incident.created_at.desc()).limit(5).all()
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
    u.is_active_user = not u.is_active_user
    db.session.commit()
    return jsonify({'status': 'ok', 'active': u.is_active_user})

@main.route('/admin/tourists/<int:uid>/delete', methods=['POST'])
@login_required
@admin_required
def delete_tourist(uid):
    u = User.query.get_or_404(uid)
    db.session.delete(u)
    db.session.commit()
    flash('Tourist deleted.', 'info')
    return redirect(url_for('main.admin_tourists'))

@main.route('/admin/tourists/<int:uid>/location')
@login_required
@admin_required
def tourist_location(uid):
    u = User.query.get_or_404(uid)
    loc = LiveLocation.query.filter_by(user_id=uid).order_by(LiveLocation.timestamp.desc()).first()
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
        p = TouristPlace(
            name=request.form.get('name'),
            description=request.form.get('description'),
            category=request.form.get('category'),
            address=request.form.get('address'),
            latitude=float(request.form.get('latitude') or 0),
            longitude=float(request.form.get('longitude') or 0),
            safety_score=float(request.form.get('safety_score') or 85),
            entry_fee=request.form.get('entry_fee'),
            timing=request.form.get('timing'),
            contact=request.form.get('contact'),
            image=img_name
        )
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
        p.latitude = float(request.form.get('latitude') or p.latitude)
        p.longitude = float(request.form.get('longitude') or p.longitude)
        p.safety_score = float(request.form.get('safety_score') or p.safety_score)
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
    incidents = query.order_by(Incident.created_at.desc()).all()
    return render_template('admin/incidents.html', incidents=incidents, status_filter=status_filter)

@main.route('/admin/incidents/<int:iid>/update', methods=['POST'])
@login_required
@admin_required
def update_incident(iid):
    inc = Incident.query.get_or_404(iid)
    inc.status = request.form.get('status', inc.status)
    inc.admin_note = request.form.get('admin_note', '')
    inc.updated_at = datetime.utcnow()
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
    sos_alerts = SOSAlert.query.order_by(SOSAlert.created_at.desc()).all()
    return render_template('admin/sos.html', sos_alerts=sos_alerts)

@main.route('/admin/sos/<int:sid>/resolve', methods=['POST'])
@login_required
@admin_required
def resolve_sos(sid):
    s = SOSAlert.query.get_or_404(sid)
    s.status = 'resolved'
    s.resolved_at = datetime.utcnow()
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
        z = DangerZone(
            name=request.form.get('name'),
            description=request.form.get('description'),
            latitude=float(request.form.get('latitude')),
            longitude=float(request.form.get('longitude')),
            radius=float(request.form.get('radius', 500)),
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
        z.latitude = float(request.form.get('latitude'))
        z.longitude = float(request.form.get('longitude'))
        z.radius = float(request.form.get('radius', 500))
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
        loc = LiveLocation.query.filter_by(user_id=t.id).order_by(LiveLocation.timestamp.desc()).first()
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
    from sqlalchemy import func
    # Monthly tourists (by registration)
    tourists_by_month = db.session.query(
        func.strftime('%Y-%m', User.created_at).label('month'),
        func.count(User.id).label('count')
    ).filter_by(role='tourist').group_by('month').order_by('month').all()

    incidents_by_type = db.session.query(
        Incident.incident_type, func.count(Incident.id)
    ).group_by(Incident.incident_type).all()

    sos_by_month = db.session.query(
        func.strftime('%Y-%m', SOSAlert.created_at).label('month'),
        func.count(SOSAlert.id).label('count')
    ).group_by('month').order_by('month').all()

    popular_places = db.session.query(
        TouristPlace.name, func.count(TravelHistory.id).label('visits')
    ).join(TravelHistory, TravelHistory.place_id == TouristPlace.id
    ).group_by(TouristPlace.id).order_by(func.count(TravelHistory.id).desc()).limit(5).all()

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
    for i in Incident.query.order_by(Incident.created_at.desc()).all():
        data.append([str(i.id), i.user.name, i.incident_type or '', i.status,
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
        w.writerow([u.id, u.name, u.email, u.phone or '',
                    u.created_at.strftime('%Y-%m-%d'), u.last_seen.strftime('%Y-%m-%d') if u.last_seen else '',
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
    for s in SOSAlert.query.order_by(SOSAlert.created_at.desc()).all():
        w.writerow([s.id, s.user.name, s.latitude or '', s.longitude or '',
                    s.message, s.status,
                    s.created_at.strftime('%Y-%m-%d %H:%M'),
                    s.resolved_at.strftime('%Y-%m-%d %H:%M') if s.resolved_at else ''])
    buf.seek(0)
    return send_file(io.BytesIO(buf.getvalue().encode()), download_name='sos_report.csv', mimetype='text/csv')

# Serve uploaded files
from flask import send_from_directory
@main.route('/uploads/<filename>')
def uploaded_file(filename):
    return send_from_directory(current_app.config['UPLOAD_FOLDER'], filename)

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
