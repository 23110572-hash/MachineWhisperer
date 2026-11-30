"""The detection and RUL instances used by the cloud backend when it runs the edge logic itself
(SENSOR_SOURCE=simulator). With a Raspberry Pi, the same classes run on the Pi instead."""
from .config import settings
from .edge.detection import Detector
from .edge.lstm_rul import LstmRul

detector = Detector()
lstm_rul = LstmRul(work_hours=settings.work_hours,
                   bearing_hours_since_replacement=settings.bearing_hours_since_replacement, tz=settings.tz)
