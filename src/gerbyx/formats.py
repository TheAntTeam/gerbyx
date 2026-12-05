"""
Lightweight format validation helpers.

These are deliberately tolerant marker checks, not full parsers: they answer the
question "does this text contain the minimum commands a Gerber/Excellon file
must have?" and are used by the dispatcher to avoid silently parsing arbitrary
text (G-code, CSV, README, ...) as a Gerber file.

References
----------
* Gerber Layer Format Specification Rev. 2024.05: %FS% and %MO% "must be used
  once and only once, in the header of the file, before the first operation
  command" (§4.2.1, §4.2.2); an aperture must be defined and selected before an
  operation (§4.4/§4.6); "The last command in a Gerber file must be the M02
  command" (§4.9); a file violating any requirement is wholly invalid (§2.12).
* EXCELLON Automation "Programmer's Manual": M48 "must appear on the first line
  of the part program header"; M95 or % ends the header; METRIC/INCH declare the
  unit and zero convention; tools are defined as TnnCd...; M30 ends the program.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import List, Tuple

# ─────────────────────────────────────────────────────────── file extensions

GERBER_EXTENSIONS = {
    ".gbr", ".ger", ".grb", ".gtl", ".gbl", ".gts", ".gbs", ".gto", ".gbo",
    ".gtp", ".gbp", ".gko", ".gm1", ".gml", ".gm2", ".g2", ".g3",
}
EXCELLON_EXTENSIONS = {".drl", ".drd", ".drll", ".xln", ".exc", ".ncd", ".nc"}
PCB_EXTENSIONS = GERBER_EXTENSIONS | EXCELLON_EXTENSIONS

# ──────────────────────────────────────────────────────────── Gerber markers

# Command bodies are matched without anchoring to line starts so that both
# multi-line files and compact single-line strings are recognised.
_GERBER_MARKERS = {
    "FS": re.compile(r"%?FS[LTD]?[AI]?X\d+Y\d+", re.IGNORECASE),
    "MO": re.compile(r"%?MO(?:MM|IN)", re.IGNORECASE),
    "ADD": re.compile(r"%?ADD\d+", re.IGNORECASE),
    "M02": re.compile(r"%?M02\*", re.IGNORECASE),
}

# ────────────────────────────────────────────────────────── Excellon markers

_EXCELLON_MARKERS = {
    "M48": re.compile(r"(?m)^\s*M48\b"),
    "UNITS": re.compile(r"(?m)^\s*(?:METRIC|INCH)\b"),
    "TOOL": re.compile(r"(?m)^\s*T\d+C[\d.]+", re.IGNORECASE),
    "M30": re.compile(r"(?m)^\s*M30\b"),
}


def _missing(text: str, markers: dict) -> List[str]:
    return [name for name, pattern in markers.items() if not pattern.search(text)]


GERBER_MARKER_NAMES: Tuple[str, ...] = tuple(_GERBER_MARKERS)
EXCELLON_MARKER_NAMES: Tuple[str, ...] = tuple(_EXCELLON_MARKERS)


def gerber_markers(text: str) -> List[str]:
    """Return the list of mandatory Gerber markers missing from `text`."""
    return _missing(text, _GERBER_MARKERS)


def excellon_markers(text: str) -> List[str]:
    """Return the list of mandatory Excellon markers missing from `text`."""
    return _missing(text, _EXCELLON_MARKERS)


def looks_like_gerber(text: str) -> bool:
    """True when at least one mandatory Gerber marker is present."""
    return len(gerber_markers(text)) < len(_GERBER_MARKERS)


def looks_like_excellon(text: str) -> bool:
    """True when at least one mandatory Excellon marker is present."""
    return len(excellon_markers(text)) < len(_EXCELLON_MARKERS)


def is_pcb_path(source) -> bool:
    """True when `source` looks like a path to a PCB file (by extension)."""
    if not isinstance(source, (str, Path)):
        return False
    if isinstance(source, str) and ("\n" in source or "\r" in source):
        return False
    try:
        return Path(str(source)).suffix.lower() in PCB_EXTENSIONS
    except (OSError, ValueError):
        return False
