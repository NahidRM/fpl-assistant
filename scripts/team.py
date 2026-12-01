"""Squad advice from the public entry endpoints and board.json scores.

Selling prices are estimates. The public API does not return the purchase
price or the selling price, and this module never asks for a login.
"""
from itertools import combinations

FT_CAP = 5
PAUSE_CHIPS = {"wildcard", "freehit"}
POSITION_NAMES = {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}
SELLING_NOTE = (
    "ESTIMATE. The public API does not expose purchase prices or selling prices. "
    "Where a transfer-in price is public, the estimate uses FPL's half-profit rule "
    "(you keep half of a rise, rounded down to 0.1, and you take the full fall). "
    "Otherwise the estimate is the current price, which overstates the selling price "
    "after a rise. Do not treat either figure as the price the game will actually give."
)


def estimate_free_transfers(history_rows, chips):
    """Free transfers available for the gameweek after the last history row.

    Wildcard and free hit keep the banked transfers and do not earn another one
    that week. The cap is 5. Hits do not make the balance negative.
    """
    paused = {}
    for chip in chips or []:
        paused.setdefault(chip.get("event"), set()).add(chip.get("name"))
    balance = 1
    for row in sorted(history_rows or [], key=lambda r: r["event"]):
        if paused.get(row["event"], set()) & PAUSE_CHIPS:
            continue
        made = int(row.get("event_transfers") or 0)
        balance = max(0, balance - made)
        balance = min(FT_CAP, balance + 1)
    return balance


def _purchase_tenths(transfers):
    purchased = {}
    ordered = sorted(transfers or [], key=lambda t: t.get("time") or "")
    for transfer in ordered:
        element = transfer.get("element_in")
        cost = transfer.get("element_in_cost")
        if element is None or cost is None:
            continue
        purchased[int(element)] = int(cost)
    return purchased


def selling_price(now_price, purchase_tenths):
    now_tenths = int(round(float(now_price) * 10))
    if purchase_tenths is None:
        return now_tenths / 10.0, "current_price_no_purchase_history"
    if now_tenths <= purchase_tenths:
        return now_tenths / 10.0, "half_profit_from_public_transfer"
    kept = purchase_tenths + (now_tenths - purchase_tenths) // 2
    return kept / 10.0, "half_profit_from_public_transfer"


def _valid_xi(players):
    counts = {}
    for player in players:
        counts[player["position"]] = counts.get(player["position"], 0) + 1
    return (
        counts.get(1) == 1
        and 3 <= counts.get(2, 0) <= 5
        and 2 <= counts.get(3, 0) <= 5
        and 1 <= counts.get(4, 0) <= 3
        and len(players) == 11
    )


def suggest_xi(squad):
    """Highest total 5-gameweek xP eleven that is a legal formation.

    Captain is the highest next-gameweek xP inside that eleven. Percentile
    scores are not comparable across positions, so they are not used here.
    """
    goalkeepers = [p for p in squad if p["position"] == 1]
    outfield = [p for p in squad if p["position"] != 1]
    best = None
    best_key = None
    for keeper in goalkeepers:
        for benched in combinations(outfield, 3):
            benched_ids = {p["id"] for p in benched}
            xi = [keeper] + [p for p in outfield if p["id"] not in benched_ids]
            if not _valid_xi(xi):
                continue
            total = sum(p["xp"] for p in xi)
            key = (total, sum(p["xp_next"] for p in xi), -min(p["id"] for p in xi))
            if best_key is None or key > best_key:
                best_key = key
                best = xi
    if not best:
        return [], [], None, None
    ordered = sorted(best, key=lambda p: (p["position"], -p["xp"]))
    captain = max(best, key=lambda p: (p["xp_next"], p["xp"], -p["id"]))
    others = [p for p in best if p["id"] != captain["id"]]
    vice = max(others, key=lambda p: (p["xp_next"], p["xp"], -p["id"])) if others else None
    bench = [p for p in squad if p["id"] not in {q["id"] for q in best}]
    bench.sort(key=lambda p: (p["position"] != 1, -p["xp"]))
    return ordered, bench, captain, vice


def suggest_transfers(squad, pool, bank, per_position=8):
    """Best single replacement in each position, inside the estimated budget and the 3-per-club rule."""
    owned = {p["id"] for p in squad}
    by_position = {1: [], 2: [], 3: [], 4: []}
    for outgoing in squad:
        club_counts = {}
        for other in squad:
            if other["id"] == outgoing["id"]:
                continue
            club_counts[other["team"]] = club_counts.get(other["team"], 0) + 1
        budget = outgoing["selling_price_estimate"] + bank
        for incoming in pool:
            if incoming["id"] in owned or incoming["position"] != outgoing["position"]:
                continue
            if incoming.get("status") == "u":
                continue
            price = incoming.get("price")
            if price is None or price > budget + 1e-9:
                continue
            if club_counts.get(incoming["team"], 0) >= 3:
                continue
            by_position[outgoing["position"]].append({
                "out_id": outgoing["id"],
                "out_name": outgoing["name"],
                "out_team": outgoing.get("team_short"),
                "in_id": incoming["id"],
                "in_name": incoming["name"],
                "in_team": incoming.get("team_short"),
                "position": outgoing["position"],
                "price_in": price,
                "selling_price_estimate": outgoing["selling_price_estimate"],
                "selling_price_basis": outgoing["selling_price_basis"],
                "cost": round(price - outgoing["selling_price_estimate"], 1),
                "bank_after": round(bank - (price - outgoing["selling_price_estimate"]), 1),
                "xp_delta": round(incoming["xp"] - outgoing["xp"], 4),
                "xp_next_delta": round(incoming["xp_next"] - outgoing["xp_next"], 4),
                "score_delta": round((incoming.get("score") or 0) - (outgoing.get("score") or 0), 4),
            })
    ranked = {}
    for position, options in by_position.items():
        options = [row for row in options if row["xp_delta"] > 0]
        options.sort(key=lambda row: (-row["xp_delta"], -row["xp_next_delta"], row["in_id"]))
        ranked[str(position)] = options[:per_position]
    return ranked


def build_team_document(board, bundle, generated_at, team_id):
    players = {p["id"]: p for p in board.get("players") or []}
    history_rows = (bundle.get("history") or {}).get("current") or []
    chips = (bundle.get("history") or {}).get("chips") or []
    transfers = bundle.get("transfers") or []
    picks_payload = bundle.get("picks") or {}
    picks = picks_payload.get("picks") or []
    entry = bundle.get("entry") or {}
    picks_gw = bundle.get("gameweek")
    last_played = max((row["event"] for row in history_rows), default=0)
    planning = last_played + 1 if history_rows else (picks_gw or 1)

    if picks_gw == planning:
        hist = picks_payload.get("entry_history") or {}
    elif history_rows:
        hist = max(history_rows, key=lambda row: row["event"])
    else:
        hist = picks_payload.get("entry_history") or {}
    bank = int(hist.get("bank") or 0) / 10.0
    value = int(hist.get("value") or 0) / 10.0

    free_transfers = estimate_free_transfers(history_rows, chips)
    already = sum(1 for transfer in transfers if transfer.get("event") == planning)
    free_transfers = max(0, free_transfers - already)

    purchases = _purchase_tenths(transfers)
    squad = []
    for pick in picks:
        element = int(pick["element"])
        info = players.get(element, {})
        price = info.get("price")
        if price is None:
            sell, basis = None, "unknown"
        else:
            sell, basis = selling_price(price, purchases.get(element))
        squad.append({
            "id": element,
            "name": info.get("name"),
            "team": info.get("team"),
            "team_short": info.get("team_short"),
            "position": info.get("position") or pick.get("element_type"),
            "price": price,
            "selling_price_estimate": sell,
            "selling_price_basis": basis,
            "xp": info.get("xp") or 0,
            "xp_next": info.get("xp_next") or 0,
            "expected_minutes": info.get("expected_minutes"),
            "score": info.get("score"),
            "rank": info.get("rank"),
            "slot": pick.get("position"),
            "is_captain": bool(pick.get("is_captain")),
            "is_vice_captain": bool(pick.get("is_vice_captain")),
            "in_current_xi": (pick.get("position") or 99) <= 11,
            "status": info.get("status"),
        })

    xi, bench, captain, vice = suggest_xi(squad)
    transfer_pool = list(players.values())
    suggestions = suggest_transfers(squad, transfer_pool, bank)

    def brief(player):
        if not player:
            return None
        return {
            "id": player["id"],
            "name": player["name"],
            "team_short": player.get("team_short"),
            "position": player["position"],
            "xp": player["xp"],
            "xp_next": player["xp_next"],
        }

    return {
        "schema_version": 1,
        "generated_at": generated_at,
        "team_id": team_id,
        "team_name": entry.get("name"),
        "picks_gameweek": picks_gw,
        "planning_gameweek": planning,
        "bank": bank,
        "team_value": value,
        "squad_value_implied": round(value - bank, 1),
        "team_value_note": "team_value is the public entry history figure and includes the bank. squad_value_implied subtracts the bank.",
        "free_transfers_estimate": free_transfers,
        "free_transfers_note": (
            "Estimated from public gameweek history. One free transfer accrues each gameweek, "
            "unused ones carry over up to 5, and a wildcard or free hit keeps the banked transfers "
            "without accruing another that week. Transfers already made for the planning gameweek are deducted."
        ),
        "selling_prices": "ESTIMATE",
        "selling_price_note": SELLING_NOTE,
        "squad": squad,
        "suggested_xi": [brief(player) for player in xi],
        "suggested_bench": [brief(player) for player in bench],
        "captain": brief(captain),
        "vice_captain": brief(vice),
        "xi_note": (
            "The suggested XI maximises summed next-5-gameweek xP under the formation rules "
            "(1 goalkeeper, 3-5 defenders, 2-5 midfielders, 1-3 forwards). "
            "Captain is the highest next-gameweek xP in that XI."
        ),
        "transfers": suggestions,
        "current_gameweek": board.get("current_gameweek"),
        "board_generated_at": board.get("generated_at"),
    }
