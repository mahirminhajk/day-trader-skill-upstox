"""Load a script from a skill folder (the folder names have hyphens)."""

import importlib.util
import os
import sys

# tests never reach Upstox: no token, no env file, no requests
for _k in ("UPSTOX_ENV_FILE", "UPSTOX_ACCESS_TOKEN", "UPSTOX_ANALYTICS_TOKEN"):
    os.environ.pop(_k, None)
os.environ["UPSTOX_TOKEN_FILE"] = os.devnull

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ROOT, "tests", "fixtures")


def load(folder, name):
    path = os.path.join(ROOT, folder, name + ".py")
    spec = importlib.util.spec_from_file_location("trader_" + name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    up = sys.modules.get("upstox")
    if up:
        def offline(*a, **k):
            raise OSError("network is off in tests")
        up.http_get = offline
    if name in ("size", "check"):
        old = {"max_order_inr": 4000, "min_order_inr": 5, "max_loss_per_trade_inr": 50, "max_daily_loss_inr": 150,
               "no_entries_before": "09:45", "no_entries_after": "15:30", "flat_by": "15:55"}
        mod.DEFAULTS.update({k: v for k, v in old.items() if k in mod.DEFAULTS})
    if name == "check":
        mod.lookup_market = lambda orders: {}
        real = mod.check
        mod.check = lambda *a, **k: real(*a, **(k if len(a) > 8 else dict({"market": {}}, **k)))
    return mod
