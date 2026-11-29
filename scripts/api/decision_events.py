"""Read stored decision-support events one lane key at a time, each labelled with its model domain.

One query per lane key (never a query across keys), so a plant event and a security event can only meet in
this list, where each carries its own ``model_domain``.

Each event also carries ``decision``: ``level``, ``action`` and ``reason`` read here, once, from the stored alarm code
and description, so a screen does not have to cut them out of the text. The stored text is unchanged. Events stored
before 2026-11-24 end with ``predicted_attack_mechanism=...; classifier_score=...`` (always ``None``: no attack
classifier is bundled); newer ones do not. Both are read.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from scripts.api import lane_keys

EVENT_TYPE = "DSS_DECISION"
NOT_PARSED_FLAG = "SOME_EVENTS_NOT_PARSED"
_CODE = re.compile(r"DSS_(LEVEL_[123])")
# "DSS decision: LEVEL_2; action=APPROVAL_REQUIRED; reason=<text>; anomaly_score=None[; ...]". The reason ends at the first
# "; anomaly_score=", as it always did on the screen; the engine's reasons never contain that.
_TEXT = re.compile(r"DSS decision: (?P<level>LEVEL_[123]); action=(?P<action>.*?); reason=(?P<reason>.*?); anomaly_score=", re.DOTALL)


def structured_decision(alarm_code: Any, description: Any) -> Dict[str, Optional[str]]:
    """``level``, ``action`` and ``reason`` of a stored decision event; a field that cannot be read is None.

    The level comes from the alarm code when it is one of DSS_LEVEL_1..3, else from the text. If the two disagree the
    record is inconsistent and nothing is returned (all None) rather than a guess."""
    code = _CODE.fullmatch(alarm_code) if isinstance(alarm_code, str) else None
    text = _TEXT.match(description) if isinstance(description, str) else None
    level = code.group(1) if code else None
    if text is None:
        return {"level": level, "action": None, "reason": None}
    if level is not None and text["level"] != level:
        return {"level": None, "action": None, "reason": None}
    return {"level": level or text["level"], "action": text["action"], "reason": text["reason"]}


def decision_event_flags(events: List[Dict[str, Any]]) -> List[str]:
    """Quality flags for a list of events from ``recent_decision_events``."""
    return [NOT_PARSED_FLAG] if any(None in e["decision"].values() for e in events) else []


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
        events.extend({**row, "model_domain": key.domain, "decision": structured_decision(row.get("alarm_code"), row.get("description"))}
                      for row in rows)
    events.sort(key=lambda e: (e["timestamp"], e["event_id"]), reverse=True)
    return events[:limit]
