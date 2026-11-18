"""Stable sea-state grouping for leakage-safe Tp experiments."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path


# Platform speed and camera trajectory are observation conditions. Wave direction
# is a property of the generated wave field and must remain in the grouping key:
# separate WIND_DIR runs are separate sea-state groups unless explicitly linked.
WAVE_GROUP_KEYS = (
    "SIM2WASS_TP",
    "SIM2WASS_WIND_SPEED",
    "SIM2WASS_WIND_DIR",
    "SIM2WASS_SPECTRUM_SIGMA",
    "SIM2WASS_WAVE_WEIGHT",
    "SIM2WASS_NORM_STRENGTH",
    "SIM2WASS_NORM_SCALE",
    "SIM2WASS_SEED",
)

_WAVE_RUN_RE = re.compile(
    r"^(?P<prefix>.+?)_tp(?P<tp>[^_]+)_w(?P<weight>[^_]+)_d(?P<direction>[^_]+)"
    r"_(?P<stamp>\d{8}_\d{6})(?:_(?P<suffix>[^_].*))?$"
)
_SPEED_RUN_RE = re.compile(
    r"^(?P<prefix>.+?)_speed(?P<speed>[^_]+)_(?P<stamp>\d{8}_\d{6})"
    r"(?:_(?P<suffix>[^_].*))?$"
)
_REFERENCE_RE = re.compile(r"reference sea state\s+(.+)$", re.IGNORECASE)


def stable_group_id(params: dict, name: str) -> str:
    """Return an explicit group or a deterministic hash of wave parameters.

    Speed and camera heading do not enter the key. Wave direction does.
    """
    explicit = str(params.get("SIM2WASS_GROUP_ID", "")).strip()
    if explicit:
        return explicit
    payload = {
        key: str(params[key])
        for key in WAVE_GROUP_KEYS
        if params.get(key) not in (None, "")
    }
    # Wind direction or speed alone is not enough to identify a wave field.
    # Requiring a wavelength/phase-defining key prevents legacy registry rows
    # from being merged into a few artificial groups.
    if not payload or not (
        params.get("SIM2WASS_TP") not in (None, "")
        or params.get("SIM2WASS_SEED") not in (None, "")
    ):
        return ""
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "wave_" + hashlib.sha1(raw).hexdigest()[:12]


def _group_from_run_name(name: str) -> str:
    match = _WAVE_RUN_RE.match(name)
    if match:
        fields = match.groupdict()
        suffix = f"_{fields['suffix']}" if fields["suffix"] else ""
        return (
            f"{fields['prefix']}_tp{fields['tp']}_w{fields['weight']}"
            f"_d{fields['direction']}_{fields['stamp']}{suffix}"
        )
    match = _SPEED_RUN_RE.match(name)
    if match:
        fields = match.groupdict()
        suffix = f"_{fields['suffix']}" if fields["suffix"] else ""
        return f"{fields['prefix']}_speed_{fields['stamp']}{suffix}"
    return ""


def infer_group_id(params: dict, labels: dict | None, name: str) -> str:
    """Resolve a leakage-safe group for both new and legacy runs.

    Resolution order:
      1. explicit params group;
      2. group written into truth/labels.json;
      3. wave/seed hash from params;
      4. conservative inference from the generated run-name convention.

    A speed-study label can point to its reference sea-state run. That reference
    is used instead of grouping an entire speed sweep as one wave field.
    """
    labels = labels or {}
    explicit = str(params.get("SIM2WASS_GROUP_ID", "")).strip()
    if explicit:
        return explicit
    label_group = str(labels.get("sea_state_group_id", "")).strip()
    if label_group:
        return label_group
    stable = stable_group_id(params, name)
    if stable:
        return stable

    source = str(labels.get("source", "")).strip()
    source_match = _REFERENCE_RE.search(source)
    if source_match:
        source_group = _group_from_run_name(Path(source_match.group(1).strip()).name)
        if source_group:
            return f"ref:{source_group}"

    return _group_from_run_name(name)
