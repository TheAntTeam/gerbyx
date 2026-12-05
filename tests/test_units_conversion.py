"""Tests for Gerber unit conversion (issue #1).

A Gerber file declares its unit with %MOIN*% / %MOMM*%.  The processor must be
able to return geometries in a requested output unit (like ExcellonState does
for drill files), while keeping the legacy behaviour when no output unit is
requested.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from shapely.ops import unary_union

from gerbyx.dispatcher import process_file
from gerbyx.errors import UnsupportedFormatError
from gerbyx.parser import GerberParser
from gerbyx.processor import GerberProcessor
from gerbyx.tokenizer import tokenize_gerber
from gerbyx.units import (
    INCH_TO_MM,
    MM_TO_INCH,
    coerce_units,
    normalize_unit_code,
    units_conversion_factor,
)

PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = PROJECT_ROOT / "data"

# 1 inch square, 0.010" aperture (the file from the issue report)
INCH_SQUARE = """%FSLAX34Y34*%
%MOIN*%
%ADD10C,0.010*%
D10*
X0Y0D02*
X10000Y0D01*
X10000Y10000D01*
X0Y10000D01*
X0Y0D01*
M02*
"""

# The same square expressed in millimetres
MM_SQUARE = """%FSLAX34Y34*%
%MOMM*%
%ADD10C,0.254*%
D10*
X0Y0D02*
X254000Y0D01*
X254000Y254000D01*
X0Y254000D01*
X0Y0D01*
M02*
"""

INCH_FLASH = """%FSLAX34Y34*%
%MOIN*%
%ADD10C,0.010*%
D10*
X0Y0D03*
M02*
"""

INCH_SR = """%FSLAX34Y34*%
%MOIN*%
%ADD10C,0.010*%
%SRX2Y2I1.0J1.0*%
D10*
X0Y0D03*
%SR*%
M02*
"""

# Macro with a 45 degree rotation: rotation must NOT be scaled, dimensions must.
INCH_MACRO_ROT = """%FSLAX34Y34*%
%MOIN*%
%AMROT*
21,1,0.010,0.010,0,0,45*%
%ADD10ROT*%
D10*
X0Y0D03*
M02*
"""

INCH_APERTURE_BLOCK = """%FSLAX34Y34*%
%MOIN*%
%ABD20*%
%ADD21C,0.010*%
D21*
X0Y0D03*
%ABEND*%
D20*
X0Y0D03*
M02*
"""

INCH_ARC_REGION = """%FSLAX34Y34*%
%MOIN*%
G75*
G36*
X0Y0D02*
G03X0Y0I5000J0D01*
G37*
M02*
"""

# No %MO% declaration: the unit has to come from hint_units.
NO_UNIT_LINE = """%FSLAX34Y34*%
%ADD10C,0.010*%
D10*
X0Y0D02*
X10000Y0D01*
M02*
"""


def parse(source, **kwargs):
    """Tokenize + parse `source` with a GerberProcessor configured by kwargs."""
    processor = GerberProcessor(**kwargs)
    GerberParser(processor).parse(tokenize_gerber(source))
    return processor


def bounds(source, **kwargs):
    """Return the bounds of the union of the generated geometries."""
    geometries = list(parse(source, **kwargs).geometries)
    assert geometries, "no geometry generated"
    return unary_union(geometries).bounds


def assert_bounds(actual, expected, tol=1e-9):
    assert actual == pytest.approx(expected, abs=tol)


# ─────────────────────────────────────────────────────────────── helpers


class TestUnitsHelpers:
    def test_normalize_unit_code(self):
        assert normalize_unit_code("IN") == "IN"
        assert normalize_unit_code("inch") == "IN"
        assert normalize_unit_code("MM") == "MM"
        assert normalize_unit_code(None) is None

    def test_normalize_rejects_unknown(self):
        with pytest.raises(ValueError):
            normalize_unit_code("furlong")

    def test_conversion_factor(self):
        assert units_conversion_factor("IN", "MM") == INCH_TO_MM
        assert units_conversion_factor("MM", "IN") == MM_TO_INCH
        assert units_conversion_factor("MM", "MM") == 1.0
        assert units_conversion_factor(None, "MM") == 1.0
        assert units_conversion_factor("IN", None) == 1.0

    def test_coerce_units(self):
        assert coerce_units("inch").code == "IN"
        assert coerce_units("mm").code == "MM"
        assert coerce_units(None) is None


# ───────────────────────────────────────────────────────────── core issue


class TestGerberUnitConversion:
    def test_inch_and_mm_files_give_same_geometry(self):
        """Issue #1: same square in inches and in millimetres → same geometry."""
        inch = bounds(INCH_SQUARE, output_units="MM")
        mm = bounds(MM_SQUARE, output_units="MM")
        assert_bounds(inch, mm, tol=1e-6)
        assert_bounds(inch, (-0.127, -0.127, 25.527, 25.527), tol=1e-6)

    def test_default_behaviour_is_unchanged(self):
        """No output_units requested → geometries keep the file unit (legacy)."""
        processor = parse(INCH_SQUARE)
        assert processor.state.units.code == "IN"
        assert processor.conversion_factor == 1.0
        assert_bounds(bounds(INCH_SQUARE), (-0.005, -0.005, 1.005, 1.005))

    def test_output_units_matching_input_is_noop(self):
        assert_bounds(
            bounds(INCH_SQUARE, output_units="INCH"),
            (-0.005, -0.005, 1.005, 1.005),
        )
        assert parse(INCH_SQUARE, output_units="INCH").conversion_factor == 1.0

    def test_mm_to_inch(self):
        assert_bounds(
            bounds(MM_SQUARE, output_units="IN"),
            (-0.005, -0.005, 1.005, 1.005),
            tol=1e-9,
        )

    def test_layers_and_geometries_are_coherent(self):
        """Both the layers and the public geometries use the output unit."""
        processor = parse(INCH_SQUARE, output_units="MM")
        layer_bounds = unary_union(processor.layers[0]["shapes"]).bounds
        assert_bounds(layer_bounds, (-0.127, -0.127, 25.527, 25.527), tol=1e-6)

    def test_units_declared_after_graphics_are_backfilled(self):
        """%MO% outside the header still yields consistently converted shapes."""
        source = (
            "%FSLAX34Y34*%\n"
            "%ADD10C,0.010*%\n"
            "D10*\n"
            "X0Y0D02*\n"
            "X10000Y10000D01*\n"
            "%MOIN*%\n"
            "M02*\n"
        )
        assert_bounds(
            bounds(source, output_units="MM"),
            (-0.127, -0.127, 25.527, 25.527),
            tol=1e-6,
        )


# ────────────────────────────────────────────────────── apertures/macros


class TestApertureConversion:
    @pytest.mark.parametrize(
        "aperture_def, expected_mm",
        [
            ("C,0.010", (-0.127, -0.127, 0.127, 0.127)),
            ("R,0.010X0.020", (-0.127, -0.254, 0.127, 0.254)),
            ("O,0.020X0.010", (-0.254, -0.127, 0.254, 0.127)),
            ("P,0.040X4", (-0.508, -0.508, 0.508, 0.508)),
        ],
    )
    def test_flashed_aperture_size_is_converted(self, aperture_def, expected_mm):
        source = (
            "%FSLAX34Y34*%\n"
            "%MOIN*%\n"
            f"%ADD10{aperture_def}*%\n"
            "D10*\n"
            "X0Y0D03*\n"
            "M02*\n"
        )
        assert_bounds(bounds(source, output_units="MM"), expected_mm, tol=1e-9)

    def test_stroked_line_uses_converted_aperture_width(self):
        """A 0.010"x0.020" rectangular aperture draws a 0.254x0.508 mm stroke."""
        source = (
            "%FSLAX34Y34*%\n"
            "%MOIN*%\n"
            "%ADD10R,0.010X0.020*%\n"
            "D10*\n"
            "X0Y0D02*\n"
            "X10000Y0D01*\n"
            "M02*\n"
        )
        inch = bounds(source)
        mm = bounds(source, output_units="MM")
        assert_bounds(mm, tuple(v * INCH_TO_MM for v in inch), tol=1e-9)
        # Height of the stroke equals the aperture height: 0.020" -> 0.508 mm.
        assert mm[3] - mm[1] == pytest.approx(0.508, abs=1e-9)
        # Length of the stroke: 1" plus half an aperture on each side.
        assert mm[2] - mm[0] == pytest.approx(25.4 + 0.254, abs=1e-9)

    def test_macro_dimensions_converted_rotation_untouched(self):
        inch = bounds(INCH_MACRO_ROT)
        mm = bounds(INCH_MACRO_ROT, output_units="MM")
        # Same shape, uniformly scaled: rotation stays 45 degrees in both.
        assert_bounds(mm, tuple(v * INCH_TO_MM for v in inch), tol=1e-9)
        # A 45 degree rotated 0.010" square spans 0.010*sqrt(2) * 25.4 mm.
        half = 0.010 * (2 ** 0.5) / 2 * INCH_TO_MM
        assert_bounds(mm, (-half, -half, half, half), tol=1e-6)

    def test_aperture_block_is_not_scaled_twice(self):
        """The temporary processor inside an AB must keep file units."""
        inch = bounds(INCH_APERTURE_BLOCK)
        mm = bounds(INCH_APERTURE_BLOCK, output_units="MM")
        assert_bounds(mm, tuple(v * INCH_TO_MM for v in inch), tol=1e-9)
        assert_bounds(mm, (-0.127, -0.127, 0.127, 0.127), tol=1e-6)


# ───────────────────────────────────────────────────── step&repeat/region


class TestStructureConversion:
    def test_step_and_repeat_offsets_are_converted(self):
        """SR distances are decimal numbers in MO units (Gerber spec §4.12).

        They are NOT coordinate data: %FS% does not apply to I/J. The 1.0 step below
        means one file unit (one inch), not 0.0001.
        """
        processor = parse(INCH_SR, output_units="MM")
        geometries = list(processor.geometries)
        assert len(geometries) == 4
        assert_bounds(
            unary_union(geometries).bounds,
            (-0.127, -0.127, 25.527, 25.527),
            tol=1e-6,
        )

    def test_region_with_arc_is_converted(self):
        inch = bounds(INCH_ARC_REGION)
        mm = bounds(INCH_ARC_REGION, output_units="MM")
        assert_bounds(mm, tuple(v * INCH_TO_MM for v in inch), tol=1e-9)
        processor = parse(INCH_ARC_REGION, output_units="MM")
        assert list(processor.geometries)[0].geom_type == "Polygon"


# ─────────────────────────────────────────────────────────────── hint units


class TestHintUnits:
    def test_hint_units_used_when_mo_is_missing(self):
        assert_bounds(
            bounds(NO_UNIT_LINE, output_units="MM", hint_units="INCH"),
            (-0.127, -0.127, 25.527, 0.127),
            tol=1e-6,
        )

    def test_declared_units_win_over_hint(self):
        assert_bounds(
            bounds(INCH_SQUARE, output_units="MM", hint_units="MM"),
            (-0.127, -0.127, 25.527, 25.527),
            tol=1e-6,
        )

    def test_no_units_no_hint_keeps_current_behaviour(self):
        assert_bounds(
            bounds(NO_UNIT_LINE, output_units="MM"),
            (-0.005, -0.005, 1.005, 0.005),
        )


# ──────────────────────────────────────────────────────────────── pipeline


class TestPipelineConversion:
    def test_process_file_converts_gerber(self):
        result = process_file(INCH_SQUARE, output_units="MM")
        assert result.format == "gerber"
        assert_bounds(
            unary_union(result.geometries).bounds,
            (-0.127, -0.127, 25.527, 25.527),
            tol=1e-6,
        )

    def test_process_file_hint_units(self):
        result = process_file(NO_UNIT_LINE, output_units="MM", hint_units="INCH")
        assert_bounds(
            unary_union(result.geometries).bounds,
            (-0.127, -0.127, 25.527, 0.127),
            tol=1e-6,
        )

    def test_mm_sample_files_are_unaffected(self):
        """Repo samples are all metric: MM output is a no-op."""
        result = process_file(DATA_DIR / "gerber_x3_correct.gbr", output_units="MM")
        inch = process_file(DATA_DIR / "gerber_x3_correct.gbr", output_units="IN")
        assert_bounds(
            unary_union(inch.geometries).bounds,
            tuple(v * MM_TO_INCH for v in unary_union(result.geometries).bounds),
            tol=1e-9,
        )


class TestCliConversion:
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

    def test_cli_output_units_inch(self, tmp_path):
        output_file = tmp_path / "out_inch.geojson"
        result = self._run_cli(
            str(DATA_DIR / "gerber_x3_correct.gbr"),
            "--format", "gerber",
            "--output-units", "inch",
            "--output", str(output_file),
        )
        assert result.returncode == 0, result.stderr

        data = json.loads(output_file.read_text())
        xs, ys = [], []
        for feature in data["features"]:
            def walk(coords):
                if coords and isinstance(coords[0], (int, float)):
                    xs.append(coords[0])
                    ys.append(coords[1])
                else:
                    for item in coords:
                        walk(item)
            walk(feature["geometry"]["coordinates"])

        assert max(xs) == pytest.approx(30.6 * MM_TO_INCH, abs=1e-6)
        assert max(ys) == pytest.approx(20.4 * MM_TO_INCH, abs=1e-6)


def test_issue_75_gcode_fixture_is_rejected():
    """`data/test_issue_75.gcode` is G-code (G21 = mm), not Gerber.

    The dispatcher must reject it instead of silently returning an empty Gerber
    image (see docs/UNSUPPORTED_FORMAT_HANDLING_PLAN.md).
    """
    fixture = DATA_DIR / "test_issue_75.gcode"
    if not fixture.exists():
        pytest.skip("data/test_issue_75.gcode fixture not available")

    with pytest.raises(UnsupportedFormatError):
        process_file(fixture)
