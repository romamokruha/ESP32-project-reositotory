from django.test import TestCase
from django.utils import timezone

from datetime import timedelta

from .models import SensorData


class DashboardFreshnessTests(TestCase):
    def test_dashboard_reports_error_when_no_data_has_arrived(self):
        response = self.client.get("/dashboard/")

        self.assertContains(response, "ESP32 ще не надіслав жодних даних.")
        self.assertIsNone(response.context["latest_data"])

    def test_dashboard_reports_recent_data_as_current(self):
        reading = SensorData.objects.create(temperature=22.5, humidity=50.0)
        SensorData.objects.filter(pk=reading.pk).update(
            created_at=timezone.now() - timedelta(seconds=5)
        )

        response = self.client.get("/dashboard/")

        self.assertContains(response, "Дані надходять.")
        self.assertFalse(response.context["is_data_stale"])
        self.assertEqual(response.context["latest_data"].pk, reading.pk)

    def test_dashboard_reports_error_when_data_is_stale(self):
        reading = SensorData.objects.create(temperature=22.5, humidity=50.0)
        SensorData.objects.filter(pk=reading.pk).update(
            created_at=timezone.now() - timedelta(seconds=20)
        )

        response = self.client.get("/dashboard/")

        self.assertContains(response, "Помилка: нові дані не надходили")
        self.assertTrue(response.context["is_data_stale"])
