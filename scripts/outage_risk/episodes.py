"""Merge back-to-back outage messages into episodes.

ODS202 often reports one physical outage as several consecutive messages. An
episode chains messages of one unit whose gap is at most ``max_gap`` (default
24 h in the project's evaluation), and also merges overlapping messages.
"""

from __future__ import annotations

from typing import Tuple

import numpy as np


def merge_intervals(
    starts: np.ndarray, ends: np.ndarray, max_gap: int
) -> Tuple[np.ndarray, np.ndarray]:
    """Merge [start, end] intervals (int64 nanoseconds) whose gap <= max_gap.

    Returns (episode_starts, episode_ends), both sorted by start. A message
    that begins within ``max_gap`` after the running episode's end (or before
    it, i.e. overlapping) joins that episode; the episode end is the maximum
    end seen. Empty input gives empty arrays.
    """
    starts = np.asarray(starts, dtype=np.int64)
    ends = np.asarray(ends, dtype=np.int64)
    if starts.shape != ends.shape:
        raise ValueError("starts and ends must have the same shape")
    if starts.size == 0:
        return starts.copy(), ends.copy()

    order = np.argsort(starts, kind="stable")
    starts = starts[order]
    ends = ends[order]

    out_starts = []
    out_ends = []
    current_start = starts[0]
    current_end = ends[0]
    for begin, finish in zip(starts[1:], ends[1:]):
        if begin - current_end <= max_gap:
            if finish > current_end:
                current_end = finish
        else:
            out_starts.append(current_start)
            out_ends.append(current_end)
            current_start, current_end = begin, finish
    out_starts.append(current_start)
    out_ends.append(current_end)
    return (
        np.asarray(out_starts, dtype=np.int64),
        np.asarray(out_ends, dtype=np.int64),
    )
