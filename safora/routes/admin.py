from collections import Counter
import csv
import io
from flask import current_app, flash, jsonify, redirect, render_template, request, send_file, url_for
from flask_login import current_user, login_required
from ..models import CurrentLocation, DangerZone, Incident, SOSAlert, TouristPlace, TravelHistory, User, db
from ..utils.uploads import save_upload

from .common import (
    _csv_safe,
    _parse_float,
    add_notification,
    admin_required,
    main,
    utcnow
)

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
    u.save()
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
        p.save()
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
    inc.save()
    db.session.commit()
    add_notification(inc.user_id, f'Incident #{inc.id} Updated',
                     f'Status changed to {inc.status}. {inc.admin_note}', 'info')
    flash('Incident updated!', 'success')
    return redirect(url_for('main.admin_incidents'))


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
    s.save()
    db.session.commit()
    add_notification(
        s.user_id, 'SOS Resolved',
        'Your SOS alert has been resolved by admin.', 'success',
        category='sos', related_user_id=s.user_id,
    )
    return jsonify({'status': 'ok'})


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
        z.save()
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
