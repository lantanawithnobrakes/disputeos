import json
import shutil
import socket
from collections.abc import Callable
from pathlib import Path

import pytest

from disputeos.labels import load_labels
from disputeos.loader import PILOT_CASES_DIR, load_dataset, load_policies

TENANT = "tenant_demo_shop"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("tests must run offline")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


@pytest.fixture(scope="session")
def bundles():
    return load_dataset()


@pytest.fixture(scope="session")
def labels():
    return load_labels()


@pytest.fixture(scope="session")
def policies():
    return load_policies()


@pytest.fixture
def cases_dir(tmp_path) -> Path:
    """A disposable copy of the pilot cases that a test may corrupt."""
    return Path(shutil.copytree(PILOT_CASES_DIR, tmp_path / "cases"))


@pytest.fixture
def edit_case(cases_dir) -> Callable[[str, Callable[[dict], None]], Path]:
    """Apply one deliberate defect to a copied case.json; returns the cases directory."""

    def edit(case_id: str, change: Callable[[dict], None]) -> Path:
        path = cases_dir / case_id / "case.json"
        raw = json.loads(path.read_text())
        change(raw)
        path.write_text(json.dumps(raw))
        return cases_dir

    return edit
