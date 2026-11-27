"""pytest 公共配置。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture
def policy() -> dict:
    return {
        "lock_seconds": 600.0,
        "min_lock_seconds": 60.0,
        "require_approval": True,
        "audit": True,
    }


@pytest.fixture
def store() -> dict:
    return {
        "locks": {},
        "unlock_requests": [],
        "audit": [],
        "successes": [],
    }