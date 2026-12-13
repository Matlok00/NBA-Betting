"""Conservative decision layer for NBA player-prop candidates.

This module never invents bookmaker lines. It evaluates only rows containing an
explicit user-supplied line and decimal odds. A positive model edge is not
promoted to a pick unless the volatility and all required data-quality gates
are explicitly verified. Missing fields fail closed.
"""
import math
import pandas as pd

PICK_ENGINE_VERSION = 2
MIN_ODDS = 1.65
MIN_EDGE_PP = 3.0
REQUIRED_IDENTITY = ["Player", "Team", "Opponent", "Market", "Side", "Line", "Odds",
                     "Projection", "StdDev"]


def _number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def _starts(value, prefix):
    return str(value or "").strip().upper().startswith(prefix)


def classify_pick_candidates(edge_results, min_odds=MIN_ODDS,
                             min_edge_pp=MIN_EDGE_PP):
    """Attach transparent decision gates to calculated line comparisons.

    PICK CANDIDATE is deliberately a review status, not an instruction to bet.
    Any missing/unverified prerequisite returns WATCHLIST or NO BET.
    """
    if edge_results is None or edge_results.empty:
        return pd.DataFrame() if edge_results is None else edge_results.copy()
    missing = [c for c in REQUIRED_IDENTITY if c not in edge_results.columns]
    if missing:
        raise ValueError("Brak kolumn do oceny typu: " + ", ".join(missing))

    rows = []
    for _, row in edge_results.iterrows():
        reasons = []
        blockers = []
        odds = _number(row.get("Odds"))
        edge = _number(row.get("Edge (pp)"))
        ev = _number(row.get("EV / 1u"))
        probability_status = str(row.get("Probability status", "NO DATA"))
        volatility = str(row.get("Volatility status", "NO DATA"))
        quality = str(row.get("Projection quality", "NO DATA"))
        minutes = str(row.get("Minutes confidence", "NO DATA"))
        injury = str(row.get("Injury verification", "NO DATA"))
        availability = str(row.get("Availability status", "NO DATA"))
        data_status = str(row.get("Data status", "NO DATA"))
        eligible = row.get("Eligible", False)

        # Revalidate raw identity and numeric inputs here as a second, independent
        # safety boundary. This protects callers that bypass calculate_edges().
        player = str(row.get("Player", "") or "").strip()
        team = str(row.get("Team", "") or "").strip()
        opponent = str(row.get("Opponent", "") or "").strip()
        market = str(row.get("Market", "") or "").strip().upper()
        side = str(row.get("Side", "") or "").strip().upper()
        line = _number(row.get("Line"))
        projection = _number(row.get("Projection"))
        sd = _number(row.get("StdDev"))
        if not player or not team or not opponent:
            blockers.append("brak identyfikacji zawodnika lub drużyn")
        if market not in {"PTS", "REB", "AST", "3PM", "FGA", "STL", "BLK",
                          "PRA", "PR", "PA"}:
            blockers.append("nieobsługiwany lub brakujący rynek")
        if side not in {"OVER", "UNDER"}:
            blockers.append("nieprawidłowa lub brakująca strona OVER/UNDER")
        if line is None or line < 0:
            blockers.append("linia jest brakująca lub nieprawidłowa")
        if projection is None or projection < 0:
            blockers.append("projekcja jest brakująca lub nieprawidłowa")
        if sd is None or sd <= 0:
            blockers.append("odchylenie standardowe jest brakujące lub nieprawidłowe")
        calculation_status = str(row.get("Calculation status", "VALID")).upper()
        if not calculation_status.startswith("VALID"):
            blockers.append("wiersz nie przeszedł walidacji obliczeń")
        if odds is None or odds <= 1.0 or odds < float(min_odds):
            blockers.append(f"kurs poniżej minimum {float(min_odds):.2f} lub brak kursu")
        else:
            reasons.append(f"kurs {odds:.2f} spełnia minimum")
        if not _starts(volatility, "CALIBRATED") or _starts(volatility, "NOT CALIBRATED"):
            blockers.append("zmienność nie jest skalibrowana OOS")
        # "CALIBRATED INPUT" only describes the SD input; it does not prove
        # that the resulting Poisson/NB/normal outcome probabilities are calibrated.
        if not _starts(probability_status, "CALIBRATED PROBABILITY"):
            blockers.append("rozkład prawdopodobieństwa nie przeszedł kalibracji OOS dla tego rynku")
        if not _starts(quality, "CONTEXTUAL"):
            blockers.append("projekcja nie ma pełnej jakości CONTEXTUAL")
        if not _starts(minutes, "HIGH"):
            blockers.append("pewność minut nie jest HIGH")
        if eligible is not True and str(eligible).strip().lower() not in {"true", "1"}:
            blockers.append("bramka dostępności zawodnika nie przeszła")
        if injury.strip().upper() != "DUAL SOURCE":
            blockers.append("kontuzje nie są potwierdzone przez dwa źródła")
        if availability.strip().upper() not in {"AVAILABLE", "PROBABLE"}:
            blockers.append("status zawodnika nie jest AVAILABLE/PROBABLE")
        if not _starts(data_status, "VERIFIED"):
            blockers.append("dane linii/projekcji nie mają statusu VERIFIED")
        if edge is None or edge < float(min_edge_pp):
            blockers.append(f"edge poniżej progu {float(min_edge_pp):.1f} pp lub brak")
        if ev is None or ev <= 0:
            blockers.append("EV nie jest dodatnie")

        if not blockers:
            decision = "PICK CANDIDATE — MANUAL REVIEW"
            reasons.append("wszystkie bramki jakości przeszły; wymagany przegląd ręczny")
        elif (odds is None or odds < float(min_odds)
              or edge is None or edge <= 0 or ev is None or ev <= 0):
            decision = "NO BET"
        else:
            decision = "WATCHLIST — NOT A PICK"

        rows.append({
            "Pick decision": decision,
            "Pick blockers": "; ".join(blockers) if blockers else "NONE",
            "Pick rationale": "; ".join(reasons) if reasons else "brak potwierdzonych przesłanek",
            "Required edge (pp)": float(min_edge_pp),
            "Minimum odds": float(min_odds),
        })
    result = edge_results.copy()
    decisions = pd.DataFrame(rows, index=result.index)
    for column in decisions.columns:
        result[column] = decisions[column]
    order = {"PICK CANDIDATE — MANUAL REVIEW": 0, "WATCHLIST — NOT A PICK": 1, "NO BET": 2}
    result["_decision_order"] = result["Pick decision"].map(order).fillna(3)
    result = result.sort_values(["_decision_order", "EV / 1u"], ascending=[True, False])
    return result.drop(columns="_decision_order")
