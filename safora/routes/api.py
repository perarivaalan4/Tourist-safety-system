import io
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from flask import abort, current_app, jsonify, request, send_file, send_from_directory
from flask_login import current_user, login_required
from ..models import DangerZone, Incident, TouristPlace, User
from ..services.google_places_service import api_keys as api_keys_from_service
from ..services.google_places_service import get_nearby, get_reviews

from .common import (
    main
)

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


@main.route('/api/danger-zones')
@login_required
def api_danger_zones():
    zones = DangerZone.query.filter_by(is_active=True).all()
    return jsonify([{
        'id': z.id, 'name': z.name, 'lat': z.latitude, 'lng': z.longitude,
        'radius': z.radius, 'risk': z.risk_level, 'description': z.description
    } for z in zones])


@main.route('/api/places')
@login_required
def api_places():
    places = TouristPlace.query.all()
    return jsonify([{
        'id': p.id, 'name': p.name, 'lat': p.latitude, 'lng': p.longitude,
        'category': p.category, 'safety_score': p.safety_score, 'image': p.image
    } for p in places])
