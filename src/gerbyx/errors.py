"""Exceptions raised by gerbyx."""


class GerbyxError(Exception):
    """Base class for all gerbyx errors."""


class UnsupportedFormatError(GerbyxError):
    """Raised when the input is neither Gerber nor Excellon.

    Attributes
    ----------
    source    : the path (or "<string>") that was being processed
    detection : the DetectionResult produced by the detector, when available
    reason    : human readable explanation
    """

    def __init__(self, source: str, detection=None, reason: str = None):
        self.source = str(source)
        self.detection = detection
        self.reason = reason or (getattr(detection, "reason", "") or "")

        detected = getattr(detection, "format", None) or "unknown"
        if detection is not None and getattr(detection, "confidence", None) is not None:
            confidence = f"{detection.confidence:.0%}"
        else:
            confidence = "n/a"

        details = f"detection={detected}, confidence {confidence}"
        if self.reason:
            details += f", {self.reason}"

        super().__init__(
            f"Unsupported file format for {self.source}: {details}. "
            "The input contains neither Gerber (e.g. %FS%, %MO%, %ADD%, M02*) nor "
            "Excellon (e.g. M48, METRIC/INCH, TnnC, M30) markers. "
            "Use format_hint (CLI: --format gerber|excellon) to force a parser, or "
            "allow_unknown (CLI: --allow-unknown) to get an empty result."
        )
