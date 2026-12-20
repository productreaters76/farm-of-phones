"""Local PFVF frame OCR engine resolving visible text and UiBounds when UI tree is unavailable."""

from __future__ import annotations

import json
import re
import shutil
import struct
import subprocess
import xml.etree.ElementTree as ET
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from phonefarm.domain.pfdp import PfvfCodec, PfvfDecodeError, UiBounds, decode_pfvf_frame

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")


class OcrTextBlock(BaseModel):
    """Recognized visible text block on a PFVF screen frame."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1)
    bounds: UiBounds
    confidence: float = Field(default=0.95, ge=0.0, le=1.0)


class OcrEngine(Protocol):
    """Hardware-agnostic OCR interface operating strictly on PFVF binary frames."""

    def extract_text_blocks(self, pfvf_frame: bytes) -> list[OcrTextBlock]: ...


def _parse_float(raw: str | None, default: float = 0.0) -> float:
    if not raw:
        return default
    match = _NUM_RE.search(raw)
    return float(match.group(0)) if match else default


def _extract_from_svg(svg_bytes: bytes, frame_w: int, frame_h: int) -> list[OcrTextBlock]:
    try:
        root = ET.fromstring(svg_bytes.decode("utf-8", errors="replace"))
    except ET.ParseError:
        return []

    blocks: list[OcrTextBlock] = []
    for elem in root.iter():
        tag_local = elem.tag.rsplit("}", 1)[-1]
        if tag_local != "text":
            continue
        full_text = "".join(elem.itertext()).strip()
        if not full_text:
            continue

        explicit = elem.attrib.get("data-bounds")
        if explicit:
            parts = [int(float(p.strip())) for p in explicit.split(",") if p.strip()]
            if len(parts) == 4 and parts[2] >= parts[0] and parts[3] >= parts[1]:
                blocks.append(
                    OcrTextBlock(
                        text=full_text,
                        bounds=UiBounds(
                            left=max(0, parts[0]),
                            top=max(0, parts[1]),
                            right=min(frame_w, parts[2]),
                            bottom=min(frame_h, parts[3]),
                        ),
                        confidence=0.99,
                    )
                )
                continue

        x = _parse_float(elem.attrib.get("x"), 0.0)
        y = _parse_float(elem.attrib.get("y"), 0.0)
        font_size = max(14.0, _parse_float(elem.attrib.get("font-size"), 32.0))
        est_width = max(font_size, len(full_text) * font_size * 0.56)
        anchor = elem.attrib.get("text-anchor", "start")

        if anchor == "middle":
            left_f = x - est_width / 2.0
        elif anchor == "end":
            left_f = x - est_width
        else:
            left_f = x

        left = max(0, min(frame_w - 2, int(round(left_f))))
        top = max(0, min(frame_h - 2, int(round(y - font_size))))
        right = max(left + 2, min(frame_w, int(round(left_f + est_width))))
        bottom = max(top + 2, min(frame_h, int(round(y + font_size * 0.35))))
        blocks.append(
            OcrTextBlock(
                text=full_text,
                bounds=UiBounds(left=left, top=top, right=right, bottom=bottom),
                confidence=0.96,
            )
        )
    return blocks


def _extract_png_text_metadata(png_bytes: bytes) -> list[OcrTextBlock]:
    """Read optional `phonefarm-ocr` tEXt chunk embedded in synthetic PNG fixtures."""
    if not png_bytes.startswith(_PNG_SIGNATURE):
        return []
    offset = 8
    total = len(png_bytes)
    while offset + 8 <= total:
        length, chunk_type = struct.unpack(">I4s", png_bytes[offset : offset + 8])
        data_start = offset + 8
        data_end = data_start + length
        if data_end + 4 > total:
            break
        if chunk_type == b"tEXt":
            chunk_data = png_bytes[data_start:data_end]
            if b"\x00" in chunk_data:
                key, val = chunk_data.split(b"\x00", 1)
                if key == b"phonefarm-ocr":
                    try:
                        items = json.loads(val.decode("utf-8"))
                        return [OcrTextBlock.model_validate(it) for it in items]
                    except Exception:
                        return []
        offset = data_end + 4
    return []


def _extract_via_tesseract_cli(image_bytes: bytes, frame_w: int, frame_h: int) -> list[OcrTextBlock]:
    tesseract_bin = shutil.which("tesseract")
    if not tesseract_bin:
        return []
    try:
        proc = subprocess.run(
            [tesseract_bin, "stdin", "stdout", "-l", "rus+eng", "tsv"],
            input=image_bytes,
            capture_output=True,
            timeout=4.0,
            check=False,
        )
        if proc.returncode != 0:
            proc = subprocess.run(
                [tesseract_bin, "stdin", "stdout", "tsv"],
                input=image_bytes,
                capture_output=True,
                timeout=4.0,
                check=False,
            )
        if proc.returncode != 0:
            return []
    except Exception:
        return []

    lines = proc.stdout.decode("utf-8", errors="replace").splitlines()
    blocks: list[OcrTextBlock] = []
    for line in lines[1:]:
        cols = line.split("\t")
        if len(cols) < 12:
            continue
        word = cols[11].strip()
        if not word:
            continue
        try:
            conf = float(cols[10])
            if conf < 25.0:
                continue
            left = max(0, min(frame_w - 1, int(cols[6])))
            top = max(0, min(frame_h - 1, int(cols[7])))
            w = max(1, int(cols[8]))
            h = max(1, int(cols[9]))
            right = min(frame_w, left + w)
            bottom = min(frame_h, top + h)
            blocks.append(
                OcrTextBlock(
                    text=word,
                    bounds=UiBounds(left=left, top=top, right=right, bottom=bottom),
                    confidence=min(1.0, max(0.0, conf / 100.0)),
                )
            )
        except ValueError:
            continue
    return blocks


class LocalPfvfOcrEngine:
    """Shared local OCR engine supporting SVG frames, PNG metadata, and Tesseract CLI."""

    def extract_text_blocks(self, pfvf_frame: bytes) -> list[OcrTextBlock]:
        if not pfvf_frame:
            return []
        try:
            decoded = decode_pfvf_frame(pfvf_frame)
        except PfvfDecodeError:
            return []

        if decoded.codec == PfvfCodec.SVG:
            return _extract_from_svg(decoded.payload, decoded.width, decoded.height)

        if decoded.codec == PfvfCodec.PNG:
            meta_blocks = _extract_png_text_metadata(decoded.payload)
            if meta_blocks:
                return meta_blocks
            return _extract_via_tesseract_cli(decoded.payload, decoded.width, decoded.height)

        if decoded.codec == PfvfCodec.JPEG:
            return _extract_via_tesseract_cli(decoded.payload, decoded.width, decoded.height)

        return []
