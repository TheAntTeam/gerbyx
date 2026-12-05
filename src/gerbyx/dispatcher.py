"""
Format dispatcher: auto-detects Gerber vs Excellon and routes to the
appropriate pipeline.  Returns a unified result regardless of input type.

Both pipelines expose the same public surface:
    result.format       : "gerber" | "excellon"
    result.geometries   : list of Shapely objects
    result.primitives   : list of parsed primitives (Excellon only; [] for Gerber)
    result.state        : ExcellonState (Excellon only, None for Gerber)
    result.detection    : DetectionResult (auto-detect and ''unknown'' input)

Input that is neither Gerber nor Excellon (G-code, CSV, README, ...) raises
`UnsupportedFormatError` instead of being silently parsed as a Gerber file that
yields zero geometries. Pass `allow_unknown=True` to restore the permissive
behaviour.
"""
from __future__ import annotations
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple, Union

from .errors import UnsupportedFormatError
from .formats import (
    EXCELLON_MARKER_NAMES,
    GERBER_MARKER_NAMES,
    excellon_markers,
    gerber_markers,
    is_pcb_path,
)
from .logger import info, debug, warning


# ─────────────────────────────────────────────────────────────────── pipeline


def process_file(
    source: Union[str, Path],
    *,
    output_units: str = "MM",
    hint_units: Optional[str] = None,
    hint_coord_format: Optional[Union[str, Tuple[int, int]]] = None,
    arc_tolerance_mm: float = 0.01,
    max_arc_segments: int = 128,
    format_hint: Optional[Literal["auto", "gerber", "excellon"]] = None,
    allow_unknown: bool = False,
) -> "ProcessResult":
    """
    Auto-detect format and process a Gerber or Excellon file.

    Parameters
    ----------
    source            : file path (Path / str) or raw text content
    output_units      : desired output coordinate unit ("MM" | "INCH"), default "MM"
    hint_units        : force input unit interpretation ("MM" | "INCH" | None).
                        Used by both pipelines: for Excellon it overrides ambiguous
                        headers, for Gerber it provides the unit when %MO% is missing.
    hint_coord_format : force Excellon coordinate format (e.g. "2.3", "3.3", (2,3)).
                        Optional; when omitted parser uses file-declared format or defaults.
    arc_tolerance_mm  : chord-height tolerance for arc segmentation (mm).
    max_arc_segments  : hard upper limit on arc polyline segments.
    format_hint       : force format detection ("gerber" | "excellon" | "auto" | None)
    allow_unknown     : when True, input whose format cannot be detected is parsed as
                        Gerber (legacy permissive behaviour) instead of raising
                        UnsupportedFormatError. The detection result is still exposed
                        on ProcessResult.detection.

    Returns
    -------
    ProcessResult with:
        .format          : "gerber" | "excellon"
        .geometries      : list of Shapely objects  (both pipelines)
        .primitives      : list of DrillHit / SlotG85 / RouteSegment (Excellon only)
        .state           : ExcellonState (Excellon only, None for Gerber)
        .detection       : DetectionResult (auto-detect, or None when format_hint forced)

    Raises
    ------
    UnsupportedFormatError : when the input is empty, when auto-detection returns
                             "unknown" (unless allow_unknown=True), or when a forced
                             format finds none of its mandatory markers.
    FileNotFoundError      : when `source` looks like a path to a PCB file but does
                             not exist.
    """
    # Load text
    if isinstance(source, Path) or (isinstance(source, str) and "\n" not in source and len(source) < 512):
        p = Path(source)
        if p.is_file():
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                text = f.read()
            path_str = str(p)
        elif isinstance(source, Path) or is_pcb_path(source):
            raise FileNotFoundError(f"PCB file not found: {source}")
        else:
            # Not a path to an existing PCB file: treat the string as raw content.
            text = str(source)
            path_str = None
    else:
        text = str(source)
        path_str = None

    if not text.strip():
        raise UnsupportedFormatError(path_str or "<string>", None, reason="empty input")

    # Determine format
    fmt = (format_hint or "auto").lower()
    detection = None
    source_label = path_str or "<string>"

    if fmt == "auto":
        from .excellon.detector import detect_format
        detection = detect_format(text, path=path_str)
        debug(lambda: f"Format detection: {detection.format} (confidence={detection.confidence:.2f})")
        if detection.format == "unknown":
            if not allow_unknown:
                raise UnsupportedFormatError(source_label, detection)
            warning(
                f"Undetected input format ({detection.reason}); "
                "parsing as Gerber because allow_unknown=True"
            )
            fmt = "gerber"
        else:
            fmt = detection.format
    else:
        # Forced format: never fail silently, but keep the escape hatch working.
        markers = gerber_markers(text) if fmt == "gerber" else excellon_markers(text)
        total = len(GERBER_MARKER_NAMES) if fmt == "gerber" else len(EXCELLON_MARKER_NAMES)
        if markers:
            warning(
                f"Format '{fmt}' forced, but mandatory markers are missing: "
                f"{', '.join(markers)}"
            )
            if len(markers) == total and not allow_unknown:
                raise UnsupportedFormatError(
                    source_label,
                    None,
                    reason=f"forced format '{fmt}' but none of its markers were found",
                )

    if fmt == "excellon":
        return _run_excellon(
            text,
            output_units=output_units,
            hint_units=hint_units,
            hint_coord_format=hint_coord_format,
            arc_tolerance_mm=arc_tolerance_mm,
            max_arc_segments=max_arc_segments,
            detection=detection,
        )
    else:
        return _run_gerber(
            text,
            output_units=output_units,
            hint_units=hint_units,
            detection=detection,
        )


# ─────────────────────────────────────────────────────── Excellon pipeline


def _run_excellon(
    text: str,
    output_units: str,
    hint_units: Optional[str],
    hint_coord_format: Optional[Union[str, Tuple[int, int]]],
    arc_tolerance_mm: float,
    max_arc_segments: int,
    detection=None,
) -> "ProcessResult":
    from .excellon.state import ExcellonState
    from .excellon.tokenizer import tokenize_excellon
    from .excellon.parser import ExcellonParser
    from .excellon.processor import ExcellonProcessor

    state = ExcellonState(
        output_units=output_units.upper(),
        arc_tolerance_mm=arc_tolerance_mm,
        max_arc_segments=max_arc_segments,
    )

    # Apply hints from detector (e.g. guessed units) before parser sees them
    if detection and detection.hints.get("units") and not hint_units:
        debug(lambda: f"Using detector hint units: {detection.hints['units']}")
    if detection and detection.hints.get("zero_suppression"):
        state.zero_suppression = detection.hints["zero_suppression"]

    parser = ExcellonParser(
        state,
        hint_units=hint_units,
        hint_coord_format=hint_coord_format,
        auto_detect_coord_format=True,
        source_text=text,
    )
    tokens = tokenize_excellon(text)
    parser.parse(tokens)

    proc = ExcellonProcessor(state)
    proc.process(parser.primitives)

    info(f"Excellon pipeline: {len(parser.primitives)} primitives → {len(proc.geometries)} geometries")

    return ProcessResult(
        format="excellon",
        geometries=proc.geometries,
        detection=detection,
        state=state,
        primitives=parser.primitives,
    )


# ─────────────────────────────────────────────────────── Gerber pipeline


def _run_gerber(
    text: str,
    output_units: Optional[str] = "MM",
    hint_units: Optional[str] = None,
    detection=None,
) -> "ProcessResult":
    from .tokenizer import tokenize_gerber
    from .parser import GerberParser
    from .processor import GerberProcessor

    processor = GerberProcessor(output_units=output_units, hint_units=hint_units)
    parser = GerberParser(processor)
    tokens = tokenize_gerber(text)
    parser.parse(tokens)
    geometries = processor.geometries

    info(f"Gerber pipeline: {len(geometries)} geometries")

    return ProcessResult(
        format="gerber",
        geometries=geometries,
        detection=detection,
        state=None,
        primitives=[],
    )


# ─────────────────────────────────────────────────────── Result container


class ProcessResult:
    """Container for the output of process_file()."""

    def __init__(
        self,
        format: str,
        geometries: list,
        detection,
        state,
        primitives: list,
    ):
        self.format = format
        self.geometries = geometries
        self.detection = detection
        self.state = state          # ExcellonState for Excellon, None for Gerber
        self.primitives = primitives

    def __repr__(self) -> str:
        return (
            f"ProcessResult(format={self.format!r}, "
            f"primitives={len(self.primitives)}, "
            f"geometries={len(self.geometries)})"
        )

