from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aster.core.config import Settings  # noqa: E402
from aster.core.context import AppContext  # noqa: E402


@pytest.fixture()
def context(tmp_path: Path) -> AppContext:
    ctx = AppContext(Settings(data_dir=tmp_path))
    yield ctx
    ctx.close()
