from datetime import timedelta
from flask import abort, current_app, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from ..models import CurrentLocation, DangerZone, EmergencyContact, Favourite, Incident, Notification, Review, SOSAlert, TouristPlace, TravelHistory, User, db
from ..utils.validators import haversine
from ..utils.uploads import save_upload

from .common import (
    _emergency_contact_values,
    _notification_enabled,
    _parse_float,
    _save_primary_contact,
    add_notification,
    main,
    utcnow
)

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


@main.route('/travel-history')
@login_required
def travel_history():
    history = TravelHistory.query.filter_by(user_id=current_user.id).order_by('-visited_at').all()
    return render_template('tourist/travel_history.html', history=history)


@main.route('/map')
@login_required
def map_view():
    places = TouristPlace.query.all()
    danger_zones = DangerZone.query.filter_by(is_active=True).all()
    return render_template('tourist/map.html', places=places, danger_zones=danger_zones,
                           api_key=current_app.config['GOOGLE_MAPS_API_KEY'])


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


@main.route('/emergency-contacts')
@login_required
def emergency_contacts():
    contacts = EmergencyContact.query.filter_by(user_id=current_user.id).all()
    return render_template('tourist/emergency_contacts.html', contacts=contacts)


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


@main.route('/nearby-services')
@login_required
def nearby_services():
    # Google Maps renders the map; Google Places supplies POI data.
    return render_template(
        'tourist/nearby_services.html',
        api_key=current_app.config.get('GOOGLE_MAPS_API_KEY', '')
    )


@main.route('/nearby-places')
@login_required
def nearby_places():
    # Tourist attractions are discovered live from Google Places using visitor GPS.
    return render_template(
        'tourist/nearby_places.html',
        api_key=current_app.config.get('GOOGLE_MAPS_API_KEY', '')
    )
