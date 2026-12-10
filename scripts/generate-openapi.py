"""Write backend/openapi.json from the engine's routes, for `npm run generate:api`."""

import json
import tempfile
from pathlib import Path

from sensor.main import create_app

root = Path(__file__).resolve().parent.parent
with tempfile.TemporaryDirectory() as folder:
    schema = create_app(Path(folder), watch=False).openapi()
(root / "backend" / "openapi.json").write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n")
print("Wrote backend/openapi.json")
