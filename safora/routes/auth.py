from flask import current_app, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user
from pymongo.errors import ConnectionFailure
from ..models import EmergencyContact, User, db

from .common import (
    _logout_and_clear_session,
    _validate_email,
    _validate_phone,
    main,
    utcnow
)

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
