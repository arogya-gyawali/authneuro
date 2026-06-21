"""Parser Service — extracts structural imaging metrics from CSV/JSON uploads."""

import csv
import io
import json
from typing import Any


class ParseError(ValueError):
    pass


def parse_metrics_file(filename: str, content: bytes) -> list[dict[str, Any]]:
    name = (filename or "").lower()
    if name.endswith(".json"):
        rows = _parse_json(content)
    elif name.endswith(".csv"):
        rows = _parse_csv(content)
    else:
        raise ParseError("Unsupported file type. Upload a .csv or .json file.")

    if not rows:
        raise ParseError("No structural findings were found in the uploaded file.")

    return [_normalize_row(row) for row in rows]


def _parse_json(content: bytes) -> list[dict]:
    try:
        data = json.loads(content.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise ParseError(f"Invalid JSON file: {exc}") from exc

    if isinstance(data, dict):
        data = data.get("structures") or data.get("rows") or data.get("findings") or [data]
    if not isinstance(data, list):
        raise ParseError("JSON input must be an object or a list of structure records.")
    return data


def _parse_csv(content: bytes) -> list[dict]:
    text = content.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ParseError("CSV file has no header row.")
    return [dict(row) for row in reader]


def _to_float(value, field: str, structure: str) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ParseError(f"Could not parse '{field}' for structure '{structure}' as a number.")


def _normalize_row(row: dict) -> dict[str, Any]:
    structure = (
        row.get("target_structure")
        or row.get("structure")
        or row.get("region")
        or row.get("roi")
    )
    if not structure:
        raise ParseError("Each row must include a 'target_structure' (or 'region'/'roi') name.")
    structure = str(structure).strip()

    thinning = _to_float(
        row.get("measured_cortical_thinning_mm", row.get("cortical_thinning_mm")),
        "cortical_thinning_mm",
        structure,
    )
    volume_loss = _to_float(
        row.get("structural_volume_loss_pct", row.get("volume_loss_pct")),
        "volume_loss_pct",
        structure,
    )

    if thinning is None:
        measured_thickness = _to_float(row.get("measured_thickness_mm"), "measured_thickness_mm", structure)
        normative_thickness = _to_float(row.get("normative_thickness_mm"), "normative_thickness_mm", structure)
        if measured_thickness is not None and normative_thickness is not None:
            thinning = round(normative_thickness - measured_thickness, 3)

    if volume_loss is None:
        measured_volume = _to_float(row.get("measured_volume_mm3"), "measured_volume_mm3", structure)
        normative_volume = _to_float(row.get("normative_volume_mm3"), "normative_volume_mm3", structure)
        if measured_volume is not None and normative_volume is not None and normative_volume > 0:
            volume_loss = round((normative_volume - measured_volume) / normative_volume * 100, 2)

    if thinning is None and volume_loss is None:
        raise ParseError(
            f"Structure '{structure}' has no usable metrics. Provide cortical thinning / volume loss "
            "directly, or raw thickness/volume measurements to derive them."
        )

    return {
        "target_structure": structure,
        "measured_cortical_thinning_mm": thinning,
        "structural_volume_loss_pct": volume_loss,
    }
