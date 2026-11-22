"""Read stored decision-support events one lane key at a time, each labelled with its model domain.

One query per lane key (never a query across keys), so a plant event and a security event can only meet in
this list, where each carries its own ``model_domain``.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from scripts.api import lane_keys

EVENT_TYPE = "DSS_DECISION"


def recent_decision_events(storage: Any, model_domain: Optional[str] = None, limit: int = 20) -> List[Dict[str, Any]]:
    """Newest first. ``model_domain=None`` returns every configured domain; an unknown domain raises KeyError.
    A domain with no equipment id yet has nothing stored and is skipped."""
    keys = lane_keys.load()
    chosen = [keys[model_domain]] if model_domain is not None else list(keys.values())
    events: List[Dict[str, Any]] = []
    for key in chosen:
        if not key.configured:
            continue
        rows = storage.get_recent_alarms(source_id=key.source_id, equipment_id=key.equipment_id,
                                         event_type=EVENT_TYPE, limit=limit)
        events.extend({**row, "model_domain": key.domain} for row in rows)
    events.sort(key=lambda e: (e["timestamp"], e["event_id"]), reverse=True)
    return events[:limit]
