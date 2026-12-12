from collections import defaultdict

def _key_game(row):
    teams = sorted([str(row.get("away","")).upper(), str(row.get("home","")).upper()])
    return "|".join(teams)

def compare_schedules(espn_rows, nba_rows):
    """Compare game pairs. Only exact pair matches count as agreement."""
    e = {_key_game(x): x for x in espn_rows}
    n = {_key_game(x): x for x in nba_rows}
    out = []
    for key in sorted(set(e) | set(n)):
        er, nr = e.get(key), n.get(key)
        if er and nr:
            out.append({
                "Mecz": key.replace("|"," @ "),
                "ESPN": "FOUND",
                "NBA Stats": "FOUND",
                "Validation": "VERIFIED — zgodne pary drużyn"
            })
        elif er:
            out.append({
                "Mecz": key.replace("|"," @ "),
                "ESPN": "FOUND",
                "NBA Stats": "MISSING",
                "Validation": "CONFLICTING — sprawdź źródło NBA Stats"
            })
        else:
            out.append({
                "Mecz": key.replace("|"," @ "),
                "ESPN": "MISSING",
                "NBA Stats": "FOUND",
                "Validation": "CONFLICTING — sprawdź ESPN"
            })
    return out

def validate_observations(observations, tolerance=0.01):
    """
    observations: list of {entity, metric, value, source, fetched_at, definition}
    Two providers are independent only if source names differ. Upstream lineage
    should be supplied by adapters in production.
    """
    groups = defaultdict(list)
    for o in observations:
        groups[(o.get("entity"), o.get("metric"), o.get("definition"))].append(o)
    results = []
    for (entity, metric, definition), rows in groups.items():
        vals = [float(r["value"]) for r in rows if r.get("value") is not None]
        sources = sorted(set(r.get("source","unknown") for r in rows))
        if len(vals) < 1:
            status = "NO DATA"
        elif len(sources) < 2:
            status = "PARTIALLY VERIFIED"
        elif max(vals) - min(vals) <= tolerance:
            status = "VERIFIED"
        else:
            status = "CONFLICTING"
        results.append({
            "Entity": entity, "Metric": metric, "Definition": definition,
            "Values": " | ".join(f'{r.get("source")}={r.get("value")}' for r in rows),
            "Sources": ", ".join(sources), "Status": status
        })
    return results

def quality_summary(rows):
    counts = defaultdict(int)
    for r in rows:
        counts[r.get("Status","UNKNOWN")] += 1
    return dict(counts)
