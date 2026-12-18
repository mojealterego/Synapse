from __future__ import annotations

import json
from pathlib import Path

from synapse_server.api import app

ROOT = Path(__file__).resolve().parents[1]
output = ROOT / "docs" / "openapi.json"
output.parent.mkdir(parents=True, exist_ok=True)
output.write_text(json.dumps(app.openapi(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(f"Wrote {output.relative_to(ROOT)}")
