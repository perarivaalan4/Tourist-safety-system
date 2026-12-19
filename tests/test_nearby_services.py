import io
import json
import unittest
import urllib.error
from unittest.mock import patch

from flask import Flask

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
    def test_google_places_ignores_results_with_unmatched_service_type(self, urlopen):
        def google_response(request, timeout):
            requested_type = json.loads(request.data.decode("utf-8"))["includedTypes"][0]
            places = [{
                "id": "hotel-only",
                "displayName": {"text": "Hotel Only"},
                "formattedAddress": "1 Main Road",
                "types": ["lodging", "hotel"],
                "location": {"latitude": 12.9716, "longitude": 77.5946},
            }] if requested_type == "restaurant" else []
            return FakeResponse(json.dumps({"places": places}).encode())

        urlopen.side_effect = google_response

        data, error = routes._google_places(12.9716, 77.5946, 3000, "services")

        self.assertIsNone(error)
        self.assertEqual(data["features"], [])

    @patch.object(routes.urllib.request, "urlopen")
    def test_hospitality_search_only_requests_hotels_and_restaurants(self, urlopen):
        urlopen.return_value = FakeResponse(b'{"places":[]}')

        data, error = routes._google_places(12.9716, 77.5946, 15000, "hospitality")

        self.assertIsNone(error)
        self.assertEqual(data["features"], [])
        requested_types = {
            json.loads(call.args[0].data.decode("utf-8"))["includedTypes"][0]
            for call in urlopen.call_args_list
        }
        self.assertEqual(requested_types, {"lodging", "restaurant"})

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
