"""Dynamic discovery and conservative parsing of the official NBA injury report.

The NBA publishes timestamped PDFs throughout the day. This adapter discovers the
latest available report from the NBA injury-report index, with a bounded 15-minute
filename fallback. It never treats an absent player row as AVAILABLE.
"""
import io
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import requests

from .teams import canonical_team_abbr

OFFICIAL_INJURY_ADAPTER_VERSION = 1
NBA_INJURY_INDEX = "https://www.nba.com/players/injury-report"
NBA_PDF_PREFIX = "https://ak-static.cms.nba.com/referee/injury/"
ET = ZoneInfo("America/New_York")
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/pdf,*/*",
    "Referer": "https://www.nba.com/",
}
PDF_RE = re.compile(
    r"Injury-Report_(\d{4}-\d{2}-\d{2})_(\d{2})_(\d{2})(AM|PM)\.pdf",
    re.I,
)
TEAM_NAMES = {
    "Atlanta Hawks": "ATL", "Boston Celtics": "BOS", "Brooklyn Nets": "BKN",
    "Charlotte Hornets": "CHA", "Chicago Bulls": "CHI", "Cleveland Cavaliers": "CLE",
    "Dallas Mavericks": "DAL", "Denver Nuggets": "DEN", "Detroit Pistons": "DET",
    "Golden State Warriors": "GSW", "Houston Rockets": "HOU", "Indiana Pacers": "IND",
    "Los Angeles Clippers": "LAC", "LA Clippers": "LAC", "Los Angeles Lakers": "LAL", "Memphis Grizzlies": "MEM",
    "Miami Heat": "MIA", "Milwaukee Bucks": "MIL", "Minnesota Timberwolves": "MIN",
    "New Orleans Pelicans": "NOP", "New York Knicks": "NYK", "Oklahoma City Thunder": "OKC",
    "Orlando Magic": "ORL", "Philadelphia 76ers": "PHI", "Phoenix Suns": "PHX",
    "Portland Trail Blazers": "POR", "Sacramento Kings": "SAC", "San Antonio Spurs": "SAS",
    "Toronto Raptors": "TOR", "Utah Jazz": "UTA", "Washington Wizards": "WAS",
}
STATUS_MAP = {
    "out": "OUT", "doubtful": "DOUBTFUL", "questionable": "QUESTIONABLE",
    "probable": "PROBABLE", "available": "AVAILABLE",
}


def _pdf_datetime(match):
    day, hour, minute, half = match.groups()
    return datetime.strptime(f"{day} {hour}:{minute} {half.upper()}", "%Y-%m-%d %I:%M %p")


def discover_latest_report_url(now=None, session=requests):
    """Return (url, discovery_method); bounded and deterministic for a supplied clock."""
    now = now or datetime.now(ET)
    errors = []
    try:
        response = session.get(NBA_INJURY_INDEX, headers=HEADERS, timeout=(4, 9))
        response.raise_for_status()
        found = {}
        for match in PDF_RE.finditer(response.text):
            stamp = _pdf_datetime(match)
            url = NBA_PDF_PREFIX + match.group(0)
            if stamp <= now.replace(tzinfo=None):
                found[url] = stamp
        if found:
            return max(found, key=found.get), "NBA.com injury-report index"
    except Exception as exc:
        errors.append(f"index: {type(exc).__name__}: {exc}")

    # The CDN has used 15-minute timestamped filenames since December 2025.
    rounded = now.replace(minute=(now.minute // 15) * 15, second=0, microsecond=0)
    for offset in range(8):
        stamp = rounded - timedelta(minutes=15 * offset)
        url = NBA_PDF_PREFIX + f"Injury-Report_{stamp:%Y-%m-%d_%I_%M%p}.pdf"
        try:
            response = session.get(url, headers=HEADERS, timeout=(2, 3), stream=True)
            try:
                response.raise_for_status()
                first = next(response.iter_content(chunk_size=64), b"")
                if first.startswith(b"%PDF"):
                    return url, "15-minute CDN filename fallback"
            finally:
                response.close()
        except Exception:
            continue
    raise RuntimeError("Nie znaleziono aktualnego PDF NBA. " + " | ".join(errors))


def _team_abbr(value):
    value = str(value or "").strip()
    if value in TEAM_NAMES:
        return TEAM_NAMES[value]
    return canonical_team_abbr(value)


def _player_name(value):
    name = re.sub(r"\s+", " ", str(value or "")).strip()
    if "," in name:
        last, first = [part.strip() for part in name.split(",", 1)]
        if first:
            name = first + " " + last
    return name


def parse_official_injury_pdf(pdf_bytes, fetched_at=None):
    """Parse only structured table rows with a recognised team, player and status."""
    import pdfplumber

    fetched_at = fetched_at or datetime.now(ET).isoformat(timespec="seconds")
    rows = []
    current_team = ""
    table_detected = False
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages:
            for table in (page.extract_tables() or []):
                if not table:
                    continue
                header = [re.sub(r"[^a-z]", "", str(x or "").lower()) for x in table[0]]
                def col(*names):
                    return next((i for i, h in enumerate(header) if h in names), None)
                team_i = col("team")
                player_i = col("player", "playername")
                status_i = col("currentstatus", "status")
                reason_i = col("reason", "injuryillness")
                if player_i is None or status_i is None:
                    continue
                table_detected = True
                for cells in table[1:]:
                    cells = list(cells or [])
                    def cell(i):
                        return str(cells[i] or "").strip() if i is not None and i < len(cells) else ""
                    team_text = cell(team_i)
                    if team_text:
                        current_team = _team_abbr(team_text)
                    name = _player_name(cell(player_i))
                    raw_status = cell(status_i).strip().lower()
                    status = STATUS_MAP.get(raw_status)
                    if not name or not status or not current_team:
                        continue
                    rows.append({
                        "PLAYER_ID": "",
                        "PLAYER_NAME": name,
                        "TEAM_ABBREVIATION": current_team,
                        "STATUS_RAW": raw_status.title(),
                        "STATUS": status,
                        "DETAIL": cell(reason_i)[:300],
                        "SOURCE": "NBA Official Injury Report",
                        "FETCHED_AT": fetched_at,
                    })
    columns = ["PLAYER_ID", "PLAYER_NAME", "TEAM_ABBREVIATION", "STATUS_RAW",
               "STATUS", "DETAIL", "SOURCE", "FETCHED_AT"]
    frame = pd.DataFrame(rows, columns=columns)
    if not frame.empty:
        frame = frame.drop_duplicates(
            ["PLAYER_NAME", "TEAM_ABBREVIATION"], keep="last"
        ).reset_index(drop=True)
    frame.attrs["table_detected"] = table_detected
    return frame


def fetch_official_injury_report():
    """Fetch the newest official report. Never raises; failures remain explicit NO DATA."""
    fetched_at = datetime.now(ET).isoformat(timespec="seconds")
    try:
        url, method = discover_latest_report_url()
        response = requests.get(url, headers=HEADERS, timeout=(5, 15))
        response.raise_for_status()
        if not response.content.startswith(b"%PDF"):
            raise ValueError("Odpowiedź CDN nie jest plikiem PDF")
        frame = parse_official_injury_pdf(response.content, fetched_at=fetched_at)
        if frame.empty and not frame.attrs.get("table_detected", False):
            return frame, {
                "status": "UNAVAILABLE", "fetched_at": fetched_at, "rows": 0,
                "url": url, "discovery": method,
                "error": "PDF pobrany, ale parser nie rozpoznał struktury tabeli raportu.",
            }
        return frame, {
            "status": "OK", "fetched_at": fetched_at, "rows": len(frame),
            "url": url, "discovery": method, "error": "",
        }
    except Exception as exc:
        return pd.DataFrame(columns=[
            "PLAYER_ID", "PLAYER_NAME", "TEAM_ABBREVIATION", "STATUS_RAW",
            "STATUS", "DETAIL", "SOURCE", "FETCHED_AT"
        ]), {
            "status": "UNAVAILABLE", "fetched_at": fetched_at, "rows": 0,
            "url": "", "discovery": "", "error": f"{type(exc).__name__}: {exc}",
        }
