"""Lane keys: the (source_id, equipment_id) each model domain of ``/decision`` is stored under.

Read-only. The mapping lives in ``config/lane_keys.json`` (override the path with ``AI_SCADA_LANE_KEYS``).
Rules, checked on load:

* every domain names one lane (``plant_signals``, ``outage_events`` or ``security``);
* no two domains share a ``source_id``, so a stored row can never belong to two lanes;
* a domain whose ``equipment_id`` is null is *not configured*: ``write_key`` returns None and the caller must
  store nothing. A decision is never stored under another lane's key as a fallback.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Dict, Optional, Tuple

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_ENV = "AI_SCADA_LANE_KEYS"
LANES = ("plant_signals", "outage_events", "security")
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class LaneKey:
    domain: str
    lane: str
    source_id: int
    equipment_id: Optional[int]

    @property
    def configured(self) -> bool:
        return self.equipment_id is not None


class LaneKeyNotConfigured(RuntimeError):
    """The domain exists but has no equipment id yet."""


def config_path() -> Path:
    base = os.environ.get(CONFIG_ENV)
    return Path(base) if base else PROJECT_ROOT / "config" / "lane_keys.json"


def _is_id(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def parse(content: dict) -> Tuple[LaneKey, ...]:
    """Validate a lane-keys document and return its keys. Raises ValueError on any broken rule."""
    domains = content.get("model_domains")
    if content.get("version") != 1 or not isinstance(domains, dict) or not domains:
        raise ValueError("lane keys: expected version 1 and a non-empty model_domains object")
    keys, sources = [], {}
    for name, spec in domains.items():
        if not isinstance(spec, dict) or spec.get("lane") not in LANES:
            raise ValueError(f"lane keys: {name}: lane must be one of {LANES}")
        if not _is_id(spec.get("source_id")):
            raise ValueError(f"lane keys: {name}: source_id must be a positive integer")
        equipment = spec.get("equipment_id")
        if equipment is not None and not _is_id(equipment):
            raise ValueError(f"lane keys: {name}: equipment_id must be a positive integer or null")
        if spec["source_id"] in sources:
            raise ValueError(f"lane keys: {name} and {sources[spec['source_id']]} share source_id {spec['source_id']}")
        sources[spec["source_id"]] = name
        keys.append(LaneKey(name, spec["lane"], spec["source_id"], equipment))
    return tuple(keys)


@lru_cache(maxsize=4)
def _load(path: str, mtime_ns: int, size: int) -> Tuple[LaneKey, ...]:
    with open(path, "r", encoding="utf-8") as handle:
        return parse(json.load(handle))


def load(path: Optional[Path] = None) -> Dict[str, LaneKey]:
    """All domains, keyed by name. Re-read when the file changes."""
    target = Path(path) if path else config_path()
    st = target.stat()
    return {k.domain: k for k in _load(str(target), st.st_mtime_ns, st.st_size)}


def key_for(domain: str, keys: Optional[Dict[str, LaneKey]] = None) -> LaneKey:
    """The configured key of a domain. KeyError for an unknown domain, LaneKeyNotConfigured if it has no equipment id."""
    key = (keys if keys is not None else load())[domain]
    if not key.configured:
        raise LaneKeyNotConfigured(f"{domain} has no equipment_id in config/lane_keys.json")
    return key


def write_key(domain: str) -> Optional[LaneKey]:
    """The key to store a decision of this domain under, or None (with a warning) if it is not configured yet."""
    try:
        return key_for(domain)
    except LaneKeyNotConfigured as error:
        log.warning("decision not stored: %s", error)
        return None


def lane_of(source_id: int, equipment_id: int, keys: Optional[Dict[str, LaneKey]] = None) -> Optional[str]:
    """The lane a stored (source_id, equipment_id) belongs to, or None if it is not a configured key."""
    for key in (keys if keys is not None else load()).values():
        if key.configured and (key.source_id, key.equipment_id) == (source_id, equipment_id):
            return key.lane
    return None
