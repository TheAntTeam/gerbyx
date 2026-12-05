"""Tests for unsupported / undetected input handling.

A file that is neither Gerber nor Excellon (G-code, CSV, README, empty) must be
rejected with `UnsupportedFormatError` instead of being silently parsed as an
empty Gerber image with exit code 0.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from gerbyx.dispatcher import process_file
from gerbyx.errors import GerbyxError, UnsupportedFormatError
from gerbyx.formats import (
    EXCELLON_MARKER_NAMES,
    GERBER_MARKER_NAMES,
    excellon_markers,
    gerber_markers,
    is_pcb_path,
    looks_like_excellon,
    looks_like_gerber,
)

PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = PROJECT_ROOT / "data"
GCODE_FIXTURE = DATA_DIR / "test_issue_75.gcode"
GERBER_FILE = DATA_DIR / "copper_top.gbr"
EXCELLON_FILE = DATA_DIR / "excellon_samples" / "kicad_metric_drill.drl"

GERBER_TEXT = (
    "%FSLAX34Y34*%\n"
    "%MOMM*%\n"
    "%ADD10C,0.254*%\n"
    "D10*\n"
    "X0Y0D02*\n"
    "X254000Y254000D01*\n"
    "M02*\n"
)

EXCELLON_TEXT = "M48\nMETRIC,LZ\nT1C0.800\n%\nT1\nX050000Y050000\nM30"


# ────────────────────────────────────────────────────────────── marker checks


class TestFormatMarkers:
    def test_gerber_file_has_all_markers(self):
        assert gerber_markers(GERBER_TEXT) == []
        assert len(GERBER_MARKER_NAMES) == 4

    def test_excellon_file_has_all_markers(self):
        assert excellon_markers(EXCELLON_TEXT) == []
        assert len(EXCELLON_MARKER_NAMES) == 4

    def test_gcode_has_no_markers(self):
        text = GCODE_FIXTURE.read_text() if GCODE_FIXTURE.exists() else "G21\nG90\nG0 X1 Y1\nT2\nM6\nM5"
        assert gerber_markers(text) == list(GERBER_MARKER_NAMES)
        assert excellon_markers(text) == list(EXCELLON_MARKER_NAMES)
        assert not looks_like_gerber(text)
        assert not looks_like_excellon(text)

    def test_headerless_excellon_is_recognised(self):
        text = "T1C0.800\nT1\nX050000Y050000\nM30"
        assert excellon_markers(text) == ["M48", "UNITS"]
        assert looks_like_excellon(text)

    @pytest.mark.parametrize(
        "name, expected",
        [
            ("board.gbr", True),
            ("board.GTL", True),
            ("drill.drl", True),
            ("drill.xln", True),
            ("notes.txt", False),
            ("%FSLAX24Y24*%\n%MOMM*%", False),
        ],
    )
    def test_is_pcb_path(self, name, expected):
        assert is_pcb_path(name) is expected


# ──────────────────────────────────────────────────────── dispatcher: strict


class TestUnsupportedFormat:
    def test_gcode_fixture_is_rejected(self):
        if not GCODE_FIXTURE.exists():
            pytest.skip("data/test_issue_75.gcode fixture not available")

        with pytest.raises(UnsupportedFormatError) as excinfo:
            process_file(GCODE_FIXTURE)

        err = excinfo.value
        assert err.detection is not None
        assert err.detection.format == "unknown"
        assert str(GCODE_FIXTURE) in str(err)

    def test_gcode_text_is_rejected(self):
        with pytest.raises(UnsupportedFormatError):
            process_file("G21\nG90\nM3 S1000.0\nG0 X1.000 Y1.000 Z1.000\nM5\n")

    def test_empty_input_is_rejected(self):
        for source in ("", "   \n\t\n"):
            with pytest.raises(UnsupportedFormatError) as excinfo:
                process_file(source)
            assert "empty" in str(excinfo.value).lower()

    def test_non_pcb_text_is_rejected(self):
        with pytest.raises(UnsupportedFormatError):
            process_file("a,b,c\n1,2,3\n4,5,6\n")

    def test_unsupported_format_error_is_gerbyx_error(self):
        with pytest.raises(GerbyxError):
            process_file("not a pcb\n")

    def test_error_classes_are_exported_by_the_package(self):
        import gerbyx

        assert gerbyx.UnsupportedFormatError is UnsupportedFormatError
        assert issubclass(gerbyx.UnsupportedFormatError, gerbyx.GerbyxError)

    def test_missing_pcb_file_raises_file_not_found(self):
        with pytest.raises(FileNotFoundError):
            process_file(DATA_DIR / "does_not_exist.gbr")


# ─────────────────────────────────────────────────────── dispatcher: lenient


class TestAllowUnknown:
    def test_allow_unknown_keeps_legacy_behaviour(self):
        if not GCODE_FIXTURE.exists():
            pytest.skip("data/test_issue_75.gcode fixture not available")

        result = process_file(GCODE_FIXTURE, allow_unknown=True)
        assert result.format == "gerber"
        assert result.geometries == []
        # Detection is still exposed so callers can tell what happened.
        assert result.detection is not None
        assert result.detection.format == "unknown"


# ────────────────────────────────────────────────────────── forced formats


class TestForcedFormat:
    def test_forced_gerber_on_gcode_is_rejected(self):
        if not GCODE_FIXTURE.exists():
            pytest.skip("data/test_issue_75.gcode fixture not available")

        with pytest.raises(UnsupportedFormatError) as excinfo:
            process_file(GCODE_FIXTURE, format_hint="gerber")
        assert "forced format" in str(excinfo.value)

    def test_forced_excellon_on_gcode_is_rejected(self):
        if not GCODE_FIXTURE.exists():
            pytest.skip("data/test_issue_75.gcode fixture not available")

        with pytest.raises(UnsupportedFormatError):
            process_file(GCODE_FIXTURE, format_hint="excellon")

    def test_forced_gerber_with_allow_unknown_succeeds_empty(self):
        if not GCODE_FIXTURE.exists():
            pytest.skip("data/test_issue_75.gcode fixture not available")

        result = process_file(GCODE_FIXTURE, format_hint="gerber", allow_unknown=True)
        assert result.format == "gerber"
        assert result.geometries == []

    def test_forced_format_on_matching_file_is_unaffected(self):
        gerber = process_file(GERBER_TEXT, format_hint="gerber")
        assert gerber.format == "gerber"
        assert gerber.geometries

        excellon = process_file(EXCELLON_TEXT, format_hint="excellon")
        assert excellon.format == "excellon"
        assert excellon.primitives or excellon.geometries

    def test_forced_excellon_with_missing_unit_marker_only_warns(self):
        """Headerless/ambiguous drill files must keep working when forced."""
        result = process_file(
            "T1C0.800\nT1\nX050000Y050000\nM30",
            format_hint="excellon",
            hint_units="MM",
        )
        assert result.format == "excellon"


# ──────────────────────────────────────────────────────────────── regression


class TestValidInputsStillWork:
    def test_auto_detected_gerber(self):
        result = process_file(GERBER_TEXT)
        assert result.format == "gerber"
        assert len(result.geometries) == 1

    def test_auto_detected_excellon(self):
        result = process_file(EXCELLON_TEXT)
        assert result.format == "excellon"
        assert result.geometries

    def test_repo_gerber_file(self):
        result = process_file(GERBER_FILE)
        assert result.format == "gerber"
        assert len(result.geometries) > 0

    def test_repo_excellon_file(self):
        result = process_file(EXCELLON_FILE)
        assert result.format == "excellon"
        assert result.geometries


# ─────────────────────────────────────────────────────────────────────── CLI


class TestCliUnsupportedFormat:
    def _run_cli(self, *args):
        env = os.environ.copy()
        src_path = str(PROJECT_ROOT / "src")
        if "PYTHONPATH" in env:
            env["PYTHONPATH"] = f"{src_path}{os.pathsep}{env['PYTHONPATH']}"
        else:
            env["PYTHONPATH"] = src_path
        return subprocess.run(
            [sys.executable, "-m", "gerbyx.cli", *args],
            capture_output=True,
            text=True,
            cwd=PROJECT_ROOT,
            env=env,
        )

    def test_cli_exit_code_2_on_unsupported_format(self, tmp_path):
        if not GCODE_FIXTURE.exists():
            pytest.skip("data/test_issue_75.gcode fixture not available")

        result = self._run_cli(str(GCODE_FIXTURE), "--output", str(tmp_path / "out.geojson"))
        assert result.returncode == 2, result.stdout + result.stderr
        assert "unsupported" in (result.stdout + result.stderr).lower()
        assert not (tmp_path / "out.geojson").exists()

    def test_cli_allow_unknown_restores_exit_0(self, tmp_path):
        if not GCODE_FIXTURE.exists():
            pytest.skip("data/test_issue_75.gcode fixture not available")

        result = self._run_cli(
            str(GCODE_FIXTURE), "--allow-unknown", "--output", str(tmp_path / "out.geojson")
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert "Generated 0 geometries" in result.stdout

    def test_cli_valid_gerber_still_exits_0(self, tmp_path):
        output_file = tmp_path / "out.geojson"
        result = self._run_cli(str(GERBER_FILE), "--output", str(output_file))
        assert result.returncode == 0, result.stdout + result.stderr

        data = json.loads(output_file.read_text())
        assert data["type"] == "FeatureCollection"
        assert data["features"]
