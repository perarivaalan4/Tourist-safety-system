from flask import abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from ..models import CurrentLocation, Incident, LiveLocation, db
from ..utils.uploads import delete_upload as _delete_upload, save_upload

from .common import (
    LEGAL_DOCUMENTS,
    _logout_and_clear_session,
    _password_strength_error,
    _submit_support_request,
    _update_personal_information,
    main
)

@main.route('/profile', methods=['GET','POST'])
@login_required
def profile():
    if request.method == 'POST':
        return _update_personal_information('main.profile')
    return render_template('tourist/profile.html')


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


@main.route('/profile/about')
@login_required
def profile_about():
    return render_template(
        'tourist/profile_about.html',
        app_version=current_app.config.get('APP_VERSION', 'Unreleased'),
        team_name=current_app.config.get('SAFORA_TEAM_NAME', ''),
        support_email=current_app.config.get('SAFORA_SUPPORT_EMAIL', ''),
    )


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
