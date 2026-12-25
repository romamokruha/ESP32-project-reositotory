from django.core.management.base import BaseCommand

from sensors.maintenance import cleanup_sensor_data


class Command(BaseCommand):
    help = "Compact sensor readings older than 24 hours and remove readings older than 30 days."

    def handle(self, *args, **options):
        result = cleanup_sensor_data()
        self.stdout.write(
            self.style.SUCCESS(
                "Cleanup complete: "
                f"{result['compacted']} redundant readings compacted into "
                f"{result['buckets']} 12-hour averages; "
                f"{result['expired']} readings older than 30 days deleted."
            )
        )
