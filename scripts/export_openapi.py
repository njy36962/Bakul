"""Export the public API contract without connecting to PostgreSQL."""

import json
from pathlib import Path

from services.api.app import app

path = Path("docs/api/openapi.json")
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps(app.openapi(), indent=2) + "\n", encoding="utf-8")
print(path)
