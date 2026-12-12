#!/usr/bin/env python3
"""Batch Ideogram asset pipeline for Dead Drop Bureau.

    python3 art_pipeline/generate_ideogram_assets.py --validate-only   # offline checks
    python3 art_pipeline/generate_ideogram_assets.py --dry-run         # server quote, no billing
    python3 art_pipeline/generate_ideogram_assets.py                   # generate + post-process
    python3 art_pipeline/generate_ideogram_assets.py --postprocess-only

Guardrails enforced here:

* v2 endpoints only, model in the URL path; the legacy ``text_prompt`` field is refused.
* ``Api-Key`` comes strictly from ``os.environ["IDEOGRAM_API_KEY"]``.
* Results are downloaded straight into ``art_pipeline/raw_cache/`` (result URLs expire).
* A request is POSTed at most once.  The ledger records the POST *before* it is sent; if the
  outcome is unknown (timeout, 5xx, crash) the asset is blocked until a human clears it with
  ``--force-repost <id>``, because re-POSTing would bill twice.  Async jobs are polled by GET.
* Typographic assets must keep ``magic_prompt: "off"`` and quote their exact clue text.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Iterator

ROOT: Path = Path(__file__).resolve().parents[1]
PIPELINE_DIR: Path = ROOT / "art_pipeline"
MANIFEST_PATH: Path = PIPELINE_DIR / "asset_manifest.json"
RAW_CACHE: Path = PIPELINE_DIR / "raw_cache"
OUTPUT_ROOT: Path = ROOT / "assets" / "generated"
LEDGER_NAME: str = "ledger.json"
POST_MODES: frozenset[str] = frozenset({"raw", "cover", "halftone", "psx", "fax_1bit", "seamless_psx", "copy"})
BAYER_8: tuple[tuple[int, ...], ...] = (
    (0, 32, 8, 40, 2, 34, 10, 42),
    (48, 16, 56, 24, 50, 18, 58, 26),
    (12, 44, 4, 36, 14, 46, 6, 38),
    (60, 28, 52, 20, 62, 30, 54, 22),
    (3, 35, 11, 43, 1, 33, 9, 41),
    (51, 19, 59, 27, 49, 17, 57, 25),
    (15, 47, 7, 39, 13, 45, 5, 37),
    (63, 31, 55, 23, 61, 29, 53, 21),
)
# Clustered-dot screen: thresholds grow outward from the cell centre, giving print-style dots.
HALFTONE_4: tuple[tuple[int, ...], ...] = (
    (12, 5, 6, 13),
    (4, 0, 1, 7),
    (11, 3, 2, 8),
    (15, 10, 9, 14),
)

Json = dict[str, Any]
# (method, url, json_body_or_None, headers, timeout_sec) -> (status, body bytes).
# Must raise TimeoutError when the outcome of the request is unknown.
Transport = Callable[[str, str, Json | None, dict[str, str], float], tuple[int, bytes]]


class PipelineError(Exception):
    pass


class GenerationFailed(PipelineError):
    """The service reported the job as failed or unusable, so a fresh POST is safe."""


# --------------------------------------------------------------------------- manifest


def load_manifest(path: Path = MANIFEST_PATH) -> Json:
    with open(path, encoding="utf-8") as handle:
        manifest: Json = json.load(handle)
    return manifest


def validate_manifest(manifest: Json, case_text: str | None = None) -> list[str]:
    """Offline guardrail checks.  ``case_text`` is the raw case manifest, if available."""
    errors: list[str] = []
    for name, channel in manifest["channels"].items():
        if not channel["endpoint"].startswith("/v2/"):
            errors.append(f"channel {name}: endpoint must be a /v2/ path, got {channel['endpoint']}")
    if not manifest["api"]["poll_path"].startswith("/v2/"):
        errors.append("api.poll_path must be a /v2/ path")
    seen_ids: set[str] = set()
    seen_paths: set[str] = set()
    for asset in manifest["assets"]:
        asset_id: str = asset["id"]
        if asset_id in seen_ids:
            errors.append(f"duplicate asset id {asset_id}")
        seen_ids.add(asset_id)
        if asset["channel"] not in manifest["channels"]:
            errors.append(f"{asset_id}: unknown channel {asset['channel']}")
        request: Json = asset["request"]
        if "text_prompt" in request:
            errors.append(f"{asset_id}: legacy text_prompt field is forbidden")
        prompt: Any = request.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            errors.append(f"{asset_id}: request.prompt is required")
            prompt = ""
        if asset["typographic"]:
            channel: Json = manifest["channels"].get(asset["channel"], {})
            if channel.get("supports_magic_prompt", True) and request.get("magic_prompt") != "off":
                errors.append(f"{asset_id}: typographic assets must set magic_prompt to \"off\"")
            if not asset["exact_text"]:
                errors.append(f"{asset_id}: typographic assets must list exact_text")
        for text in asset["exact_text"]:
            if f'"{text}"' not in prompt:
                errors.append(f"{asset_id}: exact text {text!r} is not quoted in the prompt")
            if asset.get("diegetic") and case_text is not None and text.lower() not in case_text.lower():
                errors.append(f"{asset_id}: exact text {text!r} does not appear in the case manifest")
        if not asset["outputs"]:
            errors.append(f"{asset_id}: no outputs")
        for output in asset["outputs"]:
            if output["mode"] not in POST_MODES:
                errors.append(f"{asset_id}: unknown post mode {output['mode']}")
            if output["mode"] not in ("copy", "raw") and len(output.get("size", [])) != 2:
                errors.append(f"{asset_id}: output {output['path']} needs size [w, h]")
            if (asset["channel"] == "svg") != (output["mode"] == "copy"):
                errors.append(f"{asset_id}: svg assets use mode copy, raster assets do not")
            target: Path = (OUTPUT_ROOT / output["path"]).resolve()
            if OUTPUT_ROOT.resolve() not in target.parents:
                errors.append(f"{asset_id}: output path escapes assets/generated: {output['path']}")
            if output["path"] in seen_paths:
                errors.append(f"{asset_id}: duplicate output path {output['path']}")
            seen_paths.add(output["path"])
    return errors


# --------------------------------------------------------------------------- post-processing


def _threshold(gray: Any, matrix: tuple[tuple[int, ...], ...]) -> Any:
    from PIL import Image

    size: int = len(matrix)
    levels: int = size * size
    width, height = gray.size
    source: bytes = gray.tobytes()
    out = bytearray(width * height)
    for y in range(height):
        row: tuple[int, ...] = matrix[y % size]
        base: int = y * width
        for x in range(width):
            limit: float = (row[x % size] + 0.5) * 255.0 / levels
            out[base + x] = 255 if source[base + x] > limit else 0
    return Image.frombytes("L", (width, height), bytes(out)).convert("1")


def postprocess(image: Any, mode: str, size: tuple[int, int]) -> Any:
    """Turn a raw generation into a game-ready texture.  Pure function of its inputs."""
    from PIL import Image, ImageOps

    lanczos: Any = Image.Resampling.LANCZOS
    if mode == "cover":
        return ImageOps.fit(image.convert("RGB"), size, lanczos)
    if mode == "psx":
        fitted: Any = ImageOps.fit(image.convert("RGB"), size, lanczos)
        return fitted.quantize(colors=32, dither=Image.Dither.FLOYDSTEINBERG)
    if mode == "halftone":
        gray: Any = ImageOps.autocontrast(ImageOps.fit(image.convert("L"), size, lanczos))
        return _threshold(gray, HALFTONE_4)
    if mode == "fax_1bit":
        gray = ImageOps.autocontrast(ImageOps.fit(image.convert("L"), size, lanczos))
        return _threshold(gray, BAYER_8)
    if mode == "seamless_psx":
        # Mirror-tile a half-size copy so opposite edges match exactly, then crush the palette.
        half: tuple[int, int] = (size[0] // 2, size[1] // 2)
        tile: Any = ImageOps.fit(image.convert("RGB"), half, lanczos)
        sheet: Any = Image.new("RGB", size)
        sheet.paste(tile, (0, 0))
        sheet.paste(ImageOps.mirror(tile), (half[0], 0))
        sheet.paste(ImageOps.flip(tile), (0, half[1]))
        sheet.paste(ImageOps.flip(ImageOps.mirror(tile)), half)
        return sheet.quantize(colors=32, dither=Image.Dither.FLOYDSTEINBERG)
    raise PipelineError(f"unknown post mode {mode}")


def write_outputs(asset: Json, raw_path: Path, output_root: Path) -> list[Path]:
    written: list[Path] = []
    for output in asset["outputs"]:
        target: Path = output_root / output["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        if output["mode"] in ("copy", "raw"):
            shutil.copyfile(raw_path, target)
        else:
            from PIL import Image

            with Image.open(raw_path) as image:
                postprocess(image, output["mode"], (output["size"][0], output["size"][1])).save(
                    target, optimize=True
                )
        written.append(target)
    return written


# --------------------------------------------------------------------------- network


def urllib_transport(method: str, url: str, body: Json | None, headers: dict[str, str], timeout: float) -> tuple[int, bytes]:
    data: bytes | None = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()
    except urllib.error.URLError as error:
        if isinstance(error.reason, (TimeoutError, socket.timeout)):
            raise TimeoutError(str(error.reason)) from error
        raise PipelineError(f"network error for {url}: {error.reason}") from error


def _walk(node: Any) -> Iterator[tuple[str, Any]]:
    if isinstance(node, dict):
        for key, value in node.items():
            yield key, value
            yield from _walk(value)
    elif isinstance(node, list):
        for item in node:
            yield from _walk(item)


def find_result_url(response: Any) -> str | None:
    """First usable link in ``data[].url`` (image.generation / svg.generation objects)."""
    if not isinstance(response, dict):
        return None
    for item in response.get("data") or []:
        if isinstance(item, dict) and isinstance(item.get("url"), str) and item["url"].startswith("https://"):
            return str(item["url"])
    return None


def has_unsafe_result(response: Any) -> bool:
    data: Any = response.get("data") if isinstance(response, dict) else None
    return bool(data) and all(isinstance(i, dict) and i.get("is_image_safe") is False for i in data)


def find_generation_id(response: Any) -> str | None:
    value: Any = response.get("generation_id") if isinstance(response, dict) else None
    return value if isinstance(value, str) and value else None


def _decode(body: bytes) -> Any:
    try:
        return json.loads(body)
    except ValueError:
        return {"raw": body[:500].decode("utf-8", "replace")}


class Ledger:
    """Append-safe record of every billed POST, so nothing is ever sent twice by accident."""

    def __init__(self, cache_dir: Path) -> None:
        self.path: Path = cache_dir / LEDGER_NAME
        self.entries: dict[str, Json] = {}
        if self.path.exists():
            self.entries = json.loads(self.path.read_text(encoding="utf-8"))

    def get(self, asset_id: str) -> Json | None:
        return self.entries.get(asset_id)

    def set(self, asset_id: str, **fields: Any) -> None:
        entry: Json = self.entries.setdefault(asset_id, {})
        entry.update(fields, updated_at=int(time.time()))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp: Path = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.entries, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(temp, self.path)

    def clear(self, asset_id: str) -> None:
        self.entries.pop(asset_id, None)


class Pipeline:
    def __init__(
        self,
        manifest: Json,
        api_key: str,
        transport: Transport = urllib_transport,
        cache_dir: Path = RAW_CACHE,
        output_root: Path = OUTPUT_ROOT,
        sleep: Callable[[float], None] = time.sleep,
        log: Callable[[str], None] = print,
    ) -> None:
        self.manifest: Json = manifest
        self.api: Json = manifest["api"]
        self.headers: dict[str, str] = {"Api-Key": api_key, "Content-Type": "application/json"}
        self.transport: Transport = transport
        self.cache_dir: Path = cache_dir
        self.output_root: Path = output_root
        self.sleep: Callable[[float], None] = sleep
        self.log: Callable[[str], None] = log
        self.ledger: Ledger = Ledger(cache_dir)

    def _endpoint(self, asset: Json) -> str:
        return self.api["base_url"] + self.manifest["channels"][asset["channel"]]["endpoint"]

    def raw_path(self, asset: Json) -> Path:
        return self.cache_dir / f"{asset['id']}.{self.manifest['channels'][asset['channel']]['raw_ext']}"

    def dry_run(self, assets: list[Json]) -> bool:
        """Ask the server to validate and quote every request.  Writes nothing, bills nothing."""
        ok: bool = True
        total: int = 0
        credits: int = 0
        quoted: int = 0
        for asset in assets:
            status, body = self.transport(
                "POST", self._endpoint(asset) + "?dry_run=true", asset["request"], self.headers,
                float(self.api["request_timeout_sec"]),
            )
            response: Any = _decode(body)
            if 200 <= status < 300 and isinstance(response, dict) and response.get("object") == "price_quote":
                total += int(response.get("usd_micros", 0))
                credits += int(response.get("credit_millis", 0))
                quoted += 1
                self.log(
                    f"[quote] {asset['id']}: ${int(response.get('usd_micros', 0)) / 1e6:.3f} "
                    f"({int(response.get('credit_millis', 0)) / 1000:g} credits, {response.get('qualifier')}, "
                    f"{response.get('billing_identifier')})"
                )
            else:
                ok = False
                self.log(f"[invalid] {asset['id']}: HTTP {status} {json.dumps(response)[:400]}")
        self.log(
            f"dry run: {quoted}/{len(assets)} requests quoted, total ${total / 1e6:.2f} ({credits / 1000:g} credits)"
        )
        return ok

    def _poll(self, generation_id: str) -> str:
        url: str = self.api["base_url"] + self.api["poll_path"].format(generation_id=generation_id)
        deadline: float = time.monotonic() + float(self.api["poll_timeout_sec"])
        while True:
            try:
                status, body = self.transport("GET", url, None, self.headers, 30.0)
            except TimeoutError:
                status, body = 0, b"{}"  # GET is free and safe to repeat
            response: Any = _decode(body)
            state: str = str(response.get("status", "")) if isinstance(response, dict) else ""
            if 200 <= status < 300 and state == "completed":
                result: str | None = find_result_url(response)
                if result is not None:
                    return result
                reason: str = "flagged unsafe" if has_unsafe_result(response) else "returned no file"
                raise GenerationFailed(f"generation {generation_id} completed but {reason}")
            if state == "failed":
                raise GenerationFailed(
                    f"generation {generation_id} failed: {response.get('failure_reason', 'no reason given')}"
                )
            if 400 <= status < 500 and status != 429:
                raise PipelineError(f"poll of {generation_id} failed: HTTP {status} {json.dumps(response)[:300]}")
            if time.monotonic() >= deadline:
                raise PipelineError(f"generation {generation_id} still pending after poll timeout; rerun to resume polling")
            self.sleep(float(self.api["poll_interval_sec"]))

    def _resolve(self, asset_id: str, generation_id: str) -> str:
        try:
            return self._poll(generation_id)
        except GenerationFailed:
            self.ledger.set(asset_id, state="failed")
            raise

    def _download(self, url: str, target: Path) -> None:
        status, body = self.transport("GET", url, None, {}, 120.0)
        if not 200 <= status < 300 or not body:
            raise PipelineError(f"download failed with HTTP {status}: {url}")
        target.parent.mkdir(parents=True, exist_ok=True)
        temp: Path = target.with_suffix(target.suffix + ".part")
        temp.write_bytes(body)
        os.replace(temp, target)

    def fetch_raw(self, asset: Json) -> Path:
        """Ensure the raw generation is cached, POSTing at most once per asset."""
        asset_id: str = asset["id"]
        raw: Path = self.raw_path(asset)
        if raw.exists():
            return raw
        entry: Json | None = self.ledger.get(asset_id)
        result_url: str | None = None
        if entry is not None and entry["state"] not in ("rejected", "failed"):
            if entry.get("generation_id"):
                # Each poll returns fresh 24-hour links, so never reuse a stored one.
                result_url = self._resolve(asset_id, entry["generation_id"])
            else:
                raise PipelineError(
                    f"{asset_id}: an earlier POST has an unknown outcome ({entry['state']}). Re-POSTing may "
                    f"bill twice. Check your Ideogram account, then rerun with --force-repost {asset_id}."
                )
        if result_url is None:
            self.ledger.set(asset_id, state="posting")
            try:
                status, body = self.transport(
                    "POST", self._endpoint(asset), asset["request"], self.headers,
                    float(self.api["request_timeout_sec"]),
                )
            except TimeoutError as error:
                self.ledger.set(asset_id, state="timeout_unknown")
                raise PipelineError(f"{asset_id}: POST timed out; not retrying (no idempotency key)") from error
            response: Any = _decode(body)
            if 400 <= status < 500:
                self.ledger.set(asset_id, state="rejected", http_status=status)
                raise PipelineError(f"{asset_id}: rejected HTTP {status} {json.dumps(response)[:400]}")
            if not 200 <= status < 300:
                self.ledger.set(asset_id, state="server_error_unknown", http_status=status)
                raise PipelineError(f"{asset_id}: HTTP {status}; outcome unknown, not retrying")
            generation_id: str | None = find_generation_id(response)
            self.ledger.set(asset_id, state="accepted", generation_id=generation_id)
            result_url = find_result_url(response)
            if result_url is None:
                if generation_id is None:
                    raise PipelineError(f"{asset_id}: response has neither a result URL nor a generation id")
                result_url = self._resolve(asset_id, generation_id)
        self._download(result_url, raw)
        self.ledger.set(asset_id, state="downloaded")
        return raw

    def run(self, assets: list[Json]) -> bool:
        ok: bool = True
        for asset in assets:
            try:
                raw: Path = self.fetch_raw(asset)
                for target in write_outputs(asset, raw, self.output_root):
                    self.log(f"[ok] {asset['id']} -> {target.relative_to(self.output_root)}")
            except PipelineError as error:
                ok = False
                self.log(f"[fail] {error}")
        return ok


# --------------------------------------------------------------------------- cli


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--validate-only", action="store_true", help="offline manifest checks; no network")
    group.add_argument("--dry-run", action="store_true", help="server-side validation and credit quote; no billing")
    group.add_argument("--postprocess-only", action="store_true", help="rebuild assets/generated from raw_cache")
    parser.add_argument("--only", action="append", default=[], metavar="ID", help="limit to these asset ids")
    parser.add_argument("--force-repost", action="append", default=[], metavar="ID",
                        help="clear a blocked ledger entry so the asset is POSTed again (may bill again)")
    args = parser.parse_args(argv)

    manifest: Json = load_manifest()
    case_path: Path = ROOT / "cases" / manifest["case_id"] / "manifest.json"
    errors: list[str] = validate_manifest(manifest, case_path.read_text(encoding="utf-8"))
    for error in errors:
        print(f"[manifest] {error}", file=sys.stderr)
    if errors:
        return 1
    assets: list[Json] = [a for a in manifest["assets"] if not args.only or a["id"] in args.only]
    unknown: set[str] = set(args.only + args.force_repost) - {a["id"] for a in manifest["assets"]}
    if unknown:
        print(f"unknown asset ids: {sorted(unknown)}", file=sys.stderr)
        return 2
    if args.validate_only:
        print(f"manifest OK: {len(assets)} assets")
        return 0
    if args.postprocess_only:
        pipeline = Pipeline(manifest, api_key="")
        missing: list[str] = [a["id"] for a in assets if not pipeline.raw_path(a).exists()]
        for asset in assets:
            if asset["id"] not in missing:
                write_outputs(asset, pipeline.raw_path(asset), OUTPUT_ROOT)
        print(f"post-processed {len(assets) - len(missing)} assets; missing raw files: {missing}")
        return 1 if missing else 0
    try:
        api_key: str = os.environ["IDEOGRAM_API_KEY"]
    except KeyError:
        print("IDEOGRAM_API_KEY is not set", file=sys.stderr)
        return 2
    pipeline = Pipeline(manifest, api_key)
    try:
        if args.dry_run:
            return 0 if pipeline.dry_run(assets) else 1
        for asset_id in args.force_repost:
            pipeline.ledger.clear(asset_id)
        return 0 if pipeline.run(assets) else 1
    except (PipelineError, TimeoutError) as error:
        print(f"[fail] {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
