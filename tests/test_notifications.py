import unittest
from unittest.mock import Mock, patch

from flask import Flask
from flask_login import LoginManager, login_user

import routes


class NotificationTests(unittest.TestCase):
    def test_viewing_notifications_persists_read_state(self):
        app = Flask(__name__)
        app.secret_key = "test-secret"
        LoginManager(app)
        user = Mock(id=42, is_active=True)
        user.get_id.return_value = "42"
        notification_model = Mock()
        notification_model.query.filter_by.return_value.order_by.return_value.all.return_value = []

        with app.test_request_context("/notifications"):
            login_user(user)
            with patch.object(routes, "Notification", notification_model), patch.object(
                routes, "render_template", return_value="rendered"
            ):
                response = routes.notifications()

        self.assertEqual(response, "rendered")
        notification_model.objects.assert_called_once_with(user_id=42, is_read=False)
        notification_model.objects.return_value.update.assert_called_once_with(
            set__is_read=True
        )


if __name__ == "__main__":
    unittest.main()
