import io
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from flask import Flask

from services import overpass_service as service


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


if __name__ == "__main__":
    unittest.main()
