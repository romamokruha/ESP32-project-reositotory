from django.db import models

class SensorData(models.Model):
    temperature = models.FloatField()
    humidity = models.FloatField()
    created_at = models.DateTimeField(auto_now_add=True)
    sample_count = models.PositiveIntegerField(default=1)

    def __str__(self):
        return str(self.temperature)