import io
import os
import tempfile
import unittest
from unittest.mock import Mock, patch
from datetime import datetime, timezone

from flask import Flask
from flask_login import LoginManager, login_user
from werkzeug.datastructures import FileStorage
from werkzeug.exceptions import NotFound

import routes


class AccountSettingsTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(
            __name__,
            template_folder=os.path.join(os.path.dirname(__file__), "..", "templates"),
        )
        self.app.secret_key = "test-secret"
        self.app.register_blueprint(routes.main)
        self.login_manager = LoginManager(self.app)
        self.user = None

        @self.login_manager.user_loader
        def load_user(user_id):
            return self.user if user_id == "42" else None

        @self.app.context_processor
        def template_globals():
            return {
                "csrf_token": lambda: "test-csrf-token",
                "now": datetime.now(timezone.utc),
                "unread_count": 0,
            }

    def signed_in_user(self, **attributes):
        user = Mock(id=42, is_active=True, role="tourist")
        for key, value in attributes.items():
            setattr(user, key, value)
        user.get_id.return_value = "42"
        return user

    def test_profile_upload_requires_matching_raster_signature_and_extension(self):
        with tempfile.TemporaryDirectory() as upload_folder:
            self.app.config.update(
                UPLOAD_FOLDER=upload_folder,
                ALLOWED_EXTENSIONS={"png", "jpg", "jpeg", "webp"},
            )
            png = FileStorage(
                stream=io.BytesIO(b"\x89PNG\r\n\x1a\nvalid-image-data"),
                filename="avatar.png",
            )
            with self.app.app_context():
                saved_name = routes.save_upload(png, "profile", max_bytes=1024)
                self.assertTrue(saved_name.startswith("profile_"))
                self.assertTrue(os.path.isfile(os.path.join(upload_folder, saved_name)))

                mislabeled = FileStorage(
                    stream=io.BytesIO(b"\x89PNG\r\n\x1a\nvalid-image-data"),
                    filename="avatar.jpg",
                )
                self.assertIsNone(routes.save_upload(mislabeled, "profile"))

    def test_user_can_fetch_only_their_own_profile_picture(self):
        self.app.config["UPLOAD_FOLDER"] = "unused-uploads"
        user = self.signed_in_user(profile_pic="profile_own.png")
        incident_model = Mock()
        incident_model.objects.return_value.first.return_value = None
        place_model = Mock()
        place_model.objects.return_value.first.return_value = None
        user_model = Mock()
        user_model.objects.return_value.first.return_value = object()

        with self.app.test_request_context("/uploads/profile_own.png"):
            login_user(user)
            with patch.object(routes, "Incident", incident_model), patch.object(
                routes, "TouristPlace", place_model
            ), patch.object(routes, "User", user_model), patch.object(
                routes, "send_from_directory", return_value="image"
            ) as send_file:
                self.assertEqual(routes.uploaded_file("profile_own.png"), "image")
                send_file.assert_called_once()

        user_model.objects.return_value.first.return_value = None
        with self.app.test_request_context("/uploads/profile_other.png"):
            login_user(user)
            with patch.object(routes, "Incident", incident_model), patch.object(
                routes, "TouristPlace", place_model
            ), patch.object(routes, "User", user_model):
                with self.assertRaises(NotFound):
                    routes.uploaded_file("profile_other.png")

    def test_user_cannot_edit_another_accounts_emergency_contact(self):
        user = self.signed_in_user()
        foreign_contact = Mock(user_id=99)
        contact_model = Mock()
        contact_model.query.get_or_404.return_value = foreign_contact
        with self.app.test_request_context("/emergency-contacts/7/edit"):
            login_user(user)
            with patch.object(routes, "EmergencyContact", contact_model):
                with self.assertRaises(NotFound):
                    routes.edit_emergency_contact(7)
        foreign_contact.save.assert_not_called()

    def test_profile_requires_authentication(self):
        response = self.app.test_client().get("/profile")
        self.assertEqual(response.status_code, 401)

    def test_personal_information_is_saved_to_the_authenticated_user(self):
        user = self.signed_in_user(
            name="Old Name", email="person@example.com", phone="", save=Mock()
        )
        with self.app.test_request_context(
            "/profile/personal",
            method="POST",
            data={
                "name": "New Name",
                "email": "person@example.com",
                "phone": "+1 555 123 4567",
            },
        ):
            login_user(user)
            response = routes.profile_personal()

        self.assertEqual(response.status_code, 302)
        self.assertEqual(user.name, "New Name")
        self.assertEqual(user.phone, "+1 555 123 4567")
        user.save.assert_called_once()

    def test_notification_preferences_persist_by_category(self):
        user = self.signed_in_user(notification_preferences={}, save=Mock())
        with self.app.test_request_context(
            "/profile/notifications",
            method="POST",
            data={"safety": "on", "sos": "on"},
        ):
            login_user(user)
            response = routes.profile_notifications()

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            user.notification_preferences,
            {"safety": True, "sos": True, "general": False},
        )
        user.save.assert_called_once()

    def test_password_change_checks_current_password_and_strength(self):
        user = self.signed_in_user(
            check_password=Mock(return_value=True),
            set_password=Mock(),
            save=Mock(),
        )
        with self.app.test_request_context(
            "/profile/password",
            method="POST",
            data={
                "current_password": "current",
                "new_password": "a-strong-password-123",
                "confirm_password": "a-strong-password-123",
            },
        ):
            login_user(user)
            response = routes.change_password()

        self.assertEqual(response.status_code, 302)
        user.set_password.assert_called_once_with("a-strong-password-123")
        user.save.assert_called_once()

    def test_location_opt_out_clears_live_records_and_ignores_sos_coordinates(self):
        user = self.signed_in_user(location_sharing_enabled=True)
        locations = Mock()
        sos_model = Mock()
        sos_model.query.filter_by.return_value.order_by.return_value.all.return_value = []
        admin_query = Mock()
        admin_query.filter_by.return_value.all.return_value = []

        with self.app.test_request_context(
            "/profile/location",
            method="POST",
            data={},
        ):
            login_user(user)
            with patch.object(routes, "CurrentLocation", locations), patch.object(
                routes, "LiveLocation", locations
            ):
                routes.profile_location()

        self.assertFalse(user.location_sharing_enabled)
        locations.objects.assert_called_with(user_id=user.id)
        self.assertEqual(locations.objects.return_value.delete.call_count, 2)

        with self.app.test_request_context(
            "/sos",
            method="POST",
            data={"latitude": "37.5", "longitude": "-122.2", "message": "Help"},
        ):
            login_user(user)
            with patch.object(routes, "SOSAlert", sos_model), patch.object(
                routes, "User"
            ) as user_model, patch.object(routes.db.session, "add"), patch.object(
                routes.db.session, "commit"
            ):
                user_model.query = admin_query
                routes.sos()

        self.assertIsNone(sos_model.call_args.kwargs["latitude"])
        self.assertIsNone(sos_model.call_args.kwargs["longitude"])

    def test_all_legal_pages_render_for_an_authenticated_user(self):
        self.user = self.signed_in_user(
            name="Test User",
            email="test@example.com",
            profile_pic="default.png",
            accessibility_preferences={},
            location_sharing_enabled=True,
        )
        client = self.app.test_client()
        with client.session_transaction() as session:
            session["_user_id"] = "42"
            session["_fresh"] = True

        for slug in routes.LEGAL_DOCUMENTS:
            with self.subTest(slug=slug):
                response = client.get(f"/legal/{slug}")
                self.assertEqual(response.status_code, 200)
                self.assertIn(b"SAFORA", response.data)


if __name__ == "__main__":
    unittest.main()
