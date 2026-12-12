import pandas as pd

from engine.players import match_recent_to_espn, normalize_name


def frame(rows):
    return pd.DataFrame(rows, columns=["PLAYER_ID", "PLAYER_NAME", "TEAM_ABBREVIATION", "PTS"])


def test_normalize_name_handles_accents_punctuation_and_suffixes():
    assert normalize_name("Luka Dončić") == "luka doncic"
    assert normalize_name("Nikola Jokić") == "nikola jokic"
    assert normalize_name("P.J. Washington Jr.") == "pj washington"
    assert normalize_name("D'Angelo Russell") == "dangelo russell"
    assert normalize_name("Shai Gilgeous-Alexander") == "shai gilgeous alexander"
    assert normalize_name("Jaren Jackson Jr.") == "jaren jackson"
    assert normalize_name(None) == ""


def test_matches_by_name_and_team_and_rekeys_to_espn_id():
    espn = frame([("1966", "LeBron James", "LAL", 25.0), ("3945274", "Luka Dončić", "LAL", 28.0)])
    nba = frame([(2544, "LeBron James", "LAL", 24.0), (1629029, "Luka Doncic", "LAL", 27.0)])
    matched, report = match_recent_to_espn(espn, nba)
    assert set(matched["PLAYER_ID"]) == {"1966", "3945274"}
    assert set(matched["NBA_PLAYER_ID"]) == {2544, 1629029}
    assert report["matched"] == 2
    assert report["by_method"] == {"name+team": 2}
    assert report["espn_unmatched"] == []


def test_raw_ids_from_the_two_providers_do_not_overlap():
    # Regression guard for the original bug: joining on raw PLAYER_ID finds nothing.
    espn = frame([("1966", "LeBron James", "LAL", 25.0)])
    nba = frame([(2544, "LeBron James", "LAL", 24.0)])
    assert set(espn["PLAYER_ID"].astype(str)).isdisjoint(set(nba["PLAYER_ID"].astype(str)))
    matched, _ = match_recent_to_espn(espn, nba)
    assert list(matched["PLAYER_ID"]) == ["1966"]


def test_team_mismatch_after_trade_falls_back_to_unique_name():
    espn = frame([("10", "Some Player", "BOS", 10.0)])
    nba = frame([(99, "Some Player", "MIA", 11.0)])
    matched, report = match_recent_to_espn(espn, nba)
    assert list(matched["PLAYER_ID"]) == ["10"]
    assert report["by_method"] == {"name": 1}


def test_first_name_prefix_variant_on_same_team():
    espn = frame([("20", "Nicolas Claxton", "BKN", 12.0)])
    nba = frame([(5, "Nic Claxton", "BKN", 12.5)])
    matched, report = match_recent_to_espn(espn, nba)
    assert list(matched["PLAYER_ID"]) == ["20"]
    assert report["by_method"] == {"team+surname+first-name-prefix": 1}


def test_ambiguous_candidates_are_left_unmatched_not_guessed():
    espn = frame([("30", "Jalen Williams", "OKC", 20.0), ("31", "Jalen Williams", "OKC", 5.0)])
    nba = frame([(7, "Jalen Williams", "OKC", 21.0)])
    matched, report = match_recent_to_espn(espn, nba)
    assert matched.empty
    assert report["matched"] == 0
    assert len(report["espn_unmatched"]) == 2


def test_different_first_name_same_surname_is_not_matched():
    espn = frame([("40", "Marcus Smith", "DAL", 8.0)])
    nba = frame([(8, "Zach Smith", "DAL", 8.0)])
    matched, report = match_recent_to_espn(espn, nba)
    assert matched.empty
    assert report["espn_unmatched"] == ["Marcus Smith (DAL)"]


def test_abbreviation_differences_between_providers_are_normalised():
    espn = frame([("50", "Jordan Poole", "WSH", 17.0)])
    nba = frame([(9, "Jordan Poole", "WAS", 18.0)])
    matched, report = match_recent_to_espn(espn, nba)
    assert list(matched["PLAYER_ID"]) == ["50"]
    assert report["by_method"] == {"name+team": 1}


def test_empty_inputs_do_not_crash():
    matched, report = match_recent_to_espn(pd.DataFrame(), pd.DataFrame())
    assert matched.empty and report["matched"] == 0
    matched, report = match_recent_to_espn(frame([("1", "A B", "LAL", 1.0)]), None)
    assert matched.empty and report["espn_unmatched"] == ["A B (LAL)"]
