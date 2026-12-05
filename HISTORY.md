# History

## 0.4.0 (2026-12-05)

### New Features
* **Format validation / unsupported input handling**: `process_file()` now raises
  `gerbyx.UnsupportedFormatError` when the input is neither Gerber nor Excellon (e.g. a
  G-code file, a CSV, an empty file) instead of silently returning an empty Gerber image.
  Detection metadata is available on the exception (`.detection`, `.reason`).
  `allow_unknown=True` restores the legacy permissive behaviour; `format_hint` now warns
  when the forced format's mandatory markers are missing.
* New helpers: `gerbyx.formats` (`gerber_markers`, `excellon_markers`, `looks_like_*`,
  `is_pcb_path`) and `gerbyx.errors` (`GerbyxError`, `UnsupportedFormatError`).
* CLI: new `--allow-unknown` flag; unsupported files exit with code **2**
  (`1` = I/O or parsing error, `0` = success).
* `process_file()` raises `FileNotFoundError` for a missing path that looks like a PCB file
  instead of parsing the path string as Gerber content.
* **Gerber unit conversion (issue #1)**: `GerberProcessor(output_units=..., hint_units=...)`
  now converts coordinates, aperture sizes, macro parameters, step & repeat offsets and
  regions to the requested output unit (`"MM"` / `"IN"`), matching the Excellon behaviour.
  `output_units=None` (default) keeps the historical behaviour: geometries stay in the
  unit declared by the file.
* `hint_units` provides the input unit when a Gerber file does not declare `%MO%`.
* `process_file()` and the CLI now apply `--output-units` (default `mm`) to Gerber files
  too, and `--units` acts as input-unit hint for both formats.
* Shared unit helpers in `gerbyx.units`: `normalize_unit_code`, `coerce_units`,
  `units_conversion_factor`.

### Behaviour changes
* `process_file()` / CLI now **reject** input that is neither Gerber nor Excellon
  (`UnsupportedFormatError` / exit code `2`). Previously such input was parsed as Gerber and
  reported as success with zero geometries. Use `allow_unknown=True` / `--allow-unknown` to
  keep the old behaviour.
* `process_file()` / CLI on a **Gerber file in inches** now return millimetres by default
  (previously the output silently stayed in inches while the banner already reported
  `Output units: MM`). Use `output_units=None` (library) or `--output-units inch` (CLI)
  to keep the old output. Direct users of `GerberProcessor()` are not affected.

### Documentation
* `docs/usage.md`: new "Units and conversion" and "Unsupported or unknown input" sections.
* `docs/GERBER_UNIT_CONVERSION_PLAN.md`: analysis and resolution plan for issue #1.
* `docs/UNSUPPORTED_FORMAT_HANDLING_PLAN.md`: analysis of undetected formats and of the
  `%SR%` offset question (verified against the Gerber/Excellon specs).

### Tests
* `tests/test_units_conversion.py` (Gerber unit conversion).
* `tests/test_unsupported_format.py` (undetected/unsupported input, forced formats, CLI exit codes).
* `tests/test_flashpads.py` now skips when its local-only sample board is absent.

## 0.2.3 (2026-03-23)

### Bug Fixes
* Robust handling of G04 comments and inline comments in tokenizer
* Gerber X3 attribute handling and negative macro parameters

## 0.2.0 (2026-03-07)

### New Features
* **Gerber X3 Support**:
  * Component reference designators (TO.C)
  * Component values (TO.CVal)
  * Inline comments with `#`
  * Explicit macro closing with `%AM*%`
  * Mandatory M02 end-of-file marker
  * Aperture blocks (AB) with full instantiation support
  * Delete attributes (TD) command
  * X3 validation with strict mode option
* **Gerber X2 Support**:
  * File attributes (TF)
  * Aperture attributes (TA)
  * Layer attributes (TO)
  * Macro apertures (AM)
  * Layer polarity (dark/clear)
* **Core Features**:
  * Shapely geometry generation
  * Built-in Matplotlib visualization
  * CLI tool for quick processing

### Performance Improvements
* **+38% speedup** on medium/large files
* **Optimizations**:
  * Pre-compiled regex patterns (90% reduction in re._compile calls)
  * Lazy geometries cache with on-demand calculation
  * Aperture shape cache for geometry reuse
  * Command lookup tables with O(1) set operations
  * Fast command dispatch with single slice `[:2]`
  * Batch union processing for large shape lists (>500 shapes)
* **Parsing**: +22% faster
* **Tokenization**: +13% faster
* **Small files**: +36% faster

### Security Fixes
* **CRITICAL: Remote Code Execution (RCE) - FIXED**
  * Removed `eval()` vulnerability in `_evaluate_expression()`
  * Implemented safe expression evaluator using Shunting-yard algorithm
  * Added whitelist validation for allowed characters
  * No access to Python builtins
  * Zero code execution risk

### Logging System
* Zero overhead logging with lazy evaluation
* Multiple levels: DEBUG, INFO, WARNING, ERROR
* Context managers for automatic timing
* Performance optimized with `is_debug_enabled()` checks
* No performance impact when debug disabled

### Documentation
* Added GERBER_X3_SUPPORT.md
* Added X3_NEW_FEATURES.md
* Added TESTING.md with 63 passing tests
* Added SECURITY.md with security policy
* Added SECURITY_FIX_EVAL.md with detailed fix documentation
* Added LOGGING_DOCUMENTATION.md
* Added comprehensive optimization documentation
* Performance analysis and benchmarks
* Complete documentation in docs/ folder

## 0.1.0 (2025-12-07)

* First release on PyPI
* Basic Gerber parsing functionality
* Shapely object generation
