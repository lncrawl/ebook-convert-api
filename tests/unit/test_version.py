"""The version is written in two places, and a release is checked against one of them."""

import tomllib
from pathlib import Path

import app.main as main_mod

_PYPROJECT = Path(__file__).resolve().parents[2] / "pyproject.toml"


def test_app_reports_the_pyproject_version():
    # The release workflow refuses a tag that differs from pyproject.toml. This
    # holds the version the service reports (/docs, /openapi.json) to the same
    # number, so a bump that misses app/main.py fails here and not in production.
    declared = tomllib.loads(_PYPROJECT.read_text(encoding="utf-8"))["project"]["version"]
    assert main_mod.app.version == declared
