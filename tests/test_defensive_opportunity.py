import pandas as pd

from engine.defensive_opportunity import attach_defensive_opportunity_shadow


def sample_projections():
    return pd.DataFrame([
        {
            "Player ID": "1", "Opponent": "DEN", "Market": "PTS", "Projection": 25.0,
            "Position defense status": "SUFFICIENT SLATE SAMPLE",
            "Position defense team-games": 10, "Position defense players": 5,
            "Position PTS factor": 1.20,
            "Archetype defense status": "SUFFICIENT SLATE SAMPLE",
            "Archetype defense team-games": 12, "Archetype defense players": 6,
            "Archetype PTS factor": 1.15,
        },
        {
            "Player ID": "1", "Opponent": "DEN", "Market": "REB", "Projection": 8.0,
            "Position defense status": "SUFFICIENT SLATE SAMPLE",
            "Position defense team-games": 10, "Position defense players": 5,
            "Position REB factor": 0.80,
            "Archetype defense status": "SUFFICIENT SLATE SAMPLE",
            "Archetype defense team-games": 12, "Archetype defense players": 6,
            "Archetype REB factor": 0.90,
        },
        {
            "Player ID": "1", "Opponent": "DEN", "Market": "AST", "Projection": 6.0,
            "Position defense status": "INSUFFICIENT SAMPLE",
            "Position defense team-games": 3, "Position defense players": 2,
            "Position AST factor": 1.40,
            "Archetype defense status": "SUFFICIENT SLATE SAMPLE",
            "Archetype defense team-games": 12, "Archetype defense players": 6,
            "Archetype AST factor": 1.10,
        },
        {"Player ID": "1", "Opponent": "DEN", "Market": "PRA", "Projection": 39.0},
    ])


def test_role_defense_creates_shadow_without_changing_primary_projection():
    frame = sample_projections()
    result = attach_defensive_opportunity_shadow(frame)
    assert result["Projection"].tolist() == frame["Projection"].tolist()
    pts = result[result["Market"] == "PTS"].iloc[0]
    assert pts["Role-adjusted shadow projection"] > pts["Projection"]
    assert pts["Defensive opportunity adjustment %"] <= 6.0
    assert pts["Defensive evidence sources"] == "POSITION+ARCHETYPE"


def test_role_defense_is_sample_shrunk_and_ignores_insufficient_sources():
    frame = sample_projections()
    result = attach_defensive_opportunity_shadow(frame)
    ast = result[result["Market"] == "AST"].iloc[0]
    assert ast["Defensive evidence sources"] == "ARCHETYPE"
    assert ast["Role-adjusted shadow projection"] > ast["Projection"]
    assert ast["Position defense reliability"] == 0.0


def test_role_defense_is_idempotent_and_does_not_compound():
    frame = sample_projections()
    once = attach_defensive_opportunity_shadow(frame)
    twice = attach_defensive_opportunity_shadow(once)
    pd.testing.assert_series_equal(
        once["Role-adjusted shadow projection"],
        twice["Role-adjusted shadow projection"],
        check_names=True,
    )


def test_composite_shadow_is_sum_of_component_shadows():
    result = attach_defensive_opportunity_shadow(sample_projections())
    by_market = {row["Market"]: row for _, row in result.iterrows()}
    expected = sum(by_market[m]["Role-adjusted shadow projection"] for m in ("PTS", "REB", "AST"))
    assert by_market["PRA"]["Role-adjusted shadow projection"] == expected
    assert by_market["PRA"]["Defensive opportunity status"] == "DERIVED FROM COMPONENT SHADOWS"


def test_no_qualified_role_sample_returns_neutral_shadow():
    frame = pd.DataFrame([{
        "Player ID": "2", "Opponent": "BOS", "Market": "REB", "Projection": 10.0,
        "Position defense status": "INSUFFICIENT SAMPLE",
        "Position defense team-games": 2, "Position defense players": 1,
        "Position REB factor": 1.50,
    }])
    result = attach_defensive_opportunity_shadow(frame)
    row = result.iloc[0]
    assert row["Defensive opportunity factor"] == 1.0
    assert row["Role-adjusted shadow projection"] == 10.0
    assert row["Defensive opportunity status"] == "NO QUALIFIED ROLE SAMPLE"
