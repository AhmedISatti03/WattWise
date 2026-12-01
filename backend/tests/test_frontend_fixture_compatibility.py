"""Prevent drift between Miray's fixture mode and the running mock's examples."""
import json

import pytest

from wattwise.config import REPO_ROOT


@pytest.mark.parametrize("filename", [
    "normal.json", "empty.json", "partial-data.json", "device-disconnected.json",
    "error.json", "periods/last-complete-day-contributions.json",
])
def test_shared_frontend_fixtures_match_backend_examples(filename):
    backend = REPO_ROOT / "docs/api/examples/v0.1" / filename
    frontend = REPO_ROOT / "frontend/src/data/fixtures/v0.1" / filename
    assert json.loads(backend.read_text(encoding="utf-8")) == json.loads(frontend.read_text(encoding="utf-8"))
