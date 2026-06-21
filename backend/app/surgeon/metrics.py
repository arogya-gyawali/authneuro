"""Structural-metrics derivation for the Surgeon's Console.

If `freesurfer_stats_path` resolves to a parseable CSV/JSON file (a
target_structure/region row with thinning/volume-loss columns, same shape
as the main AuthNeuro parser), its values are used. Otherwise a
deterministic synthetic measurement is derived from the subject/structure
pair so repeated requests for the same patient stay stable — there is no
real neuroimaging pipeline wired to this console.
"""

import csv
import hashlib
import io
import json
import os

CORTICAL_THINNING_THRESHOLD_MM = 1.5
VOLUME_LOSS_THRESHOLD_PCT = 10.0


def evaluate_threshold(thinning_mm: float | None, volume_loss_pct: float | None) -> bool:
    thinning_met = thinning_mm is not None and thinning_mm > CORTICAL_THINNING_THRESHOLD_MM
    volume_met = volume_loss_pct is not None and volume_loss_pct > VOLUME_LOSS_THRESHOLD_PCT
    return thinning_met or volume_met


def approval_likelihood_pct(thinning_mm: float | None, volume_loss_pct: float | None) -> int:
    thinning_ratio = (thinning_mm / CORTICAL_THINNING_THRESHOLD_MM) if thinning_mm else 0.0
    volume_ratio = (volume_loss_pct / VOLUME_LOSS_THRESHOLD_PCT) if volume_loss_pct else 0.0
    score = round(min(thinning_ratio, 2.0) * 25 + min(volume_ratio, 2.0) * 25)
    return max(5, min(score, 97))


def _load_from_file(path: str, target_structure: str) -> tuple[float | None, float | None] | None:
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, "rb") as fh:
            content = fh.read()
        if path.lower().endswith(".json"):
            data = json.loads(content.decode("utf-8"))
            if isinstance(data, dict):
                rows = data.get("structures") or data.get("rows") or data.get("findings") or [data]
            else:
                rows = data
        else:
            rows = list(csv.DictReader(io.StringIO(content.decode("utf-8-sig"))))

        target_lower = target_structure.strip().lower()
        for row in rows:
            name = str(row.get("target_structure") or row.get("structure") or row.get("region") or "").strip().lower()
            if name == target_lower:
                thinning = row.get("measured_cortical_thinning_mm", row.get("cortical_thinning_mm"))
                volume_loss = row.get("structural_volume_loss_pct", row.get("volume_loss_pct"))
                return (
                    float(thinning) if thinning not in (None, "") else None,
                    float(volume_loss) if volume_loss not in (None, "") else None,
                )
    except (OSError, ValueError, json.JSONDecodeError):
        return None
    return None


def _synthetic_values(subject_id: str, target_structure: str) -> tuple[float, float]:
    seed = int(hashlib.sha256(f"{subject_id}:{target_structure}".encode()).hexdigest(), 16)
    thinning = round(0.4 + (seed % 2000) / 1000, 2)
    volume_loss = round(1.0 + (seed // 2000 % 2500) / 100, 1)
    return thinning, volume_loss


def derive_metrics(subject_id: str, target_structure: str, freesurfer_stats_path: str | None) -> dict:
    loaded = _load_from_file(freesurfer_stats_path, target_structure) if freesurfer_stats_path else None
    if loaded and (loaded[0] is not None or loaded[1] is not None):
        thinning, volume_loss = loaded
    else:
        thinning, volume_loss = _synthetic_values(subject_id, target_structure)

    return {
        "target_structure": target_structure,
        "measured_cortical_thinning_mm": thinning,
        "structural_volume_loss_pct": volume_loss,
        "insurance_threshold_met": evaluate_threshold(thinning, volume_loss),
        "approval_likelihood_pct": approval_likelihood_pct(thinning, volume_loss),
    }
