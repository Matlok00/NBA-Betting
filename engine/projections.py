"""Recent-form weighted NBA projections and provisional line bands."""
import math
from statistics import NormalDist
import pandas as pd

# Bump when build_player_projections' signature or output columns change. app.py compares
# this against what it expects and reloads the module if an older copy is still in memory.
PROJECTION_API_VERSION = 3

MARKETS = ["PTS", "REB", "AST", "3PM"]
CV = {"PTS": 0.28, "REB": 0.34, "AST": 0.40, "3PM": 0.58}
Z55 = NormalDist().inv_cdf(0.55)

def num(row, key):
    try:
        v = float(row.get(key))
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None

def blend(vals, weights):
    pairs = [(v,w) for v,w in zip(vals,weights) if v is not None]
    if not pairs: return None
    total = sum(w for _,w in pairs)
    return sum(v*w for v,w in pairs)/total

def build_player_projections(player_stats, recent_stats=None, team_stats=None,
                             opponent_by_team=None, opponent_stats=None,
                             recent_stats_5=None, recent_stats_10=None):
    if player_stats is None or player_stats.empty: return pd.DataFrame()
    recent_stats_5 = recent_stats_5 if recent_stats_5 is not None else pd.DataFrame()
    recent_stats_10 = recent_stats_10 if recent_stats_10 is not None else (recent_stats if recent_stats is not None else pd.DataFrame())
    team_stats = team_stats if team_stats is not None else pd.DataFrame()
    opponent_stats = opponent_stats if opponent_stats is not None else pd.DataFrame()
    opponents = opponent_by_team or {}

    def make_lookup(frame):
        if frame.empty or "PLAYER_ID" not in frame.columns: return {}
        return {str(x["PLAYER_ID"]): x for _,x in frame.iterrows()}
    l5, l10 = make_lookup(recent_stats_5), make_lookup(recent_stats_10)
    team_l = {str(x["TEAM_ABBREVIATION"]):x for _,x in team_stats.iterrows()} if not team_stats.empty and "TEAM_ABBREVIATION" in team_stats.columns else {}
    opp_l = {str(x["TEAM_ABBREVIATION"]):x for _,x in opponent_stats.iterrows()} if not opponent_stats.empty and "TEAM_ABBREVIATION" in opponent_stats.columns else {}
    league_pace = pd.to_numeric(team_stats.get("PACE",pd.Series(dtype=float)),errors="coerce").mean()
    league_allowed = {c:pd.to_numeric(opponent_stats[c],errors="coerce").mean() for c in ["OPP_PTS","OPP_REB","OPP_AST","OPP_FG3M"] if c in opponent_stats.columns}
    out=[]

    for _,p in player_stats.iterrows():
        pid=str(p.get("PLAYER_ID","")); r5=l5.get(pid,{}); r10=l10.get(pid,{})
        team=str(p.get("TEAM_ABBREVIATION","")); opponent=opponents.get(team,"")
        if opponents and team not in opponents: continue
        smin=num(p,"MIN"); m5=num(r5,"MIN"); m10=num(r10,"MIN")
        minutes=blend([smin,m10,m5],[0.35,0.40,0.25])
        if minutes is None or minutes<=0 or minutes>48: continue
        pace=1.0
        tp=num(team_l.get(team,{}),"PACE"); op=num(team_l.get(str(opponent),{}),"PACE")
        if tp and op and league_pace and league_pace>0: pace=max(0.94,min(1.06,((tp+op)/2)/league_pace))
        allowed_row=opp_l.get(str(opponent),{})
        for market,col in [("PTS","PTS"),("REB","REB"),("AST","AST"),("3PM","FG3M")]:
            season=num(p,col); v5=num(r5,col); v10=num(r10,col)
            per_min=blend([season/smin if season is not None and smin else None,
                           v10/m10 if v10 is not None and m10 else None,
                           v5/m5 if v5 is not None and m5 else None],[0.40,0.35,0.25])
            if per_min is None: continue
            base=per_min*minutes
            # Reconstruct PTS/3PM from shot volume and accuracy when inputs exist.
            shot={}
            if market in ("PTS","3PM"):
                def profile(row,mins):
                    if not hasattr(row,"get") or not mins or mins<=0: return None
                    fga,fg3a,fgm,fg3m=num(row,"FGA"),num(row,"FG3A"),num(row,"FGM"),num(row,"FG3M")
                    fta,ftm=num(row,"FTA"),num(row,"FTM")
                    if None in (fga,fg3a,fgm,fg3m): return None
                    two_pa=max(0,fga-fg3a); two_pm=max(0,fgm-fg3m)
                    return {"two_pa":two_pa/mins,"two_pct":two_pm/two_pa if two_pa else None,
                            "three_pa":fg3a/mins,"three_pct":fg3m/fg3a if fg3a else None,
                            "fta":fta/mins if fta is not None else None,
                            "ft_pct":ftm/fta if ftm is not None and fta and fta>0 else None}
                profiles=[profile(p,smin),profile(r10,m10),profile(r5,m5)]
                keys=["two_pa","two_pct","three_pa","three_pct","fta","ft_pct"]
                q={k:blend([x.get(k) if x else None for x in profiles],[0.40,0.35,0.25]) for k in keys}
                if market=="PTS" and all(q.get(k) is not None for k in ["two_pa","two_pct","three_pa","three_pct"]):
                    base=minutes*(2*q["two_pa"]*q["two_pct"]+3*q["three_pa"]*q["three_pct"]+(q.get("fta") or 0)*(q.get("ft_pct") or 0))
                elif market=="3PM" and q.get("three_pa") is not None and q.get("three_pct") is not None:
                    base=minutes*q["three_pa"]*q["three_pct"]
                shot={"Projected FGA":round(minutes*((q.get("two_pa") or 0)+(q.get("three_pa") or 0)),1),
                      "Projected 3PA":round(minutes*(q.get("three_pa") or 0),1),
                      "Projected FTA":round(minutes*(q.get("fta") or 0),1),
                      "2P%":round(q["two_pct"]*100,1) if q.get("two_pct") is not None else "NO DATA",
                      "3P%":round(q["three_pct"]*100,1) if q.get("three_pct") is not None else "NO DATA",
                      "FT%":round(q["ft_pct"]*100,1) if q.get("ft_pct") is not None else "NO DATA"}
            acol={"PTS":"OPP_PTS","REB":"OPP_REB","AST":"OPP_AST","3PM":"OPP_FG3M"}[market]
            av=num(allowed_row,acol); lav=league_allowed.get(acol)
            matchup=1.0
            if av is not None and lav is not None and lav>0: matchup=max(0.94,min(1.06,1+(av-lav)/lav*0.15))
            projection=max(0,base*pace*matchup)
            sd=max(0.8,projection*CV[market])
            over=math.floor((projection-Z55*sd)*2)/2
            under=math.ceil((projection+Z55*sd)*2)/2
            out.append({"Player ID":pid,"Player":p.get("PLAYER_NAME","Unknown"),"Team":team,"Opponent":opponent or "NOT MAPPED",
                "Market":market,"Season avg":round(season,2) if season is not None else None,
                "Recent 5 avg":round(v5,2) if v5 is not None else None,
                "Recent 10 avg":round(v10,2) if v10 is not None else None,
                "Recent avg":round(v10,2) if v10 is not None else (round(v5,2) if v5 is not None else None),
                "Projected minutes":round(minutes,1),"Baseline":round(base,2),**shot,
                "Pace factor":round(pace,3),"Opponent allowed avg":round(av,2) if av is not None else "NO DATA",
                "Matchup factor":round(matchup,3) if av is not None else "NOT APPLIED",
                "Projection":round(projection,2),"Estimated SD":round(sd,2),
                "Suggested OVER line":over,"Suggested UNDER line":under,
                "Line target probability":0.55,"Line status":"PROVISIONAL — volatility proxy, not backtested",
                "Data status":"RECENT FORM APPLIED" if v5 is not None or v10 is not None else "SEASON BASELINE ONLY",
                "Model note":"Recent 5/10 per-minute blend; volatility proxy requires historical backtest."})
    return pd.DataFrame(out).sort_values(["Market","Projection"],ascending=[True,False]) if out else pd.DataFrame()
