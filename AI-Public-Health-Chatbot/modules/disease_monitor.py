import json
from datetime import datetime, timezone
from pathlib import Path

from flask import current_app


def dashboard_data():
    data_path = Path(current_app.root_path) / "disease_data.json"
    with data_path.open(encoding="utf-8") as data_file:
        diseases = json.load(data_file)
    return {
        "diseases": [
            {"name": item["name"], "description": item["description"], "source": item["source"]}
            for item in diseases
        ],
        "case_counts": None,
        "cases_notice": "The official IDSP weekly outbreak reports are linked; structured live case totals are not imported.",
        "surveillance_reports_url": "https://idsp.mohfw.gov.in/index4.php?lang=1&level=0&linkid=406&lid=3689",
        "surveillance_source": "Integrated Disease Surveillance Programme, Ministry of Health and Family Welfare, Government of India",
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "sources": [
            "Local disease education dataset (disease_data.json)",
            "IDSP weekly outbreak reports (Government of India)",
        ],
    }
