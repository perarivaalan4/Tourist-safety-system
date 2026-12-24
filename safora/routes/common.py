from datetime import datetime, timezone
from functools import wraps
import math
from flask import Blueprint, flash, redirect, request, session, url_for
from flask_login import current_user, logout_user
from mongoengine.errors import NotUniqueError
from ..models import EmergencyContact, Notification, SupportRequest, User
from ..utils.validators import password_strength_error, validate_email, validate_phone


main = Blueprint('main', __name__)


_validate_email = validate_email

_validate_phone = validate_phone

_password_strength_error = password_strength_error

LEGAL_DOCUMENTS = {
    'privacy': 'Privacy Policy',
    'terms': 'Terms & Conditions',
    'safety': 'Safety Disclaimer',
    'licenses': 'Open-source Licenses',
}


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
