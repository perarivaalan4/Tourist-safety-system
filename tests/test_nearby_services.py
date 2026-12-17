import io
import json
import os
import tempfile
import unittest
import urllib.error
from unittest.mock import patch

from flask import Flask

from services import overpass_service as service
import routes


class FakeResponse:
    status = 200

    def __init__(self, body, content_type="application/json"):
        self._body = body
        self.headers = {"Content-Type": content_type}

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class NearbyServicesTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.app = Flask(__name__)
        self.app.config["NEARBY_SERVICES_CACHE_PATH"] = os.path.join(
            self.temp_dir.name, "cache.sqlite3"
        )
        self.context = self.app.app_context()
        self.context.push()

    def tearDown(self):
        self.context.pop()
        self.temp_dir.cleanup()

    def test_query_includes_all_four_service_categories(self):
        query = service._build_query(12.9, 77.5, 3000)
        for amenity in ("hospital", "clinic", "doctors", "police", "atm", "fuel"):
            self.assertIn(amenity, query)
        self.assertIn("out center tags", query)

    def test_endpoint_parses_valid_json(self):
        payload = {"elements": [{"type": "node", "id": 1, "lat": 12.9, "lon": 77.5}]}
        with patch.object(service, "urlopen", return_value=FakeResponse(
            json.dumps(payload).encode()
        )):
            result = service._fetch_endpoint("https://example.test/interpreter", "[out:json];")
        self.assertEqual(result, payload["elements"])

    def test_endpoint_rejects_html_error_page(self):
        with patch.object(service, "urlopen", return_value=FakeResponse(
            b"<html>server busy</html>", "text/html"
        )):
            with self.assertRaises(service.OverpassError):
                service._fetch_endpoint("https://example.test/interpreter", "[out:json];")

    def test_results_are_reused_from_shared_cache(self):
        expected = [{"type": "node", "id": 7}]
        with patch.object(service, "_fetch_live", return_value=expected) as fetch:
            first, first_meta = service.get_nearby_services(12.9716, 77.5946, 3000)
            second, second_meta = service.get_nearby_services(12.9716, 77.5946, 3000)
        self.assertEqual(first, expected)
        self.assertEqual(second, expected)
        self.assertFalse(first_meta["cached"])
        self.assertTrue(second_meta["cached"])
        fetch.assert_called_once()


class GooglePlacesTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config["GOOGLE_PLACES_API_KEY"] = "test-key"
        self.context = self.app.app_context()
        self.context.push()

    def tearDown(self):
        self.context.pop()

    @patch.object(routes.urllib.request, "urlopen")
    def test_google_places_retries_with_fallback_key(self, urlopen):
        self.app.config["GOOGLE_PLACES_API_KEY"] = "primary-key"
        self.app.config["GOOGLE_PLACES_API_KEY_FALLBACK"] = "backup-key"
        urlopen.side_effect = [
            urllib.error.HTTPError(
                "https://places.googleapis.com/v1/places:searchNearby",
                403,
                "key rejected",
                {},
                io.BytesIO(b'{"error":{"message":"key rejected"}}'),
            ),
            *[FakeResponse(b'{"places":[]}') for _ in range(3)],
        ]

        data, error = routes._google_places(12.9716, 77.5946, 3000, "tourism")

        self.assertIsNone(error)
        self.assertEqual(data["provider"], "Google Places")
        self.assertEqual(
            [call.args[0].get_header("X-goog-api-key") for call in urlopen.call_args_list],
            ["primary-key", "backup-key", "primary-key", "primary-key"],
        )

    @patch.object(routes.urllib.request, "urlopen")
    def test_google_places_results_are_normalized(self, urlopen):
        def google_response(request, timeout):
            request_body = json.loads(request.data.decode("utf-8"))
            included_type = request_body["includedTypes"][0]
            if request.full_url == "https://places.googleapis.com/v1/places:searchNearby" \
                    and request.get_header("X-goog-api-key") == "test-key":
                names = {
                    "hospital": ("Central Hospital", "1 Main Road", ["hospital", "health"]),
                    "lodging": ("Central Hotel", "2 Main Road", ["lodging", "hotel"]),
                    "restaurant": ("Central Restaurant", "3 Main Road", ["restaurant", "food"]),
                }
                if included_type in names:
                    name, address, types = names[included_type]
                    payload = {
                        "places": [{
                            "id": f"place-{included_type}",
                            "displayName": {"text": name},
                            "formattedAddress": address,
                            "types": types,
                            "rating": 4.5,
                            "userRatingCount": 42,
                            "location": {"latitude": 12.9716, "longitude": 77.5946},
                        }],
                    }
                else:
                    payload = {"places": []}
            else:
                payload = {"places": []}
            return FakeResponse(json.dumps(payload).encode())

        urlopen.side_effect = google_response

        data, error = routes._google_places(12.9716, 77.5946, 3000, "services")

        self.assertIsNone(error)
        self.assertEqual(data["provider"], "Google Places")
        categories = {feature["properties"]["category"] for feature in data["features"]}
        self.assertIn("hotel", categories)
        self.assertIn("restaurant", categories)
        hospital = next(feature for feature in data["features"] if feature["properties"]["category"] == "hospital")
        self.assertEqual(hospital["properties"]["name"], "Central Hospital")
        self.assertEqual(hospital["geometry"]["coordinates"], [77.5946, 12.9716])
        self.assertEqual(hospital["properties"]["rating"], 4.5)
        self.assertEqual(hospital["properties"]["user_rating_count"], 42)
        self.assertEqual(hospital["properties"]["place_id"], "place-hospital")
        for call in urlopen.call_args_list:
            request = call.args[0]
            self.assertIn("places.userRatingCount", request.get_header("X-goog-fieldmask"))

    @patch.object(routes.urllib.request, "urlopen")
    def test_google_place_reviews_are_normalized(self, urlopen):
        response_data = {
            "rating": 4.7,
            "userRatingCount": 128,
            "reviews": [{
                "rating": 5,
                "text": {"text": "Wonderful place", "languageCode": "en"},
                "relativePublishTimeDescription": "a month ago",
                "authorAttribution": {
                    "displayName": "A Google user",
                    "uri": "https://www.google.com/maps/contrib/123",
                },
                "googleMapsUri": "https://maps.google.com/review/456",
            }],
        }
        urlopen.return_value = FakeResponse(json.dumps(response_data).encode())

        data, error = routes._google_place_reviews("place-123")

        self.assertIsNone(error)
        self.assertEqual(data["rating"], 4.7)
        self.assertEqual(data["user_rating_count"], 128)
        self.assertEqual(data["reviews"][0], {
            "rating": 5,
            "text": "Wonderful place",
            "relative_publish_time": "a month ago",
            "author_name": "A Google user",
            "author_uri": "https://www.google.com/maps/contrib/123",
            "google_maps_uri": "https://maps.google.com/review/456",
        })
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://places.googleapis.com/v1/places/place-123")
        self.assertEqual(request.get_header("X-goog-fieldmask"), "rating,userRatingCount,reviews")


if __name__ == "__main__":
    unittest.main()
