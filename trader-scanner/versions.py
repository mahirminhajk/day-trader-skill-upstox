"""Rule versions the backtest runs side by side on the same data.

A version that has been tested is never edited: add a new one instead, so old
and new can always be compared. The git tag strategy-v1 marks the code as it
was when v1 was first tested.
"""

# v1, the current morning routine. Every number is written out, so a later
# change of a default elsewhere does not change what v1 means.
V1_RULES = {"max_over": 1.0, "stop": "mid", "target_r": 2.0, "order": "volume"}

VERSIONS = (
    # name, entry times, rules, only when the Nifty is up, only shares stronger than the Nifty
    {"name": "v1", "times": ("09:45", "10:15", "11:00"), "rules": V1_RULES, "market": False, "strength": False},
    {"name": "v1+market", "times": ("10:15",), "rules": V1_RULES, "market": True, "strength": False},
    {"name": "v1+strength", "times": ("10:15",), "rules": V1_RULES, "market": False, "strength": True},
    {"name": "v2", "times": ("10:15",), "rules": V1_RULES, "market": True, "strength": True},
    # v3: a different entry. Wait for the breakout to come back to the range high and hold.
    {"name": "v3", "times": ("retest",), "rules": V1_RULES, "market": False, "strength": False,
     "retest": {"until": "13:00", "touch_pct": 0.1}},
    {"name": "v3+market", "times": ("retest",), "rules": V1_RULES, "market": True, "strength": False,
     "retest": {"until": "13:00", "touch_pct": 0.1}},
)
