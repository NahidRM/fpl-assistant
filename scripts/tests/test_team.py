from scripts.team import (
    build_team_document, estimate_free_transfers, selling_price, suggest_transfers, suggest_xi,
)


def _history():
    # The public history for entry 8234967, trimmed to the fields the estimate uses.
    transfers = [0, 0, 2, 1, 0, 2, 0, 0, 2, 2, 2, 1]
    return [{"event": index + 1, "event_transfers": made, "bank": 0, "value": 1000}
            for index, made in enumerate(transfers)]


def test_free_transfers_carry_over_hits_and_chips():
    assert estimate_free_transfers(_history(), []) == 1
    rows = [
        {"event": 1, "event_transfers": 0},
        {"event": 2, "event_transfers": 8},
    ]
    # GW1 leaves 2, wildcard in GW2 keeps them and does not accrue.
    assert estimate_free_transfers(rows, [{"event": 2, "name": "wildcard"}]) == 2
    # Without the chip, 8 transfers spend the 2 and the next week starts again at 1.
    assert estimate_free_transfers(rows, []) == 1


def test_selling_price_uses_half_the_rise_and_is_still_an_estimate():
    price, basis = selling_price(9.4, 91)
    assert price == 9.2
    assert basis == "half_profit_from_public_transfer"
    fallen, _basis = selling_price(5.0, 55)
    assert fallen == 5.0
    unknown, basis = selling_price(6.5, None)
    assert unknown == 6.5
    assert basis == "current_price_no_purchase_history"


def _squad_player(pid, position, team, xp, xp_next, price, sell=None):
    return {
        "id": pid, "name": "P%d" % pid, "position": position, "team": team,
        "team_short": "T%d" % team, "xp": xp, "xp_next": xp_next, "price": price,
        "selling_price_estimate": price if sell is None else sell,
        "selling_price_basis": "current_price_no_purchase_history",
        "score": 0.5, "status": "a",
    }


def test_xi_obeys_formation_and_captain_is_next_gameweek_xp():
    squad = [
        _squad_player(1, 1, 1, 20, 4, 5),
        _squad_player(2, 1, 2, 10, 2, 4),
        _squad_player(3, 2, 1, 30, 5, 5),
        _squad_player(4, 2, 3, 28, 5, 5),
        _squad_player(5, 2, 4, 22, 4, 4),
        _squad_player(6, 2, 5, 12, 2, 4),
        _squad_player(7, 2, 6, 8, 1, 4),
        _squad_player(8, 3, 7, 40, 9, 8),
        _squad_player(9, 3, 8, 35, 7, 7),
        _squad_player(10, 3, 9, 25, 6, 6),
        _squad_player(11, 3, 10, 15, 3, 5),
        _squad_player(12, 3, 11, 5, 1, 5),
        _squad_player(13, 4, 12, 45, 12, 10),
        _squad_player(14, 4, 13, 30, 8, 7),
        _squad_player(15, 4, 14, 10, 2, 6),
    ]
    xi, bench, captain, _vice = suggest_xi(squad)
    assert len(xi) == 11
    assert len(bench) == 4
    assert sum(1 for p in xi if p["position"] == 1) == 1
    assert captain["id"] == 13
    assert {p["id"] for p in xi}.isdisjoint({p["id"] for p in bench})


def test_transfers_respect_budget_and_three_per_club():
    squad = [
        _squad_player(1, 4, 1, 10, 2, 6.0),
        _squad_player(2, 4, 2, 30, 6, 6.0),
        _squad_player(3, 3, 1, 9, 2, 6.0),
        _squad_player(4, 2, 1, 9, 2, 6.0),
        _squad_player(5, 1, 1, 9, 2, 5.0),
    ]
    pool = squad + [
        _squad_player(10, 4, 1, 30, 6, 6.0),   # same club, would make 4
        _squad_player(11, 4, 2, 20, 4, 7.0),   # too expensive on a 6.0 sale and 0 bank
        _squad_player(12, 4, 2, 18, 4, 6.0),   # affordable upgrade
        {"id": 13, "name": "Gone", "position": 4, "team": 3, "team_short": "T3",
         "xp": 50, "xp_next": 10, "price": 4.0, "score": 0.1, "status": "u"},
    ]
    ranked = suggest_transfers(squad, pool, bank=0.0, per_position=8)
    forwards = ranked["4"]
    assert forwards
    assert all(row["in_id"] != 10 for row in forwards)
    assert all(row["in_id"] != 11 for row in forwards)
    assert all(row["in_id"] != 13 for row in forwards)
    assert forwards[0]["in_id"] == 12
    assert forwards[0]["xp_delta"] > 0


def test_team_document_labels_selling_prices_as_estimates():
    board = {"generated_at": "t", "current_gameweek": 12, "players": [
        {"id": 1, "name": "A", "team": 1, "team_short": "AAA", "position": 1,
         "price": 5.0, "xp": 10, "xp_next": 2, "expected_minutes": 90, "score": 0.5,
         "rank": 1, "status": "a"},
        {"id": 2, "name": "B", "team": 2, "team_short": "BBB", "position": 2,
         "price": 4.5, "xp": 8, "xp_next": 1, "expected_minutes": 80, "score": 0.4,
         "rank": 1, "status": "a"},
    ]}
    # Two players is not a legal squad for an XI, but the document must still label prices.
    bundle = {
        "entry": {"name": "Marassi FC"},
        "history": {"current": [{"event": 1, "event_transfers": 0, "bank": 10, "value": 1000}], "chips": []},
        "transfers": [],
        "gameweek": 1,
        "picks": {"picks": [
            {"element": 1, "position": 1, "is_captain": True, "is_vice_captain": False, "element_type": 1},
            {"element": 2, "position": 2, "is_captain": False, "is_vice_captain": True, "element_type": 2},
        ], "entry_history": {"bank": 10, "value": 1000}},
    }
    document = build_team_document(board, bundle, "t", 8234967)
    assert document["selling_prices"] == "ESTIMATE"
    assert "does not expose" in document["selling_price_note"]
    assert document["team_id"] == 8234967
    assert document["bank"] == 1.0
    assert document["squad"][0]["selling_price_basis"] == "current_price_no_purchase_history"
