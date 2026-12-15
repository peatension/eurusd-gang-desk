"""
TENSION CRT — single engine (no 3C, no desk_runner, no live_slim)

LIVE LOCK SV17 (2026-12-07)
  SV16 1H locks kept
  + 4H DP research (n≥12 +W 3/3):
    4H→15m DP TS / CISD — USD/JPY
    4H→30m DP PLAIN — EUR/USD + USD/JPY
    4H→30m DP TS — USD/JPY
Core: range + one-sided reclaim | TP1=50% | TP2=opposite | no BE
State: tension-crt/last_alert_state_crt.json
"""



import os
import json
import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import importlib
# published_setups optional
try:
    import published_setups
except ImportError:
    published_setups = None

import sys
from pathlib import Path
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
# Local infra only — no 3c_model / root fallback
try:
    import crt_infra as desk
except ImportError as e:
    raise SystemExit(
        f"FATAL: crt_infra.py missing next to crt_engine.py ({e}). "
        "Upload tension-crt/crt_infra.py."
    ) from e
# Force state files next to this engine
STATE_FILE = str(_HERE / "last_alert_state_crt.json")


# STATE_FILE set relative to engine dir after desk import
STATE_VERSION = 17  # SV16 + 4H DP research locks
MIN_RR = 1.5
OUTCOMES_ENGINE = "CRT_PLAIN"
REPORT_WINDOW_MIN = 12

PAIRS = desk.PAIRS

CORE_PAIRS = ["EUR/USD", "GBP/USD", "AUD/CHF", "XAU/USD", "USD/JPY"]

# ============================================================
# LIVE LOCK SV17 — tuple: (htf, ltf, entry_model, crt_type)
# SV16 1H locks kept + 4H DP from Colab (n≥12 +W 3/3)
# ============================================================
STREAMS = {
    # --- realized live (1H) ---
    "CRT 1H→15m DOUBLE_PURGE PLAIN": ("1h", "15min", "PLAIN", "DOUBLE_PURGE"),
    "CRT 1H→5m CLASSIC BRK": ("1h", "5min", "BRK", "CLASSIC"),
    # --- CRT library (1H) ---
    "CRT 1H→5m DOUBLE_PURGE CISD": ("1h", "5min", "CISD", "DOUBLE_PURGE"),
    "CRT 1H→5m DOUBLE_PURGE PLAIN": ("1h", "5min", "PLAIN", "DOUBLE_PURGE"),
    "CRT 1H→5m CLASSIC PLAIN": ("1h", "5min", "PLAIN", "CLASSIC"),
    "CRT 1H→15m CLASSIC PLAIN": ("1h", "15min", "PLAIN", "CLASSIC"),
    "CRT 1H→5m TWO_CANDLE PLAIN": ("1h", "5min", "PLAIN", "TWO_CANDLE"),
    "CRT 1H→15m TWO_CANDLE MSS": ("1h", "15min", "MSS", "TWO_CANDLE"),
    # --- TSQ large-n (EUR 1H→5m) ---
    "CRT 1H→5m TSQ PLAIN": ("1h", "5min", "PLAIN", "CLASSIC"),
    "CRT 1H→5m TSQ TS": ("1h", "5min", "TS", "CLASSIC"),
    # --- 4H DP research lock (2026-12-07 Colab n≥12 +W 3/3) ---
    "CRT 4H→15m DOUBLE_PURGE TS": ("4h", "15min", "TS", "DOUBLE_PURGE"),
    "CRT 4H→15m DOUBLE_PURGE CISD": ("4h", "15min", "CISD", "DOUBLE_PURGE"),
    "CRT 4H→30m DOUBLE_PURGE PLAIN": ("4h", "30min", "PLAIN", "DOUBLE_PURGE"),
    "CRT 4H→30m DOUBLE_PURGE TS": ("4h", "30min", "TS", "DOUBLE_PURGE"),
}

STREAM_PAIRS = {
    "CRT 1H→15m DOUBLE_PURGE PLAIN": ["EUR/USD", "GBP/USD", "AUD/CHF", "USD/JPY"],
    "CRT 1H→5m CLASSIC BRK": ["EUR/USD"],
    "CRT 1H→5m DOUBLE_PURGE CISD": ["GBP/USD", "AUD/CHF"],
    "CRT 1H→5m DOUBLE_PURGE PLAIN": ["GBP/USD"],
    "CRT 1H→5m CLASSIC PLAIN": ["XAU/USD", "GBP/USD"],
    "CRT 1H→15m CLASSIC PLAIN": ["XAU/USD"],
    "CRT 1H→5m TWO_CANDLE PLAIN": ["USD/JPY"],
    "CRT 1H→15m TWO_CANDLE MSS": ["AUD/CHF"],
    "CRT 1H→5m TSQ PLAIN": ["EUR/USD"],
    "CRT 1H→5m TSQ TS": ["EUR/USD"],
    # 4H
    "CRT 4H→15m DOUBLE_PURGE TS": ["USD/JPY"],
    "CRT 4H→15m DOUBLE_PURGE CISD": ["USD/JPY"],
    "CRT 4H→30m DOUBLE_PURGE PLAIN": ["EUR/USD", "USD/JPY"],
    "CRT 4H→30m DOUBLE_PURGE TS": ["USD/JPY"],
}



# ============================================================
# STATE
# ============================================================

def load_state():
    default = {
        "version": STATE_VERSION,
        "last_alert_keys": {},
        "pending": [],
        "weekly_report_id": None,
        "monthly_report_id": None,
        "yearly_report_id": None,
        "strategy_start": None,
    }
    if not os.path.exists(STATE_FILE):
        return default
    try:
        with open(STATE_FILE, "r") as f:
            state = json.load(f)
        if state.get("version") != STATE_VERSION:
            print("CRT plain state version bump — merge safe fields.")
            default["last_alert_keys"] = state.get("last_alert_keys", {})
            default["weekly_report_id"] = state.get("weekly_report_id")
            default["monthly_report_id"] = state.get("monthly_report_id")
            default["yearly_report_id"] = state.get("yearly_report_id")
            default["strategy_start"] = state.get("strategy_start")
            if isinstance(state.get("pending"), list):
                default["pending"] = state["pending"]
            return default
        for k, v in default.items():
            state.setdefault(k, v)
        return state
    except Exception as e:
        print("CRT plain state load error:", e)
        return default


def save_state(state):
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=2)
    os.replace(tmp, STATE_FILE)


# ============================================================
# TIME / SESSION
# ============================================================

def _as_utc(dt_like):
    ts = pd.Timestamp(dt_like)
    if ts.tzinfo is None:
        return ts.tz_localize("UTC")
    return ts.tz_convert("UTC")


def utc_now():
    return datetime.now(timezone.utc)


def wat_now():
    return utc_now() + timedelta(hours=1)


def format_signal_time(dt_like):
    """Naive feed times = UTC. Show WAT + UTC with emojis. Correct date per TZ."""
    try:
        ts = pd.Timestamp(dt_like)
        if ts.tzinfo is None:
            ts = ts.tz_localize("UTC")
        else:
            ts = ts.tz_convert("UTC")
        try:
            wat = ts.tz_convert("Africa/Lagos")
        except Exception:
            wat = ts + pd.Timedelta(hours=1)

        def ampm(x):
            return x.strftime("%I:%M %p").lstrip("0")

        return (
            f"🇳🇬 {ampm(wat)} WAT · 🌐 {ampm(ts)} UTC · "
            f"{wat.strftime('%d %b %Y')}"
        )
    except Exception:
        return str(dt_like)


def format_dual_times(setup_time, signal_time=None, signal_sent=None):
    """Chart times only — not Telegram delivery time.

    setup_time  = C2 (sweep) on HTF
    signal_time = LTF entry candle (when model confirmed / ignited)
    """
    setup = setup_time or signal_time
    signal = signal_time or setup_time
    return (
        f"🕯 Setup candle (C2): <b>{format_signal_time(setup)}</b>\n"
        f"📡 Signal time: <b>{format_signal_time(signal)}</b>"
    )


def forex_session(dt_like):
    """UTC hour buckets. London opens at 06:00 UTC (= 07:00 WAT) so
    07:30 WAT scans are not Asia-blocked. NY ends 21:00 UTC (= 22:00 WAT)."""
    try:
        h = int(_as_utc(dt_like).hour)
    except Exception:
        return "Unknown"
    # Asia: 00:00–05:59 UTC  (01:00–06:59 WAT)
    if 0 <= h < 6:
        return "Asia"
    # London: 06:00–11:59 UTC (07:00–12:59 WAT) — covers 07:30 WAT start
    if 6 <= h < 12:
        return "London"
    if 12 <= h < 16:
        return "London/NY Overlap"
    # New York: 16:00–20:59 UTC (17:00–21:59 WAT)
    if 16 <= h < 21:
        return "New York"
    return "Off-hours"


def is_weekend_utc(now=None):
    now = now or utc_now()
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.weekday() >= 5


def is_weekday_bar(dt_like):
    """Mon–Fri only — used so weekend jobs don't fire verdicts on Sat/Sun bars."""
    try:
        ts = pd.Timestamp(dt_like)
        if ts.tzinfo is not None:
            ts = ts.tz_convert("UTC").tz_localize(None)
        return int(ts.weekday()) < 5
    except Exception:
        return True


# W41 live week: Asia n=15 net=-10.02R — block new Asia only
# Off-hours kept (user request) — still allowed for new signals
BLOCK_ASIA_SESSION = True
BLOCK_OFF_HOURS = False


# --- Signal hygiene (anti-noise) ---
ENTRY_DEDUP_PIPS = 5  # same entry zone across models/streams (FX); gold uses same count

ENTRY_PENDING_MAX_HOURS = 36  # drop weekend limits that never filled


def _pending_expired(trade, now=None):
    """True if ENTRY_PENDING is too old to keep blocking the pair."""
    if trade.get("status") != "ENTRY_PENDING":
        return False
    now = now or utc_now()
    for key in ("signal_sent", "candle_time", "c2_time"):
        raw = trade.get(key)
        if not raw:
            continue
        try:
            ts = pd.Timestamp(raw)
            if ts.tzinfo is not None:
                ts = ts.tz_convert("UTC").tz_localize(None)
            n = pd.Timestamp(now)
            if n.tzinfo is not None:
                n = n.tz_convert("UTC").tz_localize(None)
            age_h = (n - ts).total_seconds() / 3600.0
            if age_h >= ENTRY_PENDING_MAX_HOURS:
                return True
        except Exception:
            continue
    return False


def _entry_touched_since(ltf, trade):
    """True if any bar since signal traded through entry (not only the last bar)."""
    try:
        entry = float(trade["entry"])
        direction = int(trade["direction"])
        anchor = trade.get("signal_sent") or trade.get("candle_time")
        ts = pd.Timestamp(anchor)
        if ts.tzinfo is not None:
            ts = ts.tz_convert("UTC").tz_localize(None)
        dts = pd.to_datetime(ltf["datetime"])
        if getattr(dts.dt, "tz", None) is not None:
            dts = dts.dt.tz_convert("UTC").dt.tz_localize(None)
        window = ltf[dts.values >= np.datetime64(ts)]
        if window.empty:
            window = ltf.tail(50)
        highs = window["high"].astype(float)
        lows = window["low"].astype(float)
        if direction == 1:
            return bool((lows <= entry).any())
        return bool((highs >= entry).any())
    except Exception:
        return False


# Prop-firm SL buffer (Exness / NairaTrader style) — display only; risk R still uses structure SL
PROP_SPREAD_BUFFER_PIPS = {
    "default": 3.0,
    "XAU/USD": 30.0,
    "EUR/JPY": 4.0,
    "USD/JPY": 4.0,
    "GBP/JPY": 5.0,
}


def prop_spread_buffer_pips(pair):
    return float(PROP_SPREAD_BUFFER_PIPS.get(pair, PROP_SPREAD_BUFFER_PIPS["default"]))


def prop_stop_price(direction, stop, pair, pip):
    """Widen structure SL by buffer for live prop entry. BUY: lower SL; SELL: higher SL."""
    buf = prop_spread_buffer_pips(pair) * float(pip)
    d = int(direction)
    st = float(stop)
    if d == 1:
        return st - buf
    return st + buf



def stream_family(stream_label):
    """Group streams by HTF anchor so 1H→15m and 1H→5m compete."""
    s = (stream_label or "").upper().replace(" ", "")
    if "MN→" in s or "1MONTH" in s or s.startswith("CRT MN"):
        return "MN"
    if "W→" in s or "1WEEK" in s or "CRT W" in s:
        return "W"
    if "30MIN" in s or "30M" in s:
        return "30MIN"
    if "4H" in s and "D→" not in s:
        return "4H"
    if "1H" in s and "D→" not in s:
        return "1H"
    if "D→" in s or s.startswith("CRTD") or "1DAY" in s:
        return "D"
    return "OTHER"


def entries_same_zone(e1, e2, pip, tol_pips=ENTRY_DEDUP_PIPS):
    try:
        return abs(float(e1) - float(e2)) <= float(tol_pips) * float(pip)
    except Exception:
        return False


def entry_identity(entry, pip):
    """Stable entry identity at 0.1 pip resolution; avoids coarse bucket edge collisions."""
    try:
        unit = abs(float(pip)) * 0.1
        if unit <= 0:
            return "unknown"
        return str(int(round(float(entry) / unit)))
    except Exception:
        return "unknown"


def same_entry_identity(e1, e2, pip):
    """True only when two prices represent the same entry to 0.1 pip precision."""
    a = entry_identity(e1, pip)
    return a != "unknown" and a == entry_identity(e2, pip)



def _floor_c2(c2_time):
    """Normalize C2 timestamp to minute precision UTC string."""
    try:
        ct = pd.Timestamp(c2_time)
        if ct.tzinfo is not None:
            ct = ct.tz_convert("UTC").tz_localize(None)
        return ct.strftime("%Y-%m-%d %H:%M")
    except Exception:
        s = str(c2_time or "").replace("T", " ").replace("Z", "")
        return s[:16]


def make_setup_uid(pair, direction, c2_time, crh=None, crl=None):
    """
    Stable id for one C1/C2 setup (pair + direction + C2 minute + C1 range).
    Used for pending ownership / cross-checks — not the sole Telegram fire lock.
    """
    c2 = _floor_c2(c2_time)
    try:
        crh_s = f"{float(crh):.5f}" if crh is not None else "?"
        crl_s = f"{float(crl):.5f}" if crl is not None else "?"
    except Exception:
        crh_s, crl_s = "?", "?"
    return f"{pair}|{int(direction)}|{c2}|{crh_s}|{crl_s}"


def make_fire_lock(stream_label, pair, direction, c2_time, entry_model, entry=None, pip=None):
    """
    Permanent per-stream lock scoped to the actual entry price.
    Distinct entries on the same pair/C2 are allowed to fire independently.
    """
    c2 = _floor_c2(c2_time)
    model = str(entry_model or "PLAIN").upper()
    zone = entry_identity(entry, pip) if entry is not None and pip is not None else "unknown"
    return f"fired:{stream_label}|{pair}|{int(direction or 0)}|{c2}|{model}|entry:{zone}"


def pending_owns_setup(state, pair, direction, suid, crh, crl, entry, pip):
    """True only when an open trade already owns this exact entry identity."""
    open_st = (None, "ACTIVE", "TP1_HIT", "ENTRY_PENDING", "LATE")
    for t in state.get("pending") or []:
        if t.get("pair") != pair or t.get("status") not in open_st:
            continue
        if int(t.get("direction") or 0) != int(direction or 0):
            continue
        if same_entry_identity(entry, t.get("entry"), pip):
            return True
    return False


def signal_blocked(state, sig, pip):
    """Keep the existing opposite-direction safety guard; entry dedup is handled separately."""
    pair = sig.get("pair")
    direction = int(sig.get("direction") or 0)
    open_st = (None, "ACTIVE", "TP1_HIT", "ENTRY_PENDING", "LATE")
    for t in state.get("pending") or []:
        if t.get("pair") != pair or t.get("status") not in open_st:
            continue
        t_dir = int(t.get("direction") or 0)
        t_stream = str(t.get("stream") or "")
        # Do not block a distinct entry just because it is near an existing entry.
        if t_dir and direction and t_dir != direction:
            return f"bias conflict with open {t_stream}"
    return None





def _ltf_max_age_min(ltf_name):
    """Wall-clock cap after tail-bar check. Wider window (user 2026-12-15).
    Entry must ALSO sit on last 4 closed LTF bars (_bar_in_ltf_tail).
    """
    limits = {
        "1min": 8,
        "5min": 20,    # user: 20m (was 12)
        "15min": 30,   # user: 30m (was 22)
        "30min": 50,   # user: 50m (was 40)
        "1h": 120,
        "4h": 240,
        "1day": 900,
        "1week": 5000,
    }
    key = str(ltf_name).lower().replace(" ", "")
    aliases = {
        "5m": "5min", "15m": "15min", "30m": "30min",
        "60min": "1h", "1hour": "1h", "4hour": "4h",
    }
    key = aliases.get(key, key)
    return float(limits.get(key, 22))


def entry_is_fresh(candle_time, ltf_name, now=None):
    """Wall-clock freshness. Used together with _bar_in_ltf_tail."""
    now = now or utc_now()
    try:
        ct = pd.Timestamp(candle_time)
        if ct.tzinfo is None:
            ct = ct.tz_localize("UTC")
        else:
            ct = ct.tz_convert("UTC")
        now_ts = pd.Timestamp(now)
        if now_ts.tzinfo is None:
            now_ts = now_ts.tz_localize("UTC")
        else:
            now_ts = now_ts.tz_convert("UTC")
        age_min = (now_ts - ct).total_seconds() / 60.0
    except Exception:
        return False, 9999.0
    max_age = _ltf_max_age_min(ltf_name)
    return age_min <= max_age, age_min


def drop_forming_bar(df):
    """API includes the live unfinished candle — never use it for entry."""
    if df is None or len(df) < 3:
        return df
    return df.iloc[:-1].copy()


def in_wat_send_window(hour, minute, width_min=REPORT_WINDOW_MIN):
    w = wat_now()
    target = w.replace(hour=hour, minute=minute, second=0, microsecond=0)
    delta = (w - target).total_seconds()
    return 0 <= delta < width_min * 60


# ============================================================
# CRT STRATEGY
# ============================================================

def _one_sided_reclaim(bar, crh, crl):
    """One-sided sweep + close back inside. Both-side sweeps invalid."""
    hi, lo, cl = float(bar["high"]), float(bar["low"]), float(bar["close"])
    inside = crl < cl < crh
    if not inside:
        return None, None
    low_s, high_s = lo < crl, hi > crh
    if low_s and not high_s:
        return 1, lo
    if high_s and not low_s:
        return -1, hi
    return None, None


def _pack_setup(d, crh, crl, extreme, c2_time, ctype):
    return {
        "crh": float(crh), "crl": float(crl), "mid": 0.5 * (float(crh) + float(crl)),
        "extreme": float(extreme), "direction": int(d),
        "c2_time": str(c2_time), "crt_type": ctype,
    }


def find_setup_classic(htf, pip):
    """Classic: C1 range, C2 one-sided sweep + close inside (latest closed only)."""
    if htf is None or len(htf) < 5:
        return None
    c2, c1 = htf.iloc[-1], htf.iloc[-2]
    crh, crl = float(c1["high"]), float(c1["low"])
    if crh - crl < 5 * pip:
        return None
    d, ext = _one_sided_reclaim(c2, crh, crl)
    if d is None:
        return None
    return _pack_setup(d, crh, crl, ext, c2["datetime"], "CLASSIC")


def find_setup_two_candle(htf, pip):
    """Two consecutive closed candles form range; next bar reclaim."""
    if htf is None or len(htf) < 6:
        return None
    a, b, c = htf.iloc[-3], htf.iloc[-2], htf.iloc[-1]
    crh = max(float(a["high"]), float(b["high"]))
    crl = min(float(a["low"]), float(b["low"]))
    if crh - crl < 5 * pip:
        return None
    d, ext = _one_sided_reclaim(c, crh, crl)
    if d is None:
        return None
    return _pack_setup(d, crh, crl, ext, c["datetime"], "TWO_CANDLE")


def find_setup_double_purge(htf, pip, max_gap=4):
    """C1 range; both sides purged within max_gap; close back inside."""
    if htf is None or len(htf) < 8:
        return None
    n = len(htf)
    # scan recent window for latest valid double-purge ending at last closed bar
    for i in range(max(0, n - 12), n - 2):
        c1 = htf.iloc[i]
        crh, crl = float(c1["high"]), float(c1["low"])
        if crh - crl < 5 * pip:
            continue
        mid = 0.5 * (crh + crl)
        saw_h = saw_l = False
        second_i = None
        for j in range(i + 1, min(i + 1 + max_gap, n)):
            bar = htf.iloc[j]
            if float(bar["high"]) > crh:
                saw_h = True
            if float(bar["low"]) < crl:
                saw_l = True
            if saw_h and saw_l:
                second_i = j
                break
        if second_i is None:
            continue
        valid_i = None
        for k in (second_i, second_i + 1):
            if k >= n:
                break
            cl = float(htf.iloc[k]["close"])
            if crl < cl < crh:
                valid_i = k
                break
        if valid_i is None or valid_i != n - 1:
            continue  # only fire on latest closed confirmation
        last = htf.iloc[second_i]
        last_h = float(last["high"]) > crh
        last_l = float(last["low"]) < crl
        if last_l and not last_h:
            d, ext = 1, float(last["low"])
        elif last_h and not last_l:
            d, ext = -1, float(last["high"])
        else:
            cl = float(htf.iloc[valid_i]["close"])
            d = 1 if cl >= mid else -1
            ext = crl if d == 1 else crh
        return _pack_setup(d, crh, crl, ext, htf.iloc[valid_i]["datetime"], "DOUBLE_PURGE")
    return None


def find_setup_inside_bar(htf, pip):
    """Mother + ≥1 inside; then one-sided sweep of mother on latest closed."""
    if htf is None or len(htf) < 7:
        return None
    n = len(htf)
    for i in range(max(0, n - 10), n - 2):
        mother = htf.iloc[i]
        crh, crl = float(mother["high"]), float(mother["low"])
        if crh - crl < 5 * pip:
            continue
        inside_count, j = 0, i + 1
        while j < n:
            bar = htf.iloc[j]
            if float(bar["high"]) <= crh and float(bar["low"]) >= crl:
                inside_count += 1
                j += 1
            else:
                break
        if inside_count < 1 or j >= n:
            continue
        if j != n - 1:
            continue
        sweep = htf.iloc[j]
        d, ext = _one_sided_reclaim(sweep, crh, crl)
        if d is None:
            continue
        return _pack_setup(d, crh, crl, ext, sweep["datetime"], "INSIDE_BAR")
    return None


def _bos_trend_live(htf, i, lookback=20):
    if i < 5:
        return 0
    start = max(0, i - lookback)
    seg = htf.iloc[start:i]
    if len(seg) < 5:
        return 0
    hh = hl = None
    for k in range(2, len(seg) - 2):
        h, l = float(seg.iloc[k]["high"]), float(seg.iloc[k]["low"])
        if h > float(seg.iloc[k - 1]["high"]) and h > float(seg.iloc[k + 1]["high"]):
            hh = h
        if l < float(seg.iloc[k - 1]["low"]) and l < float(seg.iloc[k + 1]["low"]):
            hl = l
    c = float(htf.iloc[i]["close"])
    if hh is not None and c > hh:
        return 1
    if hl is not None and c < hl:
        return -1
    slope = float(seg["close"].iloc[-1]) - float(seg["close"].iloc[0])
    if slope > 0:
        return 1
    if slope < 0:
        return -1
    return 0


def find_setup_continuation(htf, pip):
    """Classic reclaim aligned with trend (continuation only)."""
    if htf is None or len(htf) < 10:
        return None
    i = len(htf) - 2  # C1 index
    trend = _bos_trend_live(htf, i)
    if trend == 0:
        return None
    c1, c2 = htf.iloc[i], htf.iloc[i + 1]
    crh, crl = float(c1["high"]), float(c1["low"])
    if crh - crl < 5 * pip:
        return None
    d, ext = _one_sided_reclaim(c2, crh, crl)
    if d is None or d != trend:
        return None
    return _pack_setup(d, crh, crl, ext, c2["datetime"], "CONTINUATION")


def find_setup(htf, pip, ctype="CLASSIC"):
    """Dispatch by CRT type (latest closed structure only)."""
    ctype = (ctype or "CLASSIC").upper()
    if ctype == "TWO_CANDLE":
        return find_setup_two_candle(htf, pip)
    if ctype == "DOUBLE_PURGE":
        return find_setup_double_purge(htf, pip)
    if ctype == "INSIDE_BAR":
        return find_setup_inside_bar(htf, pip)
    if ctype == "CONTINUATION":
        return find_setup_continuation(htf, pip)
    return find_setup_classic(htf, pip)



def _bar_in_ltf_tail(ltf, bar, max_bars=4):
    """Live only: entry must be among last max_bars closed LTF bars.
    Blocks rediscovering very old first-match after C2 (tail=4 bars, ages 20/30/50).
    """
    if ltf is None or bar is None or len(ltf) < 1:
        return False
    try:
        raw = bar["datetime"] if hasattr(bar, "__getitem__") else None
        bt = pd.Timestamp(raw)
        if getattr(bt, "tzinfo", None) is not None:
            bt = bt.tz_convert("UTC").tz_localize(None)
        else:
            try:
                bt = bt.tz_localize(None)
            except Exception:
                pass
        tail = ltf.tail(int(max_bars))
        for _, r in tail.iterrows():
            rt = pd.Timestamp(r["datetime"])
            if getattr(rt, "tzinfo", None) is not None:
                rt = rt.tz_convert("UTC").tz_localize(None)
            else:
                try:
                    rt = rt.tz_localize(None)
                except Exception:
                    pass
            if rt == bt or str(rt)[:16] == str(bt)[:16]:
                return True
    except Exception:
        return False
    return False


def _ltf_after(ltf, setup, n=24):
    if ltf is None or len(ltf) < 8:
        return None
    c2_time = pd.Timestamp(setup["c2_time"])
    after = ltf[ltf["datetime"] > c2_time]
    if after.empty:
        return None
    return after.tail(n).reset_index(drop=True)


def ltf_entry_plain(ltf, setup):
    """First LTF close back inside C1 after valid C2 (first match, not last)."""
    w = _ltf_after(ltf, setup, 16)
    if w is None or w.empty:
        return None
    crh, crl = setup["crh"], setup["crl"]
    for _, row in w.iterrows():
        if crl < float(row["close"]) < crh:
            return row
    return None


def ltf_entry_ts(ltf, setup, pip):
    """Turtle Soup: wick beyond extreme then reject close back."""
    w = _ltf_after(ltf, setup, 20)
    if w is None or len(w) < 2:
        return None
    d, ext = setup["direction"], setup["extreme"]
    for i in range(1, len(w)):
        prev, row = w.iloc[i - 1], w.iloc[i]
        if d == 1 and float(prev["low"]) <= ext + pip and float(row["close"]) > float(row["open"]) and float(row["close"]) > setup["crl"]:
            return row
        if d == -1 and float(prev["high"]) >= ext - pip and float(row["close"]) < float(row["open"]) and float(row["close"]) < setup["crh"]:
            return row
    return None


def ltf_entry_model1(ltf, setup, pip):
    """True Model #1: purge beyond extreme then next candle engulfs (research lock)."""
    w = _ltf_after(ltf, setup, 36)
    if w is None or len(w) < 3:
        return None
    d, ext = setup["direction"], float(setup["extreme"])
    for i in range(len(w) - 1):
        pur, eng = w.iloc[i], w.iloc[i + 1]
        ph, pl = float(pur["high"]), float(pur["low"])
        po, pc = float(pur["open"]), float(pur["close"])
        ec = float(eng["close"])
        if d == 1:
            if pl <= ext + pip and pc <= po and ec > ph and ec > setup["crl"]:
                return eng
        else:
            if ph >= ext - pip and pc >= po and ec < pl and ec < setup["crh"]:
                return eng
    return None


def _ts_index(w, setup, pip):
    """Return index of first TS bar in window, or None."""
    d, ext = setup["direction"], float(setup["extreme"])
    for i in range(len(w)):
        row = w.iloc[i]
        h, l, c = float(row["high"]), float(row["low"]), float(row["close"])
        if d == 1 and l <= ext + pip and setup["crl"] < c < setup["crh"]:
            return i
        if d == -1 and h >= ext - pip and setup["crl"] < c < setup["crh"]:
            return i
    return None


def ltf_entry_ts_m1(ltf, setup, pip):
    """TS then true Model-1 (purge→engulf) — AUD/CHF 1H→5m thin lock."""
    w = _ltf_after(ltf, setup, 48)
    if w is None or len(w) < 4:
        return None
    ts_i = _ts_index(w, setup, pip)
    if ts_i is None:
        return None
    d, ext = setup["direction"], float(setup["extreme"])
    for i in range(ts_i, len(w) - 1):
        pur, eng = w.iloc[i], w.iloc[i + 1]
        ph, pl = float(pur["high"]), float(pur["low"])
        po, pc = float(pur["open"]), float(pur["close"])
        ec = float(eng["close"])
        if d == 1:
            if pl <= ext + pip and pc <= po and ec > ph and ec > setup["crl"]:
                return eng
        else:
            if ph >= ext - pip and pc >= po and ec < pl and ec < setup["crh"]:
                return eng
    return None


def ltf_entry_ts_m1_brk(ltf, setup, pip):
    """TS → M1 → BRK (body beyond TS→M1 swing) — AUD/CHF thin locks only."""
    w = _ltf_after(ltf, setup, 60)
    if w is None or len(w) < 6:
        return None
    ts_i = _ts_index(w, setup, pip)
    if ts_i is None:
        return None
    d, ext = setup["direction"], float(setup["extreme"])
    m1_i = None
    for i in range(ts_i, len(w) - 1):
        pur, eng = w.iloc[i], w.iloc[i + 1]
        ph, pl = float(pur["high"]), float(pur["low"])
        po, pc = float(pur["open"]), float(pur["close"])
        ec = float(eng["close"])
        if d == 1 and pl <= ext + pip and pc <= po and ec > ph:
            m1_i = i + 1
            break
        if d == -1 and ph >= ext - pip and pc >= po and ec < pl:
            m1_i = i + 1
            break
    if m1_i is None:
        return None
    seg = w.iloc[ts_i : m1_i + 1]
    swing = float(seg["high"].max()) if d == 1 else float(seg["low"].min())
    for i in range(m1_i + 1, len(w)):
        row = w.iloc[i]
        c = float(row["close"])
        if d == 1 and c > swing:
            return row
        if d == -1 and c < swing:
            return row
    return None


def ltf_entry_ote(ltf, setup, pip):
    """OTE proxy: after TS impulse, retrace 61.8–79% then continuation close.
    Thin lock: XAU 1H→15m only (research 3/3, n=13)."""
    w = _ltf_after(ltf, setup, 48)
    if w is None or len(w) < 8:
        return None
    ts_i = _ts_index(w, setup, pip)
    if ts_i is None:
        return None
    d = setup["direction"]
    # Impulse leg: TS extreme → short expansion high/low
    if d == 1:
        ts_px = float(w.iloc[ts_i]["low"])
        exp_i = ts_i
        exp_px = ts_px
        for i in range(ts_i + 1, min(ts_i + 12, len(w))):
            h = float(w.iloc[i]["high"])
            if h > exp_px:
                exp_px, exp_i = h, i
        impulse = exp_px - ts_px
        if impulse <= 0:
            return None
        for i in range(exp_i + 1, len(w)):
            row = w.iloc[i]
            l, c = float(row["low"]), float(row["close"])
            retr = (exp_px - l) / impulse
            if 0.618 <= retr <= 0.84 and c > float(row["open"]) and c > setup["crl"]:
                return row
    else:
        ts_px = float(w.iloc[ts_i]["high"])
        exp_i = ts_i
        exp_px = ts_px
        for i in range(ts_i + 1, min(ts_i + 12, len(w))):
            lo = float(w.iloc[i]["low"])
            if lo < exp_px:
                exp_px, exp_i = lo, i
        impulse = ts_px - exp_px
        if impulse <= 0:
            return None
        for i in range(exp_i + 1, len(w)):
            row = w.iloc[i]
            h, c = float(row["high"]), float(row["close"])
            retr = (h - exp_px) / impulse
            if 0.618 <= retr <= 0.84 and c < float(row["open"]) and c < setup["crh"]:
                return row
    return None


# MSS / CISD / FVG kept callable but not in live STREAMS (3/3 lock)
def ltf_entry_mss(ltf, setup, pip):
    w = _ltf_after(ltf, setup, 30)
    if w is None or len(w) < 8:
        return None
    d = setup["direction"]
    for i in range(5, len(w)):
        look, row = w.iloc[i - 5 : i], w.iloc[i]
        c = float(row["close"])
        if d == 1 and c > float(look["high"].max()) and c > setup["crl"]:
            return row
        if d == -1 and c < float(look["low"].min()) and c < setup["crh"]:
            return row
    return None


def ltf_entry_cisd(ltf, setup, pip):
    w = _ltf_after(ltf, setup, 24)
    if w is None or len(w) < 6:
        return None
    d = setup["direction"]
    for i in range(2, len(w)):
        leg = w.iloc[max(0, i - 4) : i]
        row = w.iloc[i]
        if d == 1:
            bears = leg[leg["close"] < leg["open"]]
            if bears.empty:
                continue
            if float(row["close"]) > float(bears.iloc[-1]["open"]) and float(row["close"]) > setup["crl"]:
                return row
        else:
            bulls = leg[leg["close"] > leg["open"]]
            if bulls.empty:
                continue
            if float(row["close"]) < float(bulls.iloc[-1]["open"]) and float(row["close"]) < setup["crh"]:
                return row
    return None



def ltf_entry_brk(ltf, setup, pip):
    """Standalone BRK: after C2, take early LTF swing then body close beyond it.
    Matches research BRK filter (not full TS→M1→BRK chain)."""
    w = _ltf_after(ltf, setup, 48)
    if w is None or len(w) < 5:
        return None
    d = setup["direction"]
    crh, crl = float(setup["crh"]), float(setup["crl"])
    # anchor window for swing (first few bars inside range preferred)
    end_sw = min(6, len(w) - 1)
    if end_sw < 2:
        return None
    seg = w.iloc[: end_sw + 1]
    swing = float(seg["high"].max()) if d == 1 else float(seg["low"].min())
    for i in range(end_sw + 1, len(w)):
        row = w.iloc[i]
        c = float(row["close"])
        if d == 1 and c > swing and c > crl:
            return row
        if d == -1 and c < swing and c < crh:
            return row
    return None


def _ocl_ok(setup, htf, pip, entry_px=None):
    """OCL filter: sweep extreme or entry near C1 open/close shelf."""
    if htf is None or len(htf) < 3:
        return True
    t = setup.get("c2_time")
    try:
        import pandas as pd
        ts = pd.Timestamp(t)
        before = htf[htf["datetime"] < ts]
        if before.empty:
            return True
        c1 = before.iloc[-1]
        o, c = float(c1["open"]), float(c1["close"])
    except Exception:
        return True
    tol = max(12 * pip, 0.12 * max(float(setup.get("range") or 0), pip))
    ext = float(setup["extreme"])
    pts = [ext]
    if entry_px is not None:
        pts.append(float(entry_px))
    for px in pts:
        if abs(px - o) <= tol or abs(px - c) <= tol:
            return True
    return False


ENTRY_FN = {
    "BRK": ltf_entry_brk,
    "PLAIN": lambda ltf, setup, pip: ltf_entry_plain(ltf, setup),
    "TS": ltf_entry_ts,
    "MODEL1": ltf_entry_model1,
    "TS_M1": ltf_entry_ts_m1,
    "TS_M1_BRK": ltf_entry_ts_m1_brk,
    "OTE": ltf_entry_ote,
    "MSS": ltf_entry_mss,
    "CISD": ltf_entry_cisd,
}


def _clip_ltf_for_tail_entry(ltf, setup, max_bars=4):
    """Keep full history up to C2 + only the last max_bars closed LTF bars after C2.

    Used when the global first-match entry aged out of the live tail. Re-running the
    SAME entry function on this clip preserves model conditions; search space is only
    the still-fresh bars (execution recovery, not a strategy change).
    """
    if ltf is None or setup is None or len(ltf) < 2:
        return None
    try:
        c2 = pd.Timestamp(setup["c2_time"])
        if getattr(c2, "tzinfo", None) is not None:
            c2 = c2.tz_convert("UTC").tz_localize(None)
        dts = pd.to_datetime(ltf["datetime"])
        if getattr(dts.dt, "tz", None) is not None:
            dts = dts.dt.tz_convert("UTC").dt.tz_localize(None)
        before = ltf.loc[dts <= c2]
        after = ltf.loc[dts > c2]
        if after.empty:
            return None
        tail_n = min(int(max_bars), len(after))
        after_tail = after.tail(tail_n)
        out = pd.concat([before, after_tail], ignore_index=True)
        return out if len(out) >= 2 else None
    except Exception:
        return None


def analyze(stream_label, htf_name, ltf_name, entry_model, htf, ltf, pair, pip, ctype="CLASSIC"):
    setup = find_setup(htf, pip, ctype=ctype)
    if setup is None:
        return None
    fn = ENTRY_FN.get(entry_model, ENTRY_FN["PLAIN"])
    bar = fn(ltf, setup, pip)
    if bar is None:
        return None
    # LIVE: confirmation must sit on the latest LTF bars (anti-stale first-match).
    # If the global first match aged out, re-run the SAME entry model on a clip that
    # only exposes post-C2 bars still inside the live tail — conditions unchanged.
    if not _bar_in_ltf_tail(ltf, bar, max_bars=4):
        ltf_clip = _clip_ltf_for_tail_entry(ltf, setup, max_bars=4)
        if ltf_clip is None:
            return None
        bar = fn(ltf_clip, setup, pip)
        if bar is None or not _bar_in_ltf_tail(ltf, bar, max_bars=4):
            return None

    atr = float(bar["atr"]) if "atr" in bar and not pd.isna(bar.get("atr", np.nan)) else 0
    buf = max(1.5 * pip, 0.25 * atr if atr > 0 else 1.5 * pip)
    direction = setup["direction"]
    if direction == 1:
        entry = setup["crl"]
        stop = setup["extreme"] - buf
        tp1, tp2 = setup["mid"], setup["crh"]
    else:
        entry = setup["crh"]
        stop = setup["extreme"] + buf
        tp1, tp2 = setup["mid"], setup["crl"]

    risk = abs(entry - stop)
    if risk <= 0:
        return None
    rr1 = abs(tp1 - entry) / risk
    rr2 = abs(tp2 - entry) / risk
    if rr1 < MIN_RR:
        return None

    candle_time = str(bar["datetime"])
    return {
        "stream": stream_label,
        "pair": pair,
        "direction": direction,
        "side": "BUY" if direction == 1 else "SELL",
        "entry": float(entry),
        "stop": float(stop),
        "tp1": float(tp1),
        "tp2": float(tp2),
        "rr1": float(rr1),
        "rr2": float(rr2),
        "risk_pips": float(risk / pip),
        "tp1_pips": float(abs(tp1 - entry) / pip),
        "tp2_pips": float(abs(tp2 - entry) / pip),
        "prop_stop": float(prop_stop_price(direction, stop, pair, pip)),
        "prop_risk_pips": float(abs(entry - prop_stop_price(direction, stop, pair, pip)) / pip),
        "prop_buffer_pips": float(prop_spread_buffer_pips(pair)),
        "crh": setup["crh"],
        "crl": setup["crl"],
        "mid": setup["mid"],
        "extreme": float(setup["extreme"]),
        "candle_time": candle_time,
        "c2_time": str(setup.get("c2_time") or candle_time),
        "session": forex_session(candle_time),
        "candle_key": (
            f"{stream_label}|{pair}|"
            f"{str(setup.get('c2_time') or candle_time)[:19].replace('T', ' ')}|"
            f"{direction}|{entry_model}"
        ),
        "setup_uid": make_setup_uid(
            pair, direction, setup.get("c2_time") or candle_time,
            setup.get("crh"), setup.get("crl"),
        ),
        "c1_tf": htf_name,
        "ltf": ltf_name,
        "entry_model": entry_model,
    }



def render_setup_chart(ltf, sig, out_path="/tmp/crt_setup_chart.png"):
    """Actual LTF candlesticks + C1 levels. Best-effort; never fails the signal."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.patches import Rectangle
    except Exception as e:
        print("chart skip (matplotlib):", e)
        return None
    try:
        df = ltf.tail(48).reset_index(drop=True)
        if df is None or len(df) < 5:
            return None
        fig, ax = plt.subplots(figsize=(10, 4.5), dpi=120)
        width = 0.6
        for i, row in df.iterrows():
            o, h, l, c = float(row["open"]), float(row["high"]), float(row["low"]), float(row["close"])
            color = "#26a69a" if c >= o else "#ef5350"
            ax.plot([i, i], [l, h], color=color, linewidth=1)
            bottom = min(o, c)
            height = abs(c - o) or (h - l) * 0.02 or 1e-6
            ax.add_patch(Rectangle((i - width / 2, bottom), width, height, facecolor=color, edgecolor=color))
        # levels
        for key, col, style in (
            ("crh", "#42a5f5", "--"),
            ("mid", "#ab47bc", ":"),
            ("crl", "#42a5f5", "--"),
            ("entry", "#ffee58", "-"),
            ("stop", "#ef5350", "-"),
            ("tp1", "#66bb6a", "-"),
            ("tp2", "#26a69a", "-"),
        ):
            if sig.get(key) is not None:
                ax.axhline(float(sig[key]), color=col, linestyle=style, linewidth=1.0, alpha=0.9, label=key.upper())
        ax.set_title(f"{sig.get('stream')} · {sig.get('side')} {sig.get('pair')} · LTF {sig.get('ltf')}", fontsize=10)
        ax.set_xlim(-1, len(df))
        ax.legend(loc="upper left", fontsize=7, ncol=4)
        ax.grid(True, alpha=0.25)
        ax.set_xlabel("bars (oldest → newest)")
        fig.tight_layout()
        fig.savefig(out_path, facecolor="#1e1e1e", edgecolor="none")
        plt.close(fig)
        # dark-ish axes
        return out_path
    except Exception as e:
        print("chart render error:", e)
        return None


# ============================================================
# MESSAGES  (PDF-style coordinates + dual WAT/UTC times kept)
# ============================================================

def _px(pair, v):
    """Adaptive price format: XAU 2dp, JPY 3dp, else 5dp."""
    try:
        x = float(v)
    except Exception:
        return str(v)
    p = str(pair or "")
    if "XAU" in p:
        return f"{x:.2f}"
    if "JPY" in p:
        return f"{x:.3f}"
    return f"{x:.5f}"


def _entry_zone(trade):
    """Small zone around structural entry for display (PDF style)."""
    entry = float(trade.get("entry") or 0)
    pair = str(trade.get("pair") or "")
    if "XAU" in pair:
        pip = 0.1
    elif "JPY" in pair:
        pip = 0.01
    else:
        pip = 0.0001
    lo, hi = entry - 3 * pip, entry + 3 * pip
    return f"{_px(pair, lo)} - {_px(pair, hi)}"


def _core_levels(trade, tp1_state="Pending", tp2_state="Pending", sl_note=""):
    """PDF-style coordinates. Safe for old pending rows missing crh/crl/mid."""
    pair = trade.get("pair")
    entry = float(trade.get("entry") or 0)
    stop = float(trade.get("stop") or 0)
    tp1 = float(trade.get("tp1") or 0)
    tp2 = float(trade.get("tp2") or 0)
    prop = trade.get("prop_stop")
    risk = float(trade.get("risk_pips") or 0)
    tp1_pips = float(trade.get("tp1_pips") or 0)
    tp2_pips = float(trade.get("tp2_pips") or 0)
    rr1 = float(trade.get("rr1") or 0)
    rr2 = float(trade.get("rr2") or 0)
    crh, crl, mid = trade.get("crh"), trade.get("crl"), trade.get("mid")
    if crh is None or crl is None or mid is None:
        direction = int(trade.get("direction") or (1 if entry <= tp1 else -1))
        if direction == 1:
            crl = crl if crl is not None else entry
            mid = mid if mid is not None else tp1
            crh = crh if crh is not None else tp2
        else:
            crh = crh if crh is not None else entry
            mid = mid if mid is not None else tp1
            crl = crl if crl is not None else tp2
    sl_line = f"🛑 SL: <b>{_px(pair, stop)}</b> ({risk:.1f} pips)"
    if sl_note:
        sl_line += f" <i>({sl_note})</i>"
    if prop is not None:
        try:
            if abs(float(prop) - stop) > 1e-9:
                sl_line += f"\n   Prop SL: <b>{_px(pair, prop)}</b>"
        except Exception:
            pass
    return (
        f"Pair: <b>{pair}</b>\n"
        f"Action: <b>{trade.get('side', '—')}</b>\n"
        f"Entry Zone: <b>{_entry_zone(trade)}</b>\n"
        f"Entry: <b>{_px(pair, entry)}</b>\n\n"
        f"<b>Targets:</b>\n"
        f"🎯 TP1: <b>{_px(pair, tp1)}</b> ({tp1_pips:.1f} pips · {rr1:.2f}R) — {tp1_state}\n"
        f"🎯 TP2: <b>{_px(pair, tp2)}</b> ({tp2_pips:.1f} pips · {rr2:.2f}R) — {tp2_state}\n"
        f"{sl_line}\n\n"
        f"C1 High <b>{_px(pair, crh)}</b> · Mid <b>{_px(pair, mid)}</b> · Low <b>{_px(pair, crl)}</b>\n"
    )


def build_signal_message(sig, weekend_limit=False, already_ignited=False, age_min=0.0, include_news=False):
    """PDF-style signal. Keeps dual WAT/UTC times + stream/model/session.

    Finnhub/FA removed — no news network on signal path.
    """
    emoji = "🟢" if int(sig.get("direction", 1)) == 1 else "🔴"
    model = sig.get("entry_model", "PLAIN")
    if weekend_limit:
        limit_side = "BUY LIMIT" if int(sig.get("direction", 1)) == 1 else "SELL LIMIT"
        status = (
            f"📌 Status: <b>Waiting for Entry</b>\n"
            f"Order: <b>{limit_side}</b> @ {_px(sig.get('pair'), sig.get('entry'))}\n"
            f"Weekend — activates when price trades through entry"
        )
    elif already_ignited:
        status = (
            f"⚠️ Status: <b>ALREADY IGNITED</b>\n"
            f"Entry candle ~{float(age_min):.0f} min old — move may already be underway.\n"
            f"<b>Enter only if</b> structure still valid on your chart."
        )
    else:
        status = "📌 Status: <b>ACTIVE</b> — Waiting for Entry"
    tid = sig.get("ticket_id") or ""
    tid_line = f"Ticket: <b>{tid}</b>\n" if tid else ""
    return (
        f"{emoji} <b>TENSION TRADING DESK</b>\n"
        f"━━━━━━━━━━━━━━━━━━━\n"
        f"{tid_line}"
        f"<b>{sig.get('stream', 'CRT')}</b>\n"
        f"Model: <b>{model}</b> · Session: <b>{sig.get('session', '—')}</b>\n"
        f"C1 TF: <b>{str(sig.get('c1_tf', '')).upper()}</b> → Entry TF: <b>{sig.get('ltf', '')}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━\n\n"
        f"{_core_levels(sig, tp1_state='Pending', tp2_state='Pending')}\n"
        f"{format_dual_times(sig.get('c2_time'), sig.get('candle_time'))}\n\n"
        f"{status}\n\n"
        f"📊 TradingView button below\n\n"
        f"Built on Data · Driven by Discipline"
    )


def tp1_update_message(trade):
    emoji = "🟢" if int(trade.get("direction", 1)) == 1 else "🔴"
    pips = float(trade.get("tp1_pips") or 0)
    tid = trade.get("ticket_id") or ""
    tid_line = f"Ticket: <b>{tid}</b>\n" if tid else ""
    return (
        f"{emoji} <b>TENSION TRADING DESK</b>\n"
        f"━━━━━━━━━━━━━━━━━━━\n"
        f"{tid_line}"
        f"<b>{trade.get('stream', 'CRT')}</b>\n"
        f"Model: <b>{trade.get('entry_model', 'PLAIN')}</b> · Session: <b>{trade.get('session', '—')}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━\n\n"
        f"{_core_levels(trade, tp1_state='✅ ACHIEVED', tp2_state='Pending')}\n"
        f"{format_dual_times(trade.get('c2_time'), trade.get('candle_time'))}\n\n"
        f"📌 Status: <b>TP1 Hit (+{pips:.1f} pips)</b> — heading TP2\n"
        f"💡 Suggestion only: BE after TP1 (not auto)\n\n"
        f"Built on Data · Driven by Discipline"
    )


def tp2_final_message(trade, exit_time):
    emoji = "🟢" if int(trade.get("direction", 1)) == 1 else "🔴"
    rr = float(trade.get("rr2") or 0)
    pips = float(trade.get("tp2_pips") or 0)
    tid = trade.get("ticket_id") or ""
    tid_line = f"Ticket: <b>{tid}</b>\n" if tid else ""
    return (
        f"{emoji} <b>TENSION TRADING DESK</b>\n"
        f"━━━━━━━━━━━━━━━━━━━\n"
        f"{tid_line}"
        f"<b>{trade.get('stream', 'CRT')}</b>\n"
        f"Model: <b>{trade.get('entry_model', 'PLAIN')}</b> · Session: <b>{trade.get('session', '—')}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━\n\n"
        f"{_core_levels(trade, tp1_state='✅ ACHIEVED', tp2_state='✅ ACHIEVED')}\n"
        f"{format_dual_times(trade.get('c2_time'), trade.get('candle_time'))}\n"
        f"Exit: <b>{format_signal_time(exit_time)}</b>\n\n"
        f"📌 Status: <b>CLOSED — WIN</b> (+{rr:.2f}R · +{pips:.1f} pips)\n\n"
        f"Built on Data · Driven by Discipline"
    )


def sl_final_message(trade, exit_time):
    emoji = "🟢" if int(trade.get("direction", 1)) == 1 else "🔴"
    pips = float(trade.get("risk_pips") or 0)
    tid = trade.get("ticket_id") or ""
    tid_line = f"Ticket: <b>{tid}</b>\n" if tid else ""
    return (
        f"{emoji} <b>TENSION TRADING DESK</b>\n"
        f"━━━━━━━━━━━━━━━━━━━\n"
        f"{tid_line}"
        f"<b>{trade.get('stream', 'CRT')}</b>\n"
        f"Model: <b>{trade.get('entry_model', 'PLAIN')}</b> · Session: <b>{trade.get('session', '—')}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━\n\n"
        f"{_core_levels(trade, tp1_state='Pending', tp2_state='Pending', sl_note='HIT')}\n"
        f"{format_dual_times(trade.get('c2_time'), trade.get('candle_time'))}\n"
        f"Exit: <b>{format_signal_time(exit_time)}</b>\n\n"
        f"📌 Status: <b>CLOSED — LOSS</b> (-1.00R · -{pips:.1f} pips)\n\n"
        f"Built on Data · Driven by Discipline"
    )


def _edit_all_messages(trade, text):
    """Edit every stored message_id. CHAT_ID fallback if map incomplete."""
    ids = {}
    raw = trade.get("message_ids") or {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            if k is not None and v is not None:
                ids[str(k)] = v
    if not ids and trade.get("message_id"):
        chat = trade.get("edit_chat_id") or (str(desk.CHAT_ID) if desk.CHAT_ID else None)
        if chat:
            ids[str(chat)] = trade["message_id"]
    if not ids and trade.get("message_id") and desk.CHAT_ID:
        ids[str(desk.CHAT_ID)] = trade["message_id"]

    if not ids:
        print(
            f"  EDIT SKIP — no message_ids "
            f"{trade.get('stream')} {trade.get('pair')} ticket={trade.get('ticket_id')}"
        )
        return False

    any_ok = False
    pair = trade.get("pair")
    for chat, mid in ids.items():
        ok = desk.edit_telegram(mid, text, chat, pair=pair)
        if ok:
            any_ok = True
            print(f"  EDIT OK chat={chat} mid={mid} {trade.get('stream')} {pair}")
        else:
            print(f"  EDIT FAIL chat={chat} mid={mid} {trade.get('stream')} {pair}")
    return any_ok


def finalize_trade(trade, status, result_r, exit_time, edit_text):
    """Always try edit → always broadcast verdict → always log outcome."""
    if edit_text:
        ok = _edit_all_messages(trade, edit_text)
        if not ok:
            print(f"  all edits failed {trade.get('stream')} {trade.get('pair')} — broadcast full card")
            try:
                desk.broadcast(edit_text, pair=trade.get("pair"))
            except Exception as e:
                print("  broadcast edit_text error:", e)
    if status in ("WIN", "LOSS"):
        try:
            desk.broadcast(desk.outcome_notice(trade, status, result_r, exit_time), pair=trade.get("pair"))
            print(f"  VERDICT broadcast {status} {trade.get('stream')} {trade.get('pair')} R={result_r}")
        except Exception as e:
            print("  verdict broadcast error:", e)
        try:
            desk.log_outcome(
                {
                    "engine": OUTCOMES_ENGINE,
                    "ticket_id": trade.get("ticket_id"),
                    "stream": trade.get("stream"),
                    "pair": trade.get("pair"),
                    "side": trade.get("side"),
                    "direction": trade.get("direction"),
                    "status": status,
                    "result_r": float(result_r) if result_r is not None else None,
                    "exit_time": exit_time,
                    "entry": trade.get("entry"),
                    "stop": trade.get("stop"),
                    "tp1": trade.get("tp1"),
                    "tp2": trade.get("tp2"),
                    "rr1": trade.get("rr1"),
                    "rr2": trade.get("rr2"),
                    "candle_time": trade.get("candle_time"),
                    "signal_sent": trade.get("signal_sent"),
                    "session": trade.get("session"),
                    "tp1_hit": bool(trade.get("tp1_hit")),
                    "c1_tf": trade.get("c1_tf"),
                    "ltf": trade.get("ltf"),
                    "entry_model": trade.get("entry_model"),
                }
            )
            print(f"  OUTCOME logged {status} {trade.get('pair')}")
        except Exception as e:
            print("  log_outcome error:", e)


# ============================================================
# PENDING
# ============================================================


def purge_expired_pending(state):
    """Drop stale ENTRY_PENDING and zombie ACTIVE/TP1 rows (>72h)."""
    pend = state.get("pending") or []
    kept = []
    now = utc_now()
    for t in pend:
        if _pending_expired(t):
            print(f"  purge expired ENTRY_PENDING {t.get('stream')} {t.get('pair')}")
            continue
        # Zombie open trades: signal older than 72h never closed in state
        if t.get("status") in (None, "ACTIVE", "TP1_HIT", "LATE"):
            dropped = False
            for key in ("signal_sent", "candle_time", "c2_time"):
                raw = t.get(key)
                if not raw:
                    continue
                try:
                    ts = pd.Timestamp(raw)
                    if ts.tzinfo is not None:
                        ts = ts.tz_convert("UTC").tz_localize(None)
                    n = pd.Timestamp(now)
                    if n.tzinfo is not None:
                        n = n.tz_convert("UTC").tz_localize(None)
                    if (n - ts).total_seconds() / 3600.0 >= 72:
                        print(
                            f"  purge zombie {t.get('status')} "
                            f"{t.get('stream')} {t.get('pair')} ticket={t.get('ticket_id')}"
                        )
                        dropped = True
                        break
                except Exception:
                    continue
            if dropped:
                continue
        kept.append(t)
    state["pending"] = kept

def _ltf_norm(name):
    n = str(name or "").strip().lower().replace(" ", "")
    aliases = {
        "15": "15min", "15m": "15min", "15min": "15min",
        "5": "5min", "5m": "5min", "5min": "5min",
        "30": "30min", "30m": "30min", "30min": "30min",
        "1h": "1h", "60": "1h", "60min": "1h",
        "4h": "4h", "240": "4h",
    }
    return aliases.get(n, n)


def check_pending(state, pair, ltf, ltf_name=None):
    """ACTIVE / TP1_HIT. Same-bar SL+TP2 → SL first. TP1 edit kept."""
    if not state["pending"] or ltf is None:
        return
    remaining = []
    latest = len(ltf) - 1

    for trade in state["pending"]:
        if trade.get("pair") != pair:
            remaining.append(trade)
            continue
        # Only manage this trade on its own entry TF (normalized)
        if ltf_name and trade.get("ltf"):
            if _ltf_norm(trade.get("ltf")) != _ltf_norm(ltf_name):
                remaining.append(trade)
                continue
        status = trade.get("status")
        # Weekend LIMIT: activate when price traded through entry; expire stale limits
        if status == "ENTRY_PENDING":
            if _pending_expired(trade):
                print(f"  ENTRY_PENDING expired {trade.get('stream')} {pair} — dropped")
                continue  # do not keep in remaining → unblocks pair
            if is_weekend_utc():
                remaining.append(trade)
                continue
            filled = _entry_touched_since(ltf, trade)
            if filled:
                trade["status"] = "ACTIVE"
                status = "ACTIVE"
                text = build_signal_message(
                    {**trade, "entry_model": trade.get("entry_model", "PLAIN")}, False
                )
                _edit_all_messages(trade, text)
                print(f"  LIMIT filled -> ACTIVE {trade.get('stream')} {pair}")
            else:
                remaining.append(trade)
                continue
        # LATE = already-ignited label only — still manage TP1/SL as ACTIVE
        if status == "LATE":
            trade["status"] = "ACTIVE"
            status = "ACTIVE"
        if status not in (None, "ACTIVE", "TP1_HIT"):
            continue
        try:
            entry_time = pd.Timestamp(trade["candle_time"])
            if entry_time.tzinfo is not None:
                entry_time = entry_time.tz_convert("UTC").tz_localize(None)
            dts = pd.to_datetime(ltf["datetime"])
            if getattr(dts.dt, "tz", None) is not None:
                dts = dts.dt.tz_convert("UTC").dt.tz_localize(None)
            matches = np.where(dts.values >= np.datetime64(entry_time))[0]
        except Exception as e:
            print(f"  pending match error {pair}: {e}")
            remaining.append(trade)
            continue
        if len(matches) == 0:
            remaining.append(trade)
            continue

        signal_index = int(matches[0])
        # Time-based cursor (rolling API windows break integer indices)
        last_checked_time = trade.get("last_checked_time")
        if not last_checked_time:
            last_checked_time = trade.get("candle_time")
        try:
            lct = pd.Timestamp(last_checked_time)
            if lct.tzinfo is not None:
                lct = lct.tz_convert("UTC").tz_localize(None)
            lct64 = np.datetime64(lct)
        except Exception:
            lct64 = None

        direction = int(trade["direction"])
        stop = float(trade["stop"])
        tp1 = float(trade["tp1"])
        tp2 = float(trade["tp2"])
        tp1_hit = bool(trade.get("tp1_hit", False))
        closed = False

        for j in range(signal_index + 1, latest + 1):
            bar_dt = dts.iloc[j] if hasattr(dts, "iloc") else dts[j]
            try:
                bt = pd.Timestamp(bar_dt)
                if bt.tzinfo is not None:
                    bt = bt.tz_convert("UTC").tz_localize(None)
                if lct64 is not None and np.datetime64(bt) <= lct64:
                    continue
            except Exception:
                bt = None
            candle_time = str(ltf["datetime"].iloc[j])
            # Option A: advance cursor on weekend bars but never resolve TP/SL/verdict from them
            if bt is not None and not is_weekday_bar(bt):
                trade["last_checked_time"] = candle_time
                trade["last_checked_index"] = j
                continue
            high = float(ltf["high"].iloc[j])
            low = float(ltf["low"].iloc[j])
            trade["last_checked_time"] = candle_time
            trade["last_checked_index"] = j
            if direction == 1:
                hit_sl, hit_tp2, hit_tp1 = low <= stop, high >= tp2, high >= tp1
            else:
                hit_sl, hit_tp2, hit_tp1 = high >= stop, low <= tp2, low <= tp1

            if hit_sl:
                trade["status"] = "CLOSED_LOSS"
                finalize_trade(trade, "LOSS", -1.0, candle_time, sl_final_message(trade, candle_time))
                closed = True
                break
            if hit_tp2:
                trade["status"] = "CLOSED_WIN"
                finalize_trade(
                    trade, "WIN", float(trade.get("rr2", 0)), candle_time,
                    tp2_final_message(trade, candle_time),
                )
                closed = True
                break
            if hit_tp1 and not tp1_hit:
                trade["tp1_hit"] = True
                tp1_hit = True
                trade["status"] = "TP1_HIT"
                try:
                    text = tp1_update_message(trade)
                    ok = _edit_all_messages(trade, text)
                    if not ok:
                        try:
                            desk.broadcast(text, pair=pair)
                        except Exception:
                            try:
                                desk.broadcast(text)
                            except Exception as e2:
                                print(f"  TP1 broadcast error: {e2}")
                        print(f"  TP1 edit failed — broadcast fallback {trade.get('stream')} {pair}")
                    else:
                        print(f"  TP1 HIT edited {trade.get('stream')} {pair}")
                except Exception as e:
                    print(f"  TP1 update error {trade.get('stream')} {pair}: {e}")
                # Persist TP1 immediately so next cron does not re-process from ACTIVE
                try:
                    save_state(state)
                except Exception as e:
                    print(f"  TP1 save_state error: {e}")

        if not closed:
            remaining.append(trade)

    state["pending"] = remaining
    try:
        save_state(state)
    except Exception as e:
        print(f"  check_pending save_state error: {e}")


# ============================================================
# REPORTS
# ============================================================

def _crt_outcomes_between(t0, t1):
    rows = desk.load_outcomes()
    out = []
    for r in rows:
        stream = str(r.get("stream") or "")
        if r.get("engine") != OUTCOMES_ENGINE and not stream.startswith("CRT "):
            continue
        try:
            et = _as_utc(r.get("exit_time") or r.get("candle_time"))
            et_dt = et.to_pydatetime()
            if et_dt.tzinfo is None:
                et_dt = et_dt.replace(tzinfo=timezone.utc)
        except Exception:
            continue
        if t0 <= et_dt <= t1:
            out.append(r)
    return out


def _metrics_block(trades):
    """Journal-style metrics (PDF blueprint): totals + recent ticket lines."""
    if not trades:
        return "No completed CRT Plain trades in this period."
    wins = [t for t in trades if str(t.get("status", "")).upper() == "WIN"]
    losses = [t for t in trades if str(t.get("status", "")).upper() == "LOSS"]
    n = len(trades)
    nw, nl = len(wins), len(losses)
    wr = 100.0 * nw / n if n else 0.0
    rs = [float(t["result_r"]) for t in trades if t.get("result_r") is not None]
    net = sum(rs) if rs else 0.0
    exp = net / n if n else 0.0
    # pip proxy from result_r * risk_pips when available
    net_pips = 0.0
    for t in trades:
        try:
            net_pips += float(t.get("result_r") or 0) * float(t.get("risk_pips") or 0)
        except Exception:
            pass
    by_session = {}
    for t in trades:
        s = t.get("session") or "Unknown"
        by_session.setdefault(s, []).append(float(t.get("result_r") or 0))
    sess = "\n".join(
        f"• {s}: n={len(xs)} net={sum(xs):+.2f}R" for s, xs in sorted(by_session.items())
    ) or "—"
    # recent ticket journal (last 8)
    rows = []
    for i, t in enumerate(trades[-8:], 1):
        tid = t.get("ticket_id") or f"#CRT-{i:03d}"
        side = t.get("side") or ("BUY" if int(t.get("direction") or 1) == 1 else "SELL")
        st = str(t.get("status", "")).upper()
        outcome = "Win (TP2)" if st == "WIN" else ("Loss (SL)" if st == "LOSS" else st)
        if st == "WIN" and t.get("tp1_hit") and float(t.get("result_r") or 0) < float(t.get("rr2") or 99):
            outcome = "Win (TP1)"
        rr = t.get("result_r")
        rr_s = f"{float(rr):+.2f}R" if rr is not None else "—"
        rows.append(
            f"{tid}  {t.get('pair','?')}  {side}  {rr_s}  {outcome}"
        )
    journal = "\n".join(rows) if rows else "—"
    return (
        f"<b>TOTAL SIGNALS</b>  {n}     <b>WIN RATE</b>  {wr:.1f}%     <b>NET</b>  {net:+.2f}R\n"
        f"Exp: <b>{exp:+.2f}R</b> · Net pips (approx): <b>{net_pips:+.0f}</b>\n\n"
        f"<b>Recent journal</b>\n{journal}\n\n"
        f"<b>By session</b>\n{sess}"
    )


def build_report(title, period_label, t0, t1, trades):
    return (
        f"<b>TENSION TRADING DESK</b>\n"
        f"════════════════════\n"
        f"<b>CRT PLAIN — {title}</b>\n"
        f"Period: <b>{period_label}</b>\n"
        f"{t0.strftime('%d %b %Y %H:%M')} → {t1.strftime('%d %b %Y %H:%M')} UTC\n"
        f"────────────────────\n\n"
        f"{_metrics_block(trades)}\n\n"
        f"Built on Data.\nDriven by Discipline."
    )


def weekly_bounds(now=None):
    now = now or utc_now()
    d = now.date()
    monday = d - timedelta(days=d.weekday())
    week_start = datetime(monday.year, monday.month, monday.day, 0, 0, tzinfo=timezone.utc)
    # Fri (4)+ = this week ending; Mon–Thu = previous full week
    period_monday = week_start if now.weekday() >= 4 else week_start - timedelta(days=7)
    period_friday_end = period_monday + timedelta(days=4, hours=21)
    iso = period_monday.isocalendar()
    pid = f"{iso[0]}-W{iso[1]:02d}"
    return pid, period_monday, period_friday_end


def monthly_bounds(now=None):
    now = now or utc_now()
    first_this = datetime(now.year, now.month, 1, 0, 0, tzinfo=timezone.utc)
    last_prev = first_this - timedelta(seconds=1)
    first_prev = datetime(last_prev.year, last_prev.month, 1, 0, 0, tzinfo=timezone.utc)
    pid = f"{last_prev.year}-{last_prev.month:02d}"
    return pid, first_prev, last_prev


def yearly_bounds(state, now=None):
    now = now or utc_now()
    start_s = state.get("strategy_start")
    if not start_s:
        start_s = now.date().isoformat()
        state["strategy_start"] = start_s
    try:
        y, m, d = map(int, start_s.split("-")[:3])
        t0 = datetime(y, m, d, 0, 0, tzinfo=timezone.utc)
    except Exception:
        t0 = datetime(now.year, 1, 1, 0, 0, tzinfo=timezone.utc)
    year = now.year - 1 if (now.month == 1 and now.day == 1) else now.year
    if t0.year == now.year:
        year = now.year
        t1 = datetime(year, 12, 31, 23, 59, tzinfo=timezone.utc)
        return f"Y{year}", t0, t1
    t0 = max(t0, datetime(year, 1, 1, 0, 0, tzinfo=timezone.utc))
    t1 = datetime(year, 12, 31, 23, 59, tzinfo=timezone.utc)
    return f"Y{year}", t0, t1


def _claim_report(state, key, pid):
    """Claim report id + persist BEFORE broadcast so overlapping cron cannot triple-send."""
    if state.get(key) == pid:
        return False
    state[key] = pid
    save_state(state)
    return True


def _is_first_weekday_of_month(w):
    """True on the first Mon–Fri of the calendar month (WAT date)."""
    if w.weekday() > 4:  # Sat/Sun
        return False
    # Walk back: if any earlier day this month was Mon–Fri, we are not first
    d = w.day
    for back in range(1, d):
        prev = w.date() - timedelta(days=back)
        if prev.month != w.month:
            break
        if prev.weekday() <= 4:
            return False
    return True


def maybe_send_reports(state):
    """Auto performance cards. Claim+save before Telegram to stop multi-cron duplicates."""
    w = wat_now()

    # WEEKLY — Friday after NY close (22:00 WAT window)
    if w.weekday() == 4 and in_wat_send_window(22, 0):
        pid, t0, t1 = weekly_bounds()
        if _claim_report(state, "weekly_report_id", pid):
            trades = _crt_outcomes_between(t0, t1)
            desk.broadcast(build_report("WEEKLY PERFORMANCE", pid, t0, t1, trades))
            print(f"Weekly report SENT {pid} n={len(trades)}")

    # MONTHLY — first trading weekday of month @ 07:00 WAT (matches cron 7–21)
    # Was day==1 @ 06:00 which never fired (cron starts 7; 1st can be weekend).
    if _is_first_weekday_of_month(w) and in_wat_send_window(7, 0):
        pid, t0, t1 = monthly_bounds()
        if _claim_report(state, "monthly_report_id", pid):
            trades = _crt_outcomes_between(t0, t1)
            desk.broadcast(build_report("MONTHLY PERFORMANCE", pid, t0, t1, trades))
            print(f"Monthly report SENT {pid} n={len(trades)}")

    # YEARLY — 1 Jan @ 07:00 WAT (same cron-friendly hour)
    if w.month == 1 and w.day == 1 and in_wat_send_window(7, 0):
        pid, t0, t1 = yearly_bounds(state)
        if _claim_report(state, "yearly_report_id", pid):
            trades = _crt_outcomes_between(t0, t1)
            desk.broadcast(build_report("YEARLY PERFORMANCE", pid, t0, t1, trades))
            print(f"Yearly report SENT {pid} n={len(trades)}")


def _pair_allowed(stream_label, pair):
    allowed = STREAM_PAIRS.get(stream_label)
    if allowed is None:
        return pair in CORE_PAIRS or pair in PAIRS
    return pair in allowed


# ============================================================
# MAIN
# ============================================================

def main():
    _t_engine0 = time.monotonic()
    print("=" * 70)
    print("TENSION CRT — single engine (no 3C)")
    print("Pairs:", " ".join(CORE_PAIRS))
    print("Lock SV17: SV16 + 4H DP (USDJPY TS/CISD 15m, EUR+USDJPY PLAIN/TS 30m)")
    print("Weekend: no new signals | open trades still managed")
    print(f"Streams loaded: {len(STREAMS)}")
    for _sl, _allowed in STREAM_PAIRS.items():
        print(f"  {_sl}: {', '.join(_allowed)}")
    print("=" * 70)

    if not (getattr(desk, "TWELVE_DATA_KEYS", None) or desk.TWELVE_DATA_KEY):
        print("Missing TWELVE_DATA_KEY / TWELVE_DATA_KEYS")
        return

    state = load_state()
    if not state.get("strategy_start"):
        state["strategy_start"] = utc_now().date().isoformat()
        print("strategy_start set:", state["strategy_start"])

    # Telegram commands (/start /help /risk /performance …) — same as prior live path
    try:
        desk.process_commands(state)
        save_state(state)
        print("process_commands (start) OK")
    except Exception as e:
        print("process_commands (start) error:", e)

    purge_expired_pending(state)
    maybe_send_reports(state)

    weekend = is_weekend_utc()
    if weekend:
        print("Weekend UTC — open trades managed only; NO new signals")

    cache = {}
    scan_pairs = [p for p in CORE_PAIRS if p in PAIRS]
    if not scan_pairs:
        scan_pairs = list(PAIRS.keys())
    # CRITICAL: always manage open trades even if pair was removed from slim CORE
    pending_pairs = []
    for t in state.get("pending") or []:
        p = t.get("pair")
        if p and p not in scan_pairs and p not in pending_pairs:
            pending_pairs.append(p)
    if pending_pairs:
        print("Managing pending-only pairs (SL/TP edit):", ", ".join(pending_pairs))

    def _fetch_tf(pair, tf):
        key = (pair, tf)
        if key not in cache:
            # smaller history for slow HTF
            size = 200 if tf in ("1day", "1week", "1month") else (500 if tf == "5min" else 400)
            cache[key] = desk.fetch(pair, tf, size)
        fr = drop_forming_bar(cache[key]) if cache[key] is not None else None
        if fr is not None:
            fr = desk.add_atr(fr)
        return fr

    # --- Pass A: resolve SL/TP for ANY open pending (including pairs left out of slim) ---
    manage_list = list(scan_pairs) + pending_pairs
    for pair in manage_list:
        if pair not in PAIRS:
            continue
        print(f"\n--- {pair} {'(manage-only)' if pair in pending_pairs else ''} ---")
        # Collect LTFs needed for this pair's open trades + streams
        needed_ltf = set()
        for t in state.get("pending") or []:
            if t.get("pair") == pair and t.get("ltf"):
                needed_ltf.add(str(t["ltf"]))
        if pair in scan_pairs:
            for _tup in STREAMS.values():
                needed_ltf.add(_tup[1])
        if not needed_ltf:
            needed_ltf.add("15min")
        frames_ltf = {}
        for tf in needed_ltf:
            frames_ltf[tf] = _fetch_tf(pair, tf)
        for tf, fr in frames_ltf.items():
            if fr is not None:
                check_pending(state, pair, fr, tf)
                save_state(state)

    # --- Pass B: new signals only on CORE / slim scan pairs ---
    for pair in scan_pairs:
        if pair not in PAIRS:
            continue
        cfg = PAIRS[pair]
        pip = cfg["pip"]
        print(f"\n--- scan {pair} ---")

        needed = set()
        for stream_label, tup in STREAMS.items():
            if _pair_allowed(stream_label, pair):
                needed.add(tup[0])
                needed.add(tup[1])

        frames = {}
        ok = True
        for tf in needed:
            frames[tf] = _fetch_tf(pair, tf)
            if frames[tf] is None:
                ok = False
        if not ok:
            print("  data failed")
            continue

        # Weekend: manage pending only — do not invent new Telegram signals
        if weekend:
            continue

        for stream_label, tup in STREAMS.items():
            htf_name, ltf_name, entry_model = tup[0], tup[1], tup[2]
            ctype = tup[3] if len(tup) > 3 else "CLASSIC"
            kl_filter = tup[4] if len(tup) > 4 else "NONE"
            if not _pair_allowed(stream_label, pair):
                continue
            ltf = frames[ltf_name]

            sig = analyze(
                stream_label, htf_name, ltf_name, entry_model,
                frames[htf_name], ltf, pair, pip, ctype=ctype,
            )
            if sig is None:
                print(f"  {stream_label}: no setup")
                continue
            if kl_filter == "OCL":
                ocl_setup = {
                    "c2_time": sig.get("c2_time") or sig.get("candle_time"),
                    "extreme": float(sig.get("extreme", sig["stop"])),
                    "range": abs(float(sig.get("crh", 0)) - float(sig.get("crl", 0))),
                }
                if not _ocl_ok(ocl_setup, frames[htf_name], pip, sig.get("entry")):
                    print(f"  {stream_label}: OCL filter fail")
                    continue

            key = sig["candle_key"]
            alert_key = f"{key}|entry:{entry_identity(sig.get('entry'), pip)}"
            sess = sig.get("session")
            if BLOCK_ASIA_SESSION and sess == "Asia":
                print(f"  {stream_label}: Asia session blocked")
                continue
            if BLOCK_OFF_HOURS and sess == "Off-hours":
                print(f"  {stream_label}: Off-hours blocked")
                continue
            suid = sig.get("setup_uid") or make_setup_uid(
                pair,
                sig.get("direction"),
                sig.get("c2_time") or sig.get("candle_time"),
                sig.get("crh"),
                sig.get("crl"),
            )
            sig["setup_uid"] = suid
            # Coarse id: same C2 candle + pair + direction (all streams/models)
            c2_floor = _floor_c2(sig.get("c2_time") or sig.get("candle_time"))
            entry_id = entry_identity(sig.get("entry"), pip)
            # Cross-stream lock: same C2 + direction = one message (ignore model/entry noise)
            setup_core = f"setup_core:{pair}|{int(sig.get('direction') or 0)}|{c2_floor}"
            entry_setup_key = f"setup_entry:{suid}|entry:{entry_id}"
            flk = make_fire_lock(
                stream_label,
                pair,
                sig.get("direction"),
                sig.get("c2_time") or sig.get("candle_time"),
                entry_model,
                sig.get("entry"), pip,
            )

            # 1) SHARED setup lock — one publish per C1/C2 across ALL streams/models
            if state["last_alert_keys"].get(entry_setup_key) or state["last_alert_keys"].get(setup_core):
                print(f"  {stream_label}: same setup already published — skip")
                state["last_alert_keys"][flk] = alert_key
                state["last_alert_keys"][entry_setup_key] = alert_key
                state["last_alert_keys"][setup_core] = alert_key
                save_state(state)
                continue
            # 2) Per-stream lock (model-specific) — blocks same stream re-discover
            if state["last_alert_keys"].get(flk):
                print(f"  {stream_label}: already fired (lock) — skip")
                continue
            if state["last_alert_keys"].get(f"{stream_label}:{pair}") == alert_key:
                print(f"  {stream_label}: already alerted (key match)")
                state["last_alert_keys"][flk] = alert_key
                save_state(state)
                continue
            if pending_owns_setup(
                state, pair, sig.get("direction"), suid,
                sig.get("crh"), sig.get("crl"), sig.get("entry"), pip,
            ):
                print(f"  {stream_label}: open pending same setup — skip")
                state["last_alert_keys"][flk] = alert_key
                state["last_alert_keys"][f"{stream_label}:{pair}"] = alert_key
                state["last_alert_keys"][entry_setup_key] = alert_key
                state["last_alert_keys"][setup_core] = alert_key
                save_state(state)
                continue

            block_reason = signal_blocked(state, sig, pip)
            if block_reason:
                print(f"  {stream_label}: blocked — {block_reason}")
                state["last_alert_keys"][flk] = alert_key
                state["last_alert_keys"][f"{stream_label}:{pair}"] = alert_key
                save_state(state)
                continue

            # hard reject future-dated candles (feed/TZ bug)
            try:
                _ct = pd.Timestamp(sig["candle_time"])
                if _ct.tzinfo is not None:
                    _ct = _ct.tz_convert("UTC").tz_localize(None)
                if _ct > pd.Timestamp.utcnow().tz_localize(None) + pd.Timedelta(minutes=3):
                    print(f"  {stream_label}: FUTURE candle skipped {_ct} > now")
                    continue
            except Exception as e:
                print(f"  {stream_label}: candle time check error {e}")

            ok_fresh, age_min = entry_is_fresh(sig["candle_time"], ltf_name)
            soft_max = _ltf_max_age_min(ltf_name)
            # HARD REJECT — never send late (was soft 50m / 2×100m → 40–50m still fired)
            if (not ok_fresh) or age_min > soft_max:
                print(
                    f"  {stream_label}: REJECT STALE age={age_min:.0f}m "
                    f"(max {soft_max:.0f}m) — lock, no Telegram"
                )
                state["last_alert_keys"][flk] = alert_key
                state["last_alert_keys"][f"{stream_label}:{pair}"] = alert_key
                state["last_alert_keys"][entry_setup_key] = alert_key
                state["last_alert_keys"][setup_core] = alert_key
                save_state(state)
                continue
            print(f"  {stream_label}: FRESH age={age_min:.1f}m (max {soft_max:.0f}m)")

            # CLAIM + PERSIST before Telegram (shared setup + stream locks)
            state["last_alert_keys"][flk] = alert_key
            state["last_alert_keys"][f"{stream_label}:{pair}"] = alert_key
            state["last_alert_keys"][entry_setup_key] = alert_key
            state["last_alert_keys"][setup_core] = alert_key
            save_state(state)  # persist local claim before shared ledger / Telegram

            if published_setups is None:
                ledger_claimed, ledger_key = True, None
            else:
                ledger_claimed, ledger_key = published_setups.claim(
                pair, sig.get("direction"), sig.get("c2_time") or sig.get("candle_time"),
                sig.get("entry"), pip, engine="CRT_PLAIN", stream=stream_label,
            )
            if not ledger_claimed:
                print(f"  {stream_label}: DUP suppressed by published_setups.json — {ledger_key}")
                save_state(state)
                continue
            save_state(state)  # persist after shared-ledger claim too

            signal_sent = utc_now().isoformat()
            sig["signal_sent"] = signal_sent
            if not sig.get("ticket_id"):
                sig["ticket_id"] = desk.next_ticket_id()
            status = "ENTRY_PENDING" if weekend else "ACTIVE"
            body = build_signal_message(
                sig,
                weekend_limit=weekend,
                already_ignited=False,
                age_min=age_min,
            )
            msg_ids = desk.broadcast_message_ids(body, pair=sig.get("pair")) or {}
            # Guarantee at least one editable message_id (edits need this)
            if not msg_ids and desk.CHAT_ID:
                mid = desk.send_telegram_to(
                    desk.CHAT_ID, body, reply_markup=desk.tv_inline_keyboard(sig.get("pair"))
                )
                if mid:
                    msg_ids[str(desk.CHAT_ID)] = mid
            # Optional ledger only — NEVER crash after Telegram (was killing pending store)
            if msg_ids and published_setups is not None and ledger_key:
                try:
                    published_setups.mark_sent(ledger_key)
                except Exception as e:
                    print(f"  published_setups.mark_sent error: {e}")
            # Chart disabled — matplotlib not installed on runner; was pure latency
            # if ever re-enabled: render_setup_chart + broadcast_photo only AFTER text send

            # Prefer a chat we actually sent to (CHAT_ID may not be in subscribers)
            primary = None
            if desk.CHAT_ID and str(desk.CHAT_ID) in msg_ids:
                primary = str(desk.CHAT_ID)
            elif msg_ids:
                primary = next(iter(msg_ids.keys()))
            message_id = msg_ids.get(primary) if primary else None
            if not message_id and msg_ids:
                message_id = next(iter(msg_ids.values()))
                primary = next(iter(msg_ids.keys()))
            if not message_id:
                print(f"  {stream_label}: WARN no message_id — verdict will broadcast-only")

            print(
                f"  {stream_label}: {status} {sig['side']} | "
                f"{sig['session']} | model={entry_model} | {sig['risk_pips']:.1f} pips | "
                f"msgs={len(msg_ids)}"
            )

            state["last_alert_keys"][flk] = alert_key
            state["last_alert_keys"][entry_setup_key] = alert_key
            state["last_alert_keys"][setup_core] = alert_key
            state["last_alert_keys"][f"{stream_label}:{pair}"] = alert_key

            # ALWAYS store pending so next cron can edit TP1 / WIN / LOSS
            try:
                et = pd.Timestamp(sig["candle_time"])
                if et.tzinfo is not None:
                    et = et.tz_convert("UTC").tz_localize(None)
                dts = pd.to_datetime(ltf["datetime"])
                if getattr(dts.dt, "tz", None) is not None:
                    dts = dts.dt.tz_convert("UTC").dt.tz_localize(None)
                m = np.where(dts.values >= np.datetime64(et))[0]
                entry_idx = int(m[0]) if len(m) else max(0, len(ltf) - 2)
            except Exception:
                entry_idx = max(0, len(ltf) - 2)

            state["pending"].append(
                {
                    "stream": stream_label,
                    "pair": pair,
                    "ticket_id": sig.get("ticket_id"),
                    "message_id": message_id,
                    "message_ids": dict(msg_ids) if msg_ids else {},
                    "edit_chat_id": primary,
                    "direction": sig["direction"],
                    "side": sig["side"],
                    "entry": sig["entry"],
                    "stop": sig["stop"],
                    "tp1": sig["tp1"],
                    "tp2": sig["tp2"],
                    "rr1": sig["rr1"],
                    "rr2": sig["rr2"],
                    "risk_pips": sig["risk_pips"],
                    "tp1_pips": sig.get("tp1_pips", 0),
                    "tp2_pips": sig.get("tp2_pips", 0),
                    "prop_stop": sig.get("prop_stop", sig["stop"]),
                    "prop_risk_pips": sig.get("prop_risk_pips", sig["risk_pips"]),
                    "prop_buffer_pips": sig.get("prop_buffer_pips", 0),
                    "crh": sig["crh"],
                    "crl": sig["crl"],
                    "mid": sig["mid"],
                    "candle_time": sig["candle_time"],
                    "c2_time": sig.get("c2_time") or sig["candle_time"],
                    "signal_sent": signal_sent,
                    "session": sig["session"],
                    "c1_tf": sig["c1_tf"],
                    "ltf": sig["ltf"],
                    "entry_model": sig["entry_model"],
                    "candle_key": key,
                    "setup_uid": suid,
                    "status": status,
                    "tp1_hit": False,
                    "last_checked_index": entry_idx,
                    "last_checked_time": sig["candle_time"],
                }
            )
            print(
                f"  PENDING stored {stream_label} {pair} "
                f"mid={message_id} ids={len(msg_ids)} pending_n={len(state['pending'])}"
            )
            save_state(state)

    desk.mark_scan_health(state, ok=True)

    try:
        desk.process_commands(state)
        print("process_commands (end) OK")
    except Exception as e:
        print("process_commands (end) error:", e)

    save_state(state)
    _elapsed = time.monotonic() - _t_engine0
    print("\nCRT PLAIN SCAN COMPLETE | pending:", len(state["pending"]))
    print("=" * 70)
    print("TENSION CRT EXECUTION REPORT")
    print(f"Engine wall time: {_elapsed:.1f}s")
    print("Notes: fetch ms logged per request; primary Telegram sent first;")
    print("       FA/news not on critical signal path; tail entry recovery ON")
    print("=" * 70)


if __name__ == "__main__":
    main()
