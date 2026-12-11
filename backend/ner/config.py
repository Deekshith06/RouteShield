import os
from pathlib import Path
from urllib.parse import quote

# Coordinates are longitude, latitude. City centres are snapped to the imported graph.
HUBS: dict[str, tuple[float, float]] = {
    "Guwahati": (91.7458, 26.1445),
    "Shillong": (91.8933, 25.5788),
    "Silchar": (92.7789, 24.8333),
    "Dimapur": (93.7266, 25.9091),
    "Kohima": (94.1086, 25.6751),
    "Imphal": (93.9368, 24.8170),
    "Aizawl": (92.7176, 23.7271),
}
BOUNDS = (90.9, 23.2, 94.65, 26.65)
RISK_ALERT = 0.70
GEOGRAPHY_LOCK = 746631
MIN_TERRAIN_COVERAGE = 0.80
DATA = Path(os.getenv("NER_DATA_DIR", "data"))
MODEL_PATH = DATA / "landslide-observed-v1.json"


def database_url() -> str:
    configured = os.getenv("DATABASE_URL")
    if configured:
        return configured
    host = os.getenv("NER_DB_HOST")
    user = os.getenv("NER_DB_USER")
    password = os.getenv("NER_DB_PASSWORD")
    if not host or not user or not password:
        raise RuntimeError("Set DATABASE_URL or NER_DB_HOST, NER_DB_USER and NER_DB_PASSWORD")
    return f"postgresql://{quote(user, safe='')}:{quote(password, safe='')}@{host}/ner"
