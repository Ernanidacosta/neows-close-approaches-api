import json
from pathlib import Path
from typing import Any

import pytest

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def feed_payload() -> dict[str, Any]:
    """Resposta do /feed no formato real da NASA (2 dias, 3 asteroides, 4 aproximações)."""
    return json.loads((FIXTURES_DIR / "neows_feed.json").read_text())
