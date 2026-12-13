"""Minutes and rotation projection utilities.

This module deliberately separates observed minute trends from speculative injury
redistribution. It never allocates an absent player's full minutes to teammates without
historical on/off or lineup evidence.
"""
import math

MINUTES_ENGINE_VERSION = 2


def _number(value):
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def _weighted(values, weights):
    pairs = [(v, w) for v, w in zip(values, weights) if v is not None and w > 0]
    if not pairs:
        return None
    total = sum(w for _, w in pairs)
    return sum(v * w for v, w in pairs) / total


def project_minutes(season_minutes, recent10_minutes=None, recent5_minutes=None,
                    season_games=None, recent10_games=None, recent5_games=None):
    """Return a sample-aware minutes estimate and transparent reliability metadata.

    L5 is nested inside L10, so it is blended as a trend signal, not counted as an
    independent sample. Recent influence is capped at 45% and shrinks with sample size.
    """
    raw_minutes = {
        "season": _number(season_minutes),
        "L10": _number(recent10_minutes),
        "L5": _number(recent5_minutes),
    }
    invalid_sources = [
        label for label, value in raw_minutes.items()
        if value is not None and not (0.0 < value <= 48.0)
    ]
    season = raw_minutes["season"] if "season" not in invalid_sources else None
    l10 = raw_minutes["L10"] if "L10" not in invalid_sources else None
    l5 = raw_minutes["L5"] if "L5" not in invalid_sources else None
    gp_season = (max(0.0, _number(season_games) or 0.0)
                  if "season" not in invalid_sources else 0.0)
    gp10 = (max(0.0, min(10.0, _number(recent10_games) or 0.0))
            if "L10" not in invalid_sources else 0.0)
    gp5 = (max(0.0, min(5.0, _number(recent5_games) or 0.0))
           if "L5" not in invalid_sources else 0.0)

    recent = _weighted([l10, l5], [0.70, 0.30])
    recent_weight = min(0.45, 0.30 * gp10 / 10.0 + 0.15 * gp5 / 5.0)
    if season is not None and recent is not None:
        projected = season * (1.0 - recent_weight) + recent * recent_weight
    elif season is not None:
        projected = season
        recent_weight = 0.0
    else:
        projected = recent
        recent_weight = 1.0 if recent is not None else 0.0

    if projected is not None:
        projected = max(0.0, min(48.0, projected))

    trend = ((recent / season) - 1.0) * 100.0 if recent is not None and season and season > 0 else None
    l5_l10_gap = abs(l5 - l10) if l5 is not None and l10 is not None else None
    sample_games = int(max(gp10, gp5))

    if projected is None:
        confidence = "NO DATA"
    elif season is not None and gp_season >= 15 and gp10 >= 8 and l10 is not None:
        confidence = "HIGH — SEASON + L10"
    elif season is not None and (gp_season >= 8 or gp10 >= 5):
        confidence = "MEDIUM — PARTIAL SAMPLE"
    elif season is not None:
        confidence = "LIMITED — SEASON SAMPLE"
    elif recent is not None and sample_games >= 5:
        confidence = "LIMITED — RECENT ONLY"
    else:
        confidence = "LOW — SMALL SAMPLE"

    if trend is None:
        role_signal = "NO TREND BASELINE"
    elif trend >= 8.0:
        role_signal = "MINUTES TREND UP"
    elif trend <= -8.0:
        role_signal = "MINUTES TREND DOWN"
    else:
        role_signal = "MINUTES STABLE"

    return {
        "projected_minutes": round(projected, 1) if projected is not None else None,
        "season_minutes": round(season, 1) if season is not None else None,
        "recent10_minutes": round(l10, 1) if l10 is not None else None,
        "recent5_minutes": round(l5, 1) if l5 is not None else None,
        "recent_weight_pct": round(recent_weight * 100.0, 1),
        "trend_pct": round(trend, 1) if trend is not None else None,
        "sample_games": sample_games,
        "season_games": int(gp_season),
        "confidence": confidence,
        "role_signal": role_signal,
        "l5_l10_gap": round(l5_l10_gap, 1) if l5_l10_gap is not None else None,
        "injury_adjustment_minutes": 0.0,
        "method": "Season baseline shrunk toward overlapping L10/L5 sample; recent weight capped at 45%.",
        "input_quality": ("PARTIAL — INVALID MINUTES IGNORED: " + ", ".join(invalid_sources)
                          if invalid_sources else "VALID"),
    }
