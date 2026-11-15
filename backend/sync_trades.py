from datetime import datetime, timezone
import requests
from sqlalchemy.dialects.postgresql import insert
from database import SessionLocal, League, Trade

# Sleeper files every offseason transaction under week 1 (there's no week
# 0), so 1-18 covers a full season including its offseason and playoffs.
WEEKS = range(1, 19)

def ms_to_datetime(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc) if ms else None

def trade_row(league_id, t):
    return {
        "trade_id": t["transaction_id"],
        "league_id": league_id,
        "source": "sleeper",
        "status": "complete",
        "week": t.get("leg"),
        "roster_ids": t.get("roster_ids") or [],
        "proposer_roster_id": None,
        "adds": t.get("adds") or {},
        "drops": t.get("drops") or {},
        # Sleeper sends season as a string ("2026") and a null league_id on
        # every pick - normalized to just the fields the app uses.
        "draft_picks": [
            {
                "season": int(p["season"]),
                "round": p["round"],
                "roster_id": p["roster_id"],
                "previous_owner_id": p["previous_owner_id"],
                "owner_id": p["owner_id"],
            }
            for p in (t.get("draft_picks") or [])
        ],
        "waiver_budget": t.get("waiver_budget") or [],
        "created_at": ms_to_datetime(t.get("created")),
        "completed_at": ms_to_datetime(t.get("status_updated")),
    }

def sync_trades():
    """Every completed trade from every league, current and historical
    seasons alike. Sleeper's transactions endpoint also returns waiver,
    free agent and commissioner moves, which are skipped, as are failed
    trades. Upserted by Sleeper's transaction_id, so a rerun just refreshes
    the same rows - a completed trade never changes on Sleeper's side."""
    db = SessionLocal()
    total = 0
    try:
        leagues = db.query(League).all()

        for league in leagues:
            rows = {}
            for week in WEEKS:
                resp = requests.get(
                    f"https://api.sleeper.app/v1/league/{league.league_id}/transactions/{week}", timeout=20
                )
                if resp.status_code != 200:
                    print(f"{league.league_id} week {week}: request failed ({resp.status_code})")
                    continue
                for t in resp.json() or []:
                    if t.get("type") == "trade" and t.get("status") == "complete":
                        # Keyed by id so a trade that ever showed up under two
                        # weeks can't put the same key in one upsert twice,
                        # which Postgres rejects outright.
                        rows[t["transaction_id"]] = trade_row(league.league_id, t)

            if rows:
                stmt = insert(Trade).values(list(rows.values()))
                stmt = stmt.on_conflict_do_update(
                    index_elements=["trade_id"],
                    set_={
                        col: stmt.excluded[col]
                        for col in ("week", "roster_ids", "adds", "drops", "draft_picks",
                                    "waiver_budget", "created_at", "completed_at")
                    },
                )
                db.execute(stmt)
                db.commit()

            total += len(rows)
            print(f"{league.league_id} ({league.season} {league.name}): {len(rows)} trades")

        print(f"Synced {total} trades")
    except Exception as e:
        db.rollback()
        print(f"Error: {e}")
    finally:
        db.close()

if __name__ == "__main__":
    sync_trades()
