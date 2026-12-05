from dataclasses import dataclass
from typing import Optional, Union

# Conversion constants shared by the Gerber and Excellon pipelines.
INCH_TO_MM: float = 25.4
MM_TO_INCH: float = 1.0 / INCH_TO_MM


@dataclass
class Units:
    code: str   # "IN" o "MM"


def parse_units(value: str) -> Units:
    # value es: "MOIN*" oppure "MOMM*"
    body = value[2:-1]  # togli "MO" e "*"
    if body == "IN":
        return Units("IN")
    elif body == "MM":
        return Units("MM")
    else:
        raise ValueError(f"Units not supported: {body}")


def normalize_unit_code(value: Union[str, Units, None]) -> Optional[str]:
    """Normalizza un'unità in "IN" o "MM" (None se non specificata).

    Accetta sia la forma Gerber ("IN"/"MM") sia quella Excellon ("INCH"/"MM").
    """
    if value is None:
        return None
    if isinstance(value, Units):
        value = value.code
    code = str(value).strip().upper()
    if not code:
        return None
    if code in ("IN", "INCH", "INCHES"):
        return "IN"
    if code in ("MM", "MILLIMETER", "MILLIMETERS", "MILLIMETRE", "MILLIMETRES"):
        return "MM"
    raise ValueError(f"Units not supported: {value}")


def coerce_units(value: Union[str, Units, None]) -> Optional[Units]:
    """Converte un'unità testuale in Units, oppure None se non richiesta."""
    code = normalize_unit_code(value)
    if code is None:
        return None
    return Units(code)


def units_conversion_factor(
    source: Union[str, Units, None],
    target: Union[str, Units, None],
) -> float:
    """Fattore moltiplicativo per convertire da `source` a `target`.

    Ritorna 1.0 quando una delle due unità è assente o quando coincidono,
    così che il comportamento legacy (nessuna conversione) resti invariato.
    """
    src = normalize_unit_code(source)
    dst = normalize_unit_code(target)
    if src is None or dst is None or src == dst:
        return 1.0
    if src == "IN" and dst == "MM":
        return INCH_TO_MM
    if src == "MM" and dst == "IN":
        return MM_TO_INCH
    return 1.0
