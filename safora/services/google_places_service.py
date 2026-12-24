"""Google Places API (New) integration."""

import json
import urllib.error
import urllib.parse
import urllib.request

from flask import current_app, jsonify


def api_keys():
    keys = []
    for value in (
        current_app.config.get("GOOGLE_PLACES_API_KEY"),
        current_app.config.get("GOOGLE_PLACES_API_KEY_FALLBACK"),
        current_app.config.get("GOOGLE_MAPS_API_KEY"),
    ):
        key = value.strip() if isinstance(value, str) else ""
        if key and key not in keys:
            keys.append(key)
    return keys


def get_nearby(lat, lon, radius, dataset, opener=urllib.request.urlopen):
    keys = api_keys()
    if not keys:
        return None, (jsonify({"error": "Google Places API key is not configured. Add GOOGLE_PLACES_API_KEY to your .env file."}), 503)

    categories = {
        "tourism": (("tourist_attraction", "attraction"), ("museum", "museum"), ("park", "nature")),
        "hospitality": (("lodging", "hotel"), ("restaurant", "restaurant")),
    }.get(dataset, (
        ("hospital", "hospital"), ("pharmacy", "pharmacy"), ("police", "police"),
        ("atm", "atm"), ("gas_station", "gas_station"), ("lodging", "hotel"),
        ("restaurant", "restaurant"),
    ))

    output = []
    seen = set()
    field_mask = "places.id,places.displayName,places.formattedAddress,places.location,places.types,places.rating,places.userRatingCount,places.photos"
    for google_type, category in categories:
        body = json.dumps({
            "includedTypes": [google_type],
            "locationRestriction": {"circle": {"center": {"latitude": lat, "longitude": lon}, "radius": float(radius)}},
            "maxResultCount": 20,
        }).encode("utf-8")
        data = None
        last_http_error = None
        last_request_error = None
        succeeded = False
        for api_key in keys:
            req = urllib.request.Request(
                "https://places.googleapis.com/v1/places:searchNearby",
                data=body,
                headers={
                    "Content-Type": "application/json",
                    "X-Goog-Api-Key": api_key,
                    "X-Goog-FieldMask": field_mask,
                    "User-Agent": "SAFORA-Tourist-Safety/1.0",
                },
                method="POST",
            )
            try:
                with opener(req, timeout=20) as response:
                    data = json.loads(response.read().decode("utf-8"))
                succeeded = True
                break
            except urllib.error.HTTPError as exc:
                last_http_error = exc
                current_app.logger.warning("Google Places (New) HTTP %s (%s); trying another configured key.", exc.code, google_type)
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
                last_request_error = exc
                current_app.logger.warning("Google Places %s request failed; trying another configured key: %s", google_type, exc)
        if not succeeded:
            if last_http_error is not None:
                status = 503 if last_http_error.code in (429, 502, 503, 504) else 502
                return None, (jsonify({"error": f"Google Places rejected the {dataset} search (HTTP {last_http_error.code}).", "provider_status": last_http_error.code}), status)
            current_app.logger.warning("Google Places %s request failed after trying configured keys: %s", google_type, last_request_error)
            return None, (jsonify({"error": "Google Places is temporarily unavailable. Please retry shortly."}), 503)
        if not isinstance(data, dict):
            return None, (jsonify({"error": "Google Places returned an invalid response."}), 502)

        for place in data.get("places", []):
            place_id = place.get("id")
            location = place.get("location") or {}
            lat_value = location.get("latitude")
            lng_value = location.get("longitude")
            if lat_value is None or lng_value is None:
                continue
            google_types = place.get("types") or []
            if dataset != "tourism" and google_type not in google_types:
                continue
            unique_id = place_id or f"{lng_value}:{lat_value}:{category}"
            if unique_id in seen:
                continue
            seen.add(unique_id)
            if dataset == "tourism":
                result_category = "museum" if "museum" in google_types else "nature" if "park" in google_types else category
            else:
                result_category = category
            defaults = {"hospital": "Hospital / Clinic", "pharmacy": "Pharmacy", "police": "Police Station", "atm": "ATM", "gas_station": "Petrol Pump", "hotel": "Hotel", "restaurant": "Restaurant"}
            labels = {"attraction": "Tourist Attraction", "nature": "Park / Garden", "museum": "Museum"}
            photos = place.get("photos") or []
            first_photo = next((photo for photo in photos if isinstance(photo, dict) and photo.get("name")), {})
            photo_attributions = [
                {"display_name": item.get("displayName"), "uri": item.get("uri")}
                for item in (first_photo.get("authorAttributions") or [])
                if isinstance(item, dict) and item.get("displayName")
            ]
            output.append({
                "properties": {
                    "id": unique_id,
                    "name": (place.get("displayName") or {}).get("text") or labels.get(result_category) or defaults.get(result_category) or "Place",
                    "address": place.get("formattedAddress") or "Address not available",
                    "category": result_category,
                    "categories": google_types,
                    "rating": place.get("rating"),
                    "user_rating_count": place.get("userRatingCount"),
                    "place_id": place_id,
                    "photo_name": first_photo.get("name"),
                    "photo_attributions": photo_attributions,
                    "google_maps_url": f"https://www.google.com/maps/place/?q=place_id:{place_id}" if place_id else None,
                },
                "geometry": {"coordinates": [float(lng_value), float(lat_value)]},
            })
    return {"features": output, "count": len(output), "provider": "Google Places"}, None


def get_reviews(place_id, opener=urllib.request.urlopen):
    keys = api_keys()
    if not keys:
        return None, (jsonify({"error": "Google Places API key is not configured."}), 503)
    data = None
    last_http_error = None
    last_request_error = None
    succeeded = False
    url = "https://places.googleapis.com/v1/places/" + urllib.parse.quote(place_id, safe="")
    for api_key in keys:
        req = urllib.request.Request(url, headers={"X-Goog-Api-Key": api_key, "X-Goog-FieldMask": "rating,userRatingCount,reviews", "User-Agent": "SAFORA-Tourist-Safety/1.0"})
        try:
            with opener(req, timeout=20) as response:
                data = json.loads(response.read().decode("utf-8"))
            succeeded = True
            break
        except urllib.error.HTTPError as exc:
            last_http_error = exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_request_error = exc
    if not succeeded:
        if last_http_error is not None:
            status = 503 if last_http_error.code in (429, 502, 503, 504) else 502
            return None, (jsonify({"error": f"Google Places rejected the reviews request (HTTP {last_http_error.code})."}), status)
        current_app.logger.warning("Google Places review request failed after trying configured keys: %s", last_request_error)
        return None, (jsonify({"error": "Google Places reviews are temporarily unavailable. Please retry shortly."}), 503)
    if not isinstance(data, dict):
        return None, (jsonify({"error": "Google Places returned an invalid reviews response."}), 502)
    reviews = []
    for review in data.get("reviews") or []:
        if not isinstance(review, dict):
            continue
        author = review.get("authorAttribution") or {}
        review_text = review.get("text") or {}
        reviews.append({
            "rating": review.get("rating"),
            "text": review_text.get("text") if isinstance(review_text, dict) else "",
            "relative_publish_time": review.get("relativePublishTimeDescription"),
            "author_name": author.get("displayName") if isinstance(author, dict) else None,
            "author_uri": author.get("uri") if isinstance(author, dict) else None,
            "google_maps_uri": review.get("googleMapsUri"),
        })
    return {"rating": data.get("rating"), "user_rating_count": data.get("userRatingCount"), "reviews": reviews}, None
