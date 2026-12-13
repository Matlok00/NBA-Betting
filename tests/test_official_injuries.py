from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd

from engine.injuries import COLUMNS, reconcile_injury_sources
from engine.official_injuries import (
    NBA_PDF_PREFIX, discover_latest_report_url, parse_official_injury_pdf,
)


class FakeResponse:
    def __init__(self, text="", content=b""):
        self.text = text
        self.content = content

    def raise_for_status(self):
        return None


class FakeSession:
    def __init__(self, html):
        self.html = html

    def get(self, *args, **kwargs):
        return FakeResponse(text=self.html)


def test_discovery_selects_latest_past_pdf_from_official_index():
    html = """
    <a href="https://ak-static.cms.nba.com/referee/injury/Injury-Report_2026-12-13_09_00AM.pdf">old</a>
    <a href="https://ak-static.cms.nba.com/referee/injury/Injury-Report_2026-12-13_09_30AM.pdf">new</a>
    """
    now = datetime(2026, 12, 13, 9, 40, tzinfo=ZoneInfo("America/New_York"))
    url, method = discover_latest_report_url(now=now, session=FakeSession(html))
    assert url.endswith("Injury-Report_2026-12-13_09_30AM.pdf")
    assert method == "NBA.com injury-report index"


def test_discovery_does_not_choose_future_report():
    html = """
    <a href="https://ak-static.cms.nba.com/referee/injury/Injury-Report_2026-12-13_10_00AM.pdf">future</a>
    """
    session = FakeSession(html)
    # No past link means bounded CDN fallback is attempted; this test asserts the
    # future link itself is never returned, even if the fallback cannot find a PDF.
    class NoPdfSession:
        def get(self, url, **kwargs):
            if url == "https://www.nba.com/players/injury-report":
                return FakeResponse(text=html)
            raise RuntimeError("not found")
    try:
        discover_latest_report_url(
            now=datetime(2026, 12, 13, 9, 40, tzinfo=ZoneInfo("America/New_York")),
            session=NoPdfSession(),
        )
    except RuntimeError:
        pass
    else:
        raise AssertionError("Future report must not be selected")


def test_official_pdf_parser_extracts_player_team_and_status(monkeypatch):
    class Page:
        def extract_tables(self):
            return [[
                ["Game Date", "Team", "Player Name", "Current Status", "Reason"],
                ["12/13/2026", "Los Angeles Lakers", "James, LeBron", "Out", "Left knee soreness"],
                ["", "", "Reaves, Austin", "Questionable", "Ankle"],
            ]]

    class Pdf:
        pages = [Page()]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class PdfPlumber:
        @staticmethod
        def open(_):
            return Pdf()

    monkeypatch.setitem(__import__("sys").modules, "pdfplumber", PdfPlumber)
    frame = parse_official_injury_pdf(b"%PDF-test", fetched_at="2026-12-13T10:00:00-05:00")
    assert len(frame) == 2
    lebron = frame[frame["PLAYER_NAME"] == "LeBron James"].iloc[0]
    assert lebron["TEAM_ABBREVIATION"] == "LAL"
    assert lebron["STATUS"] == "OUT"
    assert lebron["DETAIL"] == "Left knee soreness"
    reaves = frame[frame["PLAYER_NAME"] == "Austin Reaves"].iloc[0]
    assert reaves["STATUS"] == "QUESTIONABLE"
    assert reaves["TEAM_ABBREVIATION"] == "LAL"


def _injury(player, team, status, source, pid=""):
    return {
        "PLAYER_ID": pid, "PLAYER_NAME": player, "TEAM_ABBREVIATION": team,
        "STATUS_RAW": status.title(), "STATUS": status, "DETAIL": "",
        "SOURCE": source, "FETCHED_AT": "2026-12-13T10:00:00+00:00",
    }


def test_reconcile_marks_disagreeing_sources_conflicting():
    espn = pd.DataFrame([_injury("LeBron James", "LAL", "QUESTIONABLE", "ESPN", "1966")])
    official = pd.DataFrame([_injury("James, LeBron", "LAL", "OUT", "NBA Official")])
    merged = reconcile_injury_sources(espn, official)
    assert len(merged) == 1
    assert merged.iloc[0]["STATUS"] == "CONFLICTING"
    assert merged.iloc[0]["PLAYER_ID"] == "1966"


def test_reconcile_keeps_matching_status_and_both_sources():
    espn = pd.DataFrame([_injury("Austin Reaves", "LAL", "QUESTIONABLE", "ESPN", "111")])
    official = pd.DataFrame([_injury("Reaves, Austin", "LAL", "QUESTIONABLE", "NBA Official")])
    merged = reconcile_injury_sources(espn, official)
    assert len(merged) == 1
    assert merged.iloc[0]["STATUS"] == "QUESTIONABLE"
    assert merged.iloc[0]["SOURCE"] == "ESPN + NBA Official Injury Report"


def test_reconcile_does_not_invent_available_for_missing_player():
    espn = pd.DataFrame(columns=COLUMNS)
    official = pd.DataFrame([_injury("LeBron James", "LAL", "OUT", "NBA Official")])
    merged = reconcile_injury_sources(espn, official)
    assert len(merged) == 1
    assert merged.iloc[0]["STATUS"] == "OUT"



def test_official_pdf_parser_recognises_valid_table_with_no_player_designations(monkeypatch):
    class Page:
        def extract_tables(self):
            return [[
                ["Game Date", "Team", "Player Name", "Current Status", "Reason"],
                ["12/13/2026", "Los Angeles Lakers", "", "", "NOT YET SUBMITTED"],
            ]]

    class Pdf:
        pages = [Page()]
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    class PdfPlumber:
        @staticmethod
        def open(_):
            return Pdf()

    monkeypatch.setitem(__import__("sys").modules, "pdfplumber", PdfPlumber)
    frame = parse_official_injury_pdf(b"%PDF-empty-report")
    assert frame.empty
    assert frame.attrs["table_detected"] is True
