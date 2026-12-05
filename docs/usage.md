# Usage

To use gerbyx in a project:

```python
import gerbyx
```

## Gerber: parse a file and get Shapely geometries

```python
from gerbyx.tokenizer import tokenize_gerber
from gerbyx.parser import GerberParser
from gerbyx.processor import GerberProcessor

with open("board-B_Cu.gbr", "r", encoding="utf-8") as f:
    source = f.read()

processor = GerberProcessor()
GerberParser(processor).parse(tokenize_gerber(source))

geometries = processor.geometries          # list of Shapely geometries
print(processor.state.units)               # Units(code='MM') or Units(code='IN')
```

## Units and conversion (Gerber and Excellon)

Both pipelines declare an **input unit** read from the file and accept an
**output unit** requested by the caller. Coordinates, aperture sizes, macro
parameters, step & repeat offsets and regions are all converted.

### Gerber

`GerberProcessor(output_units=..., hint_units=...)`

| Argument | Meaning |
|---|---|
| `output_units` | `"MM"` / `"INCH"` (`"IN"`). Geometries are returned in this unit. **`None` (default) keeps the file unit**, i.e. the historical behaviour. |
| `hint_units` | Input unit used **only** when the file does not declare `%MOIN*%` / `%MOMM*%`. Ignored when the file declares its unit. |

```python
# An inch Gerber file, converted to millimetres
processor = GerberProcessor(output_units="MM")
GerberParser(processor).parse(tokenize_gerber(source))

from shapely.ops import unary_union
print(unary_union(list(processor.geometries)).bounds)
# a 1" square with a 0.010" aperture -> (-0.127, -0.127, 25.527, 25.527)

# Legacy behaviour: geometries stay in the file unit (inches)
legacy = GerberProcessor()

# Legacy file without %MO%: tell the parser which unit to assume
hinted = GerberProcessor(output_units="MM", hint_units="INCH")
```

The conversion is applied once, when each geometry enters the layer
(`GerberProcessor._add_shape`): everything in Gerber — including the primitive
parameters of macros and step & repeat offsets — is expressed in the file unit,
while `exposure`, vertex counts and rotations are dimensionless and are left
untouched.

### Excellon

```python
from gerbyx.excellon.state import ExcellonState
from gerbyx.excellon.parser import ExcellonParser
from gerbyx.excellon.processor import ExcellonProcessor
from gerbyx.excellon.tokenizer import tokenize_excellon

state = ExcellonState(output_units="MM")        # default: MM
parser = ExcellonParser(state, hint_units=None)  # hint for ambiguous headers
parser.parse(tokenize_excellon(source))

geometries = ExcellonProcessor(state).geometries
```

### Unified dispatcher

```python
from gerbyx.dispatcher import process_file

result = process_file("drill.xln", output_units="MM")   # auto-detects excelon/gerber
result = process_file("layer.gbr", output_units="IN", hint_units="MM")
print(result.format, len(result.geometries))
```

## Command line

```bash
# Gerber or Excellon, auto-detected; output is in mm by default
python -m gerbyx.cli board-B_Cu.gbr --output board.geojson

# Convert an inch Gerber layer to millimetres
python -m gerbyx.cli board-B_Cu.gbr --output-units mm --output board.geojson

# Export in inches
python -m gerbyx.cli board-B_Cu.gbr --format gerber --output-units inch -o board.geojson

# File without a unit declaration (Gerber %MO% or Excellon METRIC/INCH)
python -m gerbyx.cli legacy.gbr --units inch --output-units mm -o legacy.geojson
```

`--units` overrides the **input** unit, `--output-units` selects the unit of the
generated geometries (default `mm`).

## Unsupported or unknown input

A file that is neither Gerber nor Excellon — G-code, CSV, a README, an empty
file — is **rejected** instead of being parsed as an empty Gerber image:

```python
from gerbyx.dispatcher import process_file
from gerbyx.errors import UnsupportedFormatError

try:
    process_file("toolpath.gcode")
except UnsupportedFormatError as e:
    print(e)
    # Unsupported file format for toolpath.gcode: detection=unknown, confidence 5%, ...
    print(e.detection.format, e.detection.reason)
```

The check uses the mandatory markers of both formats:

* Gerber: `%FS%`, `%MO%`, `%ADD%`, `M02*`
  (spec Rev. 2024.05 §4.2.1, §4.2.2, §4.9 — see also §2.12 on invalid files);
* Excellon: `M48`, `METRIC`/`INCH`, `TnnC…`, `M30`
  (EXCELLON *Programmer's Manual*).

Escape hatches:

```python
# keep the permissive legacy behaviour (empty result + detection metadata)
result = process_file("toolpath.gcode", allow_unknown=True)
result.detection.format      # 'unknown'

# force a parser; a warning is logged when mandatory markers are missing
result = process_file("legacy.gbr", format_hint="gerber")
```

On the command line an unsupported file exits with **code 2**:

```bash
$ gerbyx toolpath.gcode -o out.geojson
Unsupported format: Unsupported file format for toolpath.gcode: detection=unknown, ...
$ echo $?
2

$ gerbyx toolpath.gcode --allow-unknown -o out.geojson   # exit 0, 0 geometries
```

Exit codes: `0` success, `1` I/O or parsing error, `2` unsupported file format.
