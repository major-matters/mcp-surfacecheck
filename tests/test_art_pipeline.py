"""Offline tests for the Ideogram batch pipeline: guardrails, billing safety, post-processing."""

from __future__ import annotations

import copy
import io
import json
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from art_pipeline.generate_ideogram_assets import (
    Pipeline,
    PipelineError,
    load_manifest,
    postprocess,
    validate_manifest,
)
from tests.conftest import ROOT

Json = dict[str, Any]


def png_bytes(size: tuple[int, int] = (96, 64)) -> bytes:
    image = Image.new("RGB", size)
    image.putdata([((x * 5) % 256, (y * 7) % 256, (x * y) % 256) for y in range(size[1]) for x in range(size[0])])
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class FakeIdeogram:
    """Scripted transport that records every call."""

    def __init__(self, post_response: Json | Exception, post_status: int = 200, poll_responses: list[Json] | None = None) -> None:
        self.calls: list[tuple[str, str, Json | None, dict[str, str]]] = []
        self.post_response: Json | Exception = post_response
        self.post_status: int = post_status
        self.poll_responses: list[Json] = list(poll_responses or [])

    def __call__(self, method: str, url: str, body: Json | None, headers: dict[str, str], timeout: float) -> tuple[int, bytes]:
        self.calls.append((method, url, body, headers))
        if method == "POST":
            if isinstance(self.post_response, Exception):
                raise self.post_response
            return self.post_status, json.dumps(self.post_response).encode()
        if "/v2/generations/" in url:
            return 200, json.dumps(self.poll_responses.pop(0)).encode()
        return 200, b"<svg xmlns='http://www.w3.org/2000/svg'/>" if url.endswith(".svg") else png_bytes()

    def posts(self) -> list[str]:
        return [url for method, url, _, _ in self.calls if method == "POST"]


@pytest.fixture()
def manifest() -> Json:
    return load_manifest()


def asset(manifest: Json, asset_id: str) -> Json:
    return next(a for a in manifest["assets"] if a["id"] == asset_id)


def make(manifest: Json, fake: FakeIdeogram, tmp_path: Path) -> Pipeline:
    return Pipeline(manifest, "test-key", fake, tmp_path / "raw", tmp_path / "out", sleep=lambda _: None, log=lambda _: None)


# --- manifest guardrails --------------------------------------------------------


def test_shipped_manifest_passes_guardrails(manifest: Json) -> None:
    case_text: str = (ROOT / "cases" / manifest["case_id"] / "manifest.json").read_text(encoding="utf-8")
    assert validate_manifest(manifest, case_text) == []
    assert len(manifest["assets"]) == 13
    assert {c["endpoint"] for c in manifest["channels"].values()} == {
        "/v2/image/generate/ideogram-4-5",
        "/v2/svg/generate/ideogram-vector-1",
    }


@pytest.mark.parametrize(
    ("mutate", "expected"),
    [
        (lambda m: asset(m, "prop_panel_e31_placard")["request"].update(magic_prompt="auto"), "magic_prompt"),
        (lambda m: asset(m, "prop_panel_e31_placard")["request"].update(text_prompt="x"), "text_prompt"),
        (lambda m: asset(m, "prop_fax_microfiche_vistula").update(exact_text=["VISTULA HOLDINGS GMBH"]), "not quoted"),
        (lambda m: m["channels"]["raster"].update(endpoint="/v1/ideogram-v3/generate"), "/v2/"),
        (lambda m: asset(m, "ui_bureau_crest_svg")["outputs"][0].update(path="../../escape.svg"), "escapes"),
    ],
)
def test_guardrail_violations_are_caught(manifest: Json, mutate: Any, expected: str) -> None:
    mutate(manifest)
    assert any(expected in e for e in validate_manifest(manifest))


def test_clue_text_must_exist_in_case_manifest(manifest: Json) -> None:
    stub: Json = asset(manifest, "prop_turnstile_ticket_vis09")
    stub["exact_text"] = ["PASS VIS-10"]
    stub["request"]["prompt"] = 'A stub reading "PASS VIS-10".'
    case_text: str = (ROOT / "cases" / manifest["case_id"] / "manifest.json").read_text(encoding="utf-8")
    assert any("does not appear in the case manifest" in e for e in validate_manifest(manifest, case_text))


# --- billing safety -------------------------------------------------------------


def test_dry_run_only_sends_dry_run_requests_and_writes_nothing(manifest: Json, tmp_path: Path) -> None:
    quote: Json = {"object": "price_quote", "billing_identifier": "x", "quantity": 1, "usd_micros": 60000, "credit_millis": 6000, "qualifier": "exact"}
    lines: list[str] = []
    fake = FakeIdeogram(quote)
    pipeline: Pipeline = Pipeline(manifest, "test-key", fake, tmp_path / "raw", tmp_path / "out", sleep=lambda _: None, log=lines.append)
    assert pipeline.dry_run(manifest["assets"]) is True
    assert lines[-1] == "dry run: 13/13 requests quoted, total $0.78 (78 credits)"
    assert len(fake.calls) == 13
    assert all(method == "POST" and url.endswith("?dry_run=true") for method, url, _, _ in fake.calls)
    assert all(headers["Api-Key"] == "test-key" for _, _, _, headers in fake.calls)
    assert not (tmp_path / "raw").exists() and not (tmp_path / "out").exists()


def test_sync_generation_downloads_and_post_processes(manifest: Json, tmp_path: Path) -> None:
    fake = FakeIdeogram({"generation_id": "g1", "data": [{"url": "https://cdn.example/a.png", "is_image_safe": True}]})
    target: Json = asset(manifest, "prop_fax_microfiche_vistula")
    pipeline: Pipeline = make(manifest, fake, tmp_path)
    assert pipeline.run([target]) is True
    assert fake.posts() == ["https://api.ideogram.ai/v2/image/generate/ideogram-4-5"]
    assert fake.calls[0][2] == target["request"]
    with Image.open(tmp_path / "out" / "faxes" / "fax_vistula_1200000_dm.png") as image:
        assert (image.mode, image.size) == ("1", (512, 512))
    # A second run reuses the raw cache: no further network calls at all.
    before: int = len(fake.calls)
    assert make(manifest, fake, tmp_path).run([target]) is True
    assert len(fake.calls) == before


def test_async_generation_is_polled_not_reposted(manifest: Json, tmp_path: Path) -> None:
    fake = FakeIdeogram(
        {"generation_id": "gen_123"},
        poll_responses=[
            {"generation_id": "gen_123", "status": "pending"},
            {"generation_id": "gen_123", "status": "completed", "data": [{"object_type": "svg.generation", "url": "https://cdn.example/seal.svg"}]},
        ],
    )
    assert make(manifest, fake, tmp_path).run([asset(manifest, "ui_bureau_crest_svg")]) is True
    assert fake.posts() == ["https://api.ideogram.ai/v2/svg/generate/ideogram-vector-1"]
    polls: list[str] = [url for method, url, _, _ in fake.calls if "/v2/generations/" in url]
    assert polls == ["https://api.ideogram.ai/v2/generations/gen_123"] * 2
    assert (tmp_path / "out" / "ui" / "bureau_seal.svg").read_text().startswith("<svg")


def test_timeout_is_never_retried_and_blocks_reruns(manifest: Json, tmp_path: Path) -> None:
    fake = FakeIdeogram(TimeoutError("read timed out"))
    target: Json = asset(manifest, "tex_embassy_wainscoting")
    assert make(manifest, fake, tmp_path).run([target]) is False
    assert len(fake.posts()) == 1
    # A fresh process must refuse to POST again until a human clears the ledger entry.
    rerun: Pipeline = make(manifest, fake, tmp_path)
    with pytest.raises(PipelineError, match="force-repost"):
        rerun.fetch_raw(target)
    assert len(fake.posts()) == 1


def test_server_error_is_treated_as_unknown_outcome(manifest: Json, tmp_path: Path) -> None:
    fake = FakeIdeogram({"error": "boom"}, post_status=502)
    target: Json = asset(manifest, "tex_embassy_carpet")
    assert make(manifest, fake, tmp_path).run([target]) is False
    assert make(manifest, fake, tmp_path).run([target]) is False
    assert len(fake.posts()) == 1


def test_validation_rejection_may_be_reposted_after_a_fix(manifest: Json, tmp_path: Path) -> None:
    target: Json = asset(manifest, "mugshot_klara_novak")
    rejecting = FakeIdeogram({"error": "bad aspect_ratio"}, post_status=400)
    assert make(manifest, rejecting, tmp_path).run([target]) is False
    accepting = FakeIdeogram({"generation_id": "g2", "data": [{"url": "https://cdn.example/k.png"}]})
    assert make(manifest, accepting, tmp_path).run([target]) is True
    assert len(accepting.posts()) == 1


# --- post-processing ------------------------------------------------------------


@pytest.mark.parametrize(
    ("mode", "size", "expected_mode"),
    [
        ("cover", (462, 174), "RGB"),
        ("psx", (512, 256), "P"),
        ("halftone", (256, 320), "1"),
        ("fax_1bit", (256, 256), "1"),
        ("seamless_psx", (256, 256), "P"),
    ],
)
def test_postprocess_modes(mode: str, size: tuple[int, int], expected_mode: str) -> None:
    with Image.open(io.BytesIO(png_bytes((300, 200)))) as source:
        result: Image.Image = postprocess(source, mode, size)
    assert (result.mode, result.size) == (expected_mode, size)
    if expected_mode == "P":
        assert len(result.getcolors() or []) <= 32
    if expected_mode == "1":
        assert len(result.getcolors() or []) == 2  # real dithering, not a flat threshold


def test_seamless_tile_edges_match() -> None:
    with Image.open(io.BytesIO(png_bytes((300, 200)))) as source:
        tile: Image.Image = postprocess(source, "seamless_psx", (64, 64)).convert("RGB")
    assert [tile.getpixel((0, y)) for y in range(64)] == [tile.getpixel((63, y)) for y in range(64)]
    assert [tile.getpixel((x, 0)) for x in range(64)] == [tile.getpixel((x, 63)) for x in range(64)]


def test_manifest_fixture_is_not_mutated_between_tests(manifest: Json) -> None:
    assert copy.deepcopy(manifest) == load_manifest()


def test_failed_generation_may_be_reposted_but_a_pending_one_is_only_polled(manifest: Json, tmp_path: Path) -> None:
    target: Json = asset(manifest, "mugshot_marcus_vance")
    failing = FakeIdeogram({"generation_id": "g1"}, poll_responses=[{"status": "failed", "failure_reason": "content_policy_violation"}])
    assert make(manifest, failing, tmp_path).run([target]) is False
    retry = FakeIdeogram({"generation_id": "g2"}, poll_responses=[{"status": "completed", "data": [{"url": "https://cdn.example/m.png"}]}])
    assert make(manifest, retry, tmp_path).run([target]) is True
    assert len(retry.posts()) == 1

    other: Json = asset(manifest, "mugshot_elena_rostova")
    pending = FakeIdeogram({"generation_id": "g3"}, poll_responses=[{"status": "pending"}] * 3)
    manifest["api"]["poll_timeout_sec"] = 0
    assert make(manifest, pending, tmp_path).run([other]) is False
    resumed = FakeIdeogram({"generation_id": "never"}, poll_responses=[{"status": "completed", "data": [{"url": "https://cdn.example/e.png"}]}])
    manifest["api"]["poll_timeout_sec"] = 300
    assert make(manifest, resumed, tmp_path).run([other]) is True
    assert resumed.posts() == [] and "/v2/generations/g3" in resumed.calls[0][1]


def test_unsafe_result_is_reported_not_downloaded(manifest: Json, tmp_path: Path) -> None:
    fake = FakeIdeogram({"generation_id": "g1"}, poll_responses=[{"status": "completed", "data": [{"url": "", "is_image_safe": False}]}])
    assert make(manifest, fake, tmp_path).run([asset(manifest, "mugshot_klara_novak")]) is False
    assert list((tmp_path / "raw").glob("*.png")) == []
