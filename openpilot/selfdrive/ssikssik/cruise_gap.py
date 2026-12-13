"""Limits for the vehicle-supported gap-button cycle."""


def supported_gap_levels(value: int) -> int:
  return value if value in (3, 4) else 3


def next_gap_personality(current: int, levels: int) -> int:
  # Wrap at the largest supported gap, including an out-of-range saved personality.
  return current - 1 if 0 < current < levels else levels - 1
