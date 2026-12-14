from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
MODELS_DIR = PROJECT_ROOT / "models"

WEATHER_CSV_PATH = DATA_DIR / "weather.csv"
WEATHER_DB_PATH = WEATHER_CSV_PATH  # Alias rétrocompatible

BRAIN_ORDERS_CSV_PATH = DATA_DIR / "orders.csv"
BRAIN_COMPONENTS_CSV_PATH = DATA_DIR / "components.csv"
BRAIN_TELEMETRY_CSV_PATH = DATA_DIR / "telemetry.csv"
BRAIN_EVENTS_CSV_PATH = DATA_DIR / "events.csv"
BRAIN_DB_PATH = DATA_DIR / "brain.csv"  # Alias rétrocompatible

CAMERA_DIR = DATA_DIR / "camera"
ALERT_COMPONENT = "alarme"

DEFAULT_LAT = 50.6292
DEFAULT_LON = 3.0573
TIMEZONE = "Europe/Paris"

VISION_WEIGHTS_PATH = MODELS_DIR / "vision.pt"
VISION_LABELS_PATH = MODELS_DIR / "vision_labels.json"
WEATHER_TEMP_MODEL_PATH = MODELS_DIR / "weather_temp.joblib"
WEATHER_HUMIDITY_MODEL_PATH = MODELS_DIR / "weather_humidity.joblib"

VISION_ACTIONS: dict[str, str] = {
    "chat": "ok",
    "renard": "danger",
    "autres": "ok",
}

OPENMETEO_ARCHIVE_MONTHS = 4
OPENMETEO_PAST_DAYS = 7
