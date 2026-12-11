from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

ROOT: Path = Path(__file__).resolve().parents[1]
SCHEMA_PATH: Path = ROOT / "cases" / "schema" / "case_manifest.schema.json"
CASE_MANIFESTS: list[Path] = sorted((ROOT / "cases").glob("case_*/manifest.json"))
CASE_01: Path = ROOT / "cases" / "case_01_embassy_blackout" / "manifest.json"


def load_json(path: Path) -> Any:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


@pytest.fixture(scope="session")
def validator() -> Draft202012Validator:
    schema: dict[str, Any] = load_json(SCHEMA_PATH)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


@pytest.fixture()
def case_01() -> dict[str, Any]:
    """A fresh, mutable copy of the Case 1 manifest."""
    manifest: dict[str, Any] = load_json(CASE_01)
    return manifest
