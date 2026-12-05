import io
import json
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from app import app
from database.db import create_user, init_db, save_subscription
from modules.hospital_finder import find_hospitals


class PortalFeatureTests(unittest.TestCase):
    def setUp(self):
        self.original_config = app.config.copy()
        self.temp_directory = tempfile.TemporaryDirectory()
        app.config.update(
            TESTING=True,
            SECRET_KEY="test-session-secret",
            DATABASE_PATH=f"{self.temp_directory.name}\\test.sqlite3",
            ADMIN_EMAILS=("admin@example.test",),
        )
        with app.app_context():
            init_db()
        self.client = app.test_client()

    def tearDown(self):
        app.config.clear()
        app.config.update(self.original_config)
        self.temp_directory.cleanup()

    def _create_user(self, email):
        with app.app_context():
            self.assertTrue(create_user("Test User", email, "hashed-password"))

    def _sign_in_as(self, email):
        with self.client.session_transaction() as session:
            session["user"] = {"name": "Test User", "email": email}
            session["csrf_token"] = "test-csrf-token"

    def test_admin_summary_is_allowlisted_and_aggregate_only(self):
        self._create_user("admin@example.test")
        self._create_user("member@example.test")

        self.assertEqual(self.client.get("/api/admin/summary").status_code, 401)
        self._sign_in_as("member@example.test")
        self.assertEqual(self.client.get("/api/admin/summary").status_code, 403)

        self._sign_in_as("admin@example.test")
        response = self.client.get("/api/admin/summary")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"registered_users": 2})

    def test_admin_navigation_is_not_rendered_for_regular_accounts(self):
        self._create_user("member@example.test")
        self._sign_in_as("member@example.test")
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(b"Admin overview", response.data)
        self.assertNotIn(b"Reported disease cases", response.data)
        self.assertIn(b"My account data", response.data)
        self.assertIn(b"saveSymptomCheck", response.data)

        self._sign_in_as("admin@example.test")
        response = self.client.get("/")
        self.assertIn(b"Admin overview", response.data)

    def test_smartwatch_check_in_is_rendered_for_users(self):
        self._sign_in_as("member@example.test")
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Smartwatch check-in", response.data)
        self.assertIn(b"connectWatchButton", response.data)

    def test_alert_preferences_remain_scoped_to_each_account(self):
        self._create_user("alice@example.test")
        self._create_user("bob@example.test")
        with app.app_context():
            save_subscription("alice@example.test", "North", ["air"])
            save_subscription("bob@example.test", "North", ["weather"])

        connection = sqlite3.connect(app.config["DATABASE_PATH"])
        try:
            rows = connection.execute(
                "SELECT email, topics FROM alert_subscriptions ORDER BY email"
            ).fetchall()
        finally:
            connection.close()
        self.assertEqual(
            rows,
            [
                ("alice@example.test", '["air"]'),
                ("bob@example.test", '["weather"]'),
            ],
        )

    @patch("app.assess_symptoms", return_value={"guidance": "General guidance."})
    def test_account_data_is_private_and_can_be_cleared(self, assess_mock):
        self._create_user("alice@example.test")
        self._create_user("bob@example.test")
        self._create_user("admin@example.test")
        with app.app_context():
            save_subscription("alice@example.test", "North", ["air"])
            save_subscription("bob@example.test", "South", ["weather"])

        headers = {"X-CSRF-Token": "test-csrf-token"}
        self.assertEqual(self.client.get("/api/account/data").status_code, 401)
        self._sign_in_as("alice@example.test")
        self.assertEqual(self.client.delete("/api/account/data", json={}).status_code, 403)
        symptom_response = self.client.post(
            "/api/symptom-check",
            headers=headers,
            json={
                "symptoms": "Fever since yesterday",
                "duration": "1-3-days",
                "severity": "mild",
                "age_group": "adult",
                "language": "en",
                "save_to_account": True,
            },
        )
        self.assertEqual(symptom_response.status_code, 200)
        self.assertTrue(symptom_response.get_json()["history_saved"])
        wearable_response = self.client.post(
            "/api/account/wearable",
            headers=headers,
            json={"heart_rate": 72},
        )
        self.assertEqual(wearable_response.status_code, 200)
        reading_id = wearable_response.get_json()["id"]
        invalid_reading = self.client.post(
            "/api/account/wearable",
            headers=headers,
            json={"heart_rate": 999},
        )
        self.assertEqual(invalid_reading.status_code, 400)
        updated_response = self.client.post(
            "/api/account/wearable",
            headers=headers,
            json={"heart_rate": 75, "record_id": reading_id},
        )
        self.assertEqual(updated_response.get_json()["id"], reading_id)
        self.assertEqual(
            self.client.post(
                "/api/account/profile",
                headers=headers,
                json={"language": "hi"},
            ).status_code,
            200,
        )

        alice_data = self.client.get("/api/account/data").get_json()
        self.assertEqual(alice_data["profile"]["language"], "hi")
        self.assertEqual(alice_data["alert_preferences"][0]["location"], "North")
        self.assertEqual(alice_data["symptom_check_count"], 1)
        self.assertEqual(alice_data["symptom_checks"][0]["symptoms"], "Fever since yesterday")
        self.assertEqual(alice_data["wearable_readings"][0]["heart_rate"], 75)

        self._sign_in_as("admin@example.test")
        admin_data = self.client.get("/api/account/data?email=alice@example.test").get_json()
        self.assertEqual(admin_data["symptom_check_count"], 0)
        self.assertEqual(admin_data["wearable_reading_count"], 0)

        self._sign_in_as("bob@example.test")
        bob_data = self.client.get("/api/account/data?email=alice@example.test").get_json()
        self.assertEqual(bob_data["symptom_check_count"], 0)
        self.assertEqual(bob_data["wearable_reading_count"], 0)
        self.assertEqual([item["location"] for item in bob_data["alert_preferences"]], ["South"])
        no_save_response = self.client.post(
            "/api/symptom-check",
            headers=headers,
            json={
                "symptoms": "Temporary non-persistent symptom",
                "duration": "not-sure",
                "severity": "mild",
                "age_group": "adult",
                "language": "en",
                "save_to_account": False,
            },
        )
        self.assertFalse(no_save_response.get_json()["history_saved"])
        self.assertEqual(self.client.get("/api/account/data").get_json()["symptom_check_count"], 0)
        self.assertEqual(assess_mock.call_count, 2)
        cross_account_update = self.client.post(
            "/api/account/wearable",
            headers=headers,
            json={"heart_rate": 80, "record_id": reading_id},
        )
        self.assertEqual(cross_account_update.status_code, 404)

        self._sign_in_as("alice@example.test")
        clear_response = self.client.delete("/api/account/data", headers=headers, json={})
        self.assertEqual(clear_response.status_code, 200)
        cleared_data = self.client.get("/api/account/data").get_json()
        self.assertEqual(cleared_data["symptom_check_count"], 0)
        self.assertEqual(cleared_data["wearable_reading_count"], 0)
        self.assertEqual(cleared_data["alert_preferences"], [])
        self.assertEqual(cleared_data["profile"]["language"], "en")

        self._sign_in_as("bob@example.test")
        bob_data_after_clear = self.client.get("/api/account/data").get_json()
        self.assertEqual([item["location"] for item in bob_data_after_clear["alert_preferences"]], ["South"])

    @patch("modules.hospital_finder.urlopen")
    def test_nominatim_fallback_keeps_hospitals_without_contact_details_within_5km(self, urlopen_mock):
        urlopen_mock.side_effect = [
            OSError("Overpass timeout"),
            io.BytesIO(json.dumps([
                {
                    "type": "hospital",
                    "name": "Community Hospital",
                    "display_name": "Community Hospital, Central",
                    "lat": "12.97",
                    "lon": "77.59",
                    "extratags": {
                        "phone": "+91 800 555 0100",
                        "opening_hours": "Mo-Su 00:00-24:00",
                        "amenity": "hospital",
                    },
                },
                {
                    "type": "hospital",
                    "name": "Hospital Without Contact Details",
                    "lat": "12.98",
                    "lon": "77.60",
                    "extratags": {"amenity": "hospital"},
                },
                {
                    "type": "hospital",
                    "name": "Hospital Near Five Kilometres",
                    "lat": "13.0139",
                    "lon": "77.59",
                    "extratags": {"healthcare": "hospital"},
                },
                {
                    "type": "hospital",
                    "name": "Distant Hospital",
                    "lat": "13.02",
                    "lon": "77.59",
                    "extratags": {
                        "phone": "+91 800 555 0199",
                        "opening_hours": "Mo-Su 00:00-24:00",
                        "amenity": "hospital",
                    },
                },
            ]).encode("utf-8")),
        ]

        facilities = find_hospitals(12.97, 77.59)
        self.assertEqual(len(facilities), 3)
        self.assertEqual(facilities[0]["name"], "Community Hospital")
        self.assertEqual(facilities[0]["phone"], "+91 800 555 0100")
        self.assertEqual(facilities[0]["opening_hours"], "Mo-Su 00:00-24:00")
        self.assertIn("Hospital Without Contact Details", [item["name"] for item in facilities])
        self.assertIn("Hospital Near Five Kilometres", [item["name"] for item in facilities])
        self.assertNotIn("Distant Hospital", [item["name"] for item in facilities])
        missing_details = next(
            item for item in facilities if item["name"] == "Hospital Without Contact Details"
        )
        self.assertIsNone(missing_details["phone"])
        self.assertIsNone(missing_details["opening_hours"])
        self.assertIn("nominatim.openstreetmap.org", urlopen_mock.call_args_list[1].args[0].full_url)

    @patch("modules.hospital_finder.urlopen")
    def test_overpass_search_uses_5km_and_keeps_missing_contact_details(self, urlopen_mock):
        urlopen_mock.return_value = io.BytesIO(json.dumps({
            "elements": [
                {
                    "type": "node",
                    "lat": 13.00,
                    "lon": 77.59,
                    "tags": {"amenity": "hospital", "name": "Nearby Hospital"},
                },
                {
                    "type": "node",
                    "lat": 13.02,
                    "lon": 77.59,
                    "tags": {"amenity": "hospital", "name": "Outside Radius"},
                },
            ],
        }).encode("utf-8"))

        facilities = find_hospitals(12.97, 77.59)

        self.assertEqual([item["name"] for item in facilities], ["Nearby Hospital"])
        self.assertIsNone(facilities[0]["phone"])
        self.assertIsNone(facilities[0]["opening_hours"])
        request = urlopen_mock.call_args.args[0]
        self.assertIn("around%3A5000", request.data.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
