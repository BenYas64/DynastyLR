import json
import time
import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import requests
from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import func, or_
from sqlalchemy.orm import Session
from database import get_db, Player, Stat, Projection, User, League, Roster, LeagueUser, Matchup, BracketMatchup, DraftPick, PlayerValue, TeamBye, TradedPick, Trade
from scoring import scoring_expression, NON_STAT_COLUMNS, position_week_par, replacement_starter_counts, rescaled_trade_values, is_current_season

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/")
def root():
    return {"message": "Fantasy Football API is running"}

@app.get("/players/by-ids")
def get_players_by_ids(ids: str, db: Session = Depends(get_db)):
    id_list = [i for i in ids.split(",") if i]
    if not id_list:
        return []
    return db.query(Player).filter(Player.player_id.in_(id_list)).all()

@app.get("/users/by-ids")
def get_users_by_ids(ids: str, db: Session = Depends(get_db)):
    """Global user lookup, unscoped to any one league's membership - unlike
    /league/{league_id}/users (which only returns that league's own
    LeagueUser rows), this resolves a user_id regardless of whether they're
    a recorded member there. Needed for draft_picks.picked_by: a roster
    seat can change hands across seasons, so a pick's picked_by can
    legitimately point to someone who was never a member of THAT specific
    historical league/season."""
    id_list = [i for i in ids.split(",") if i]
    if not id_list:
        return []
    return db.query(User).filter(User.user_id.in_(id_list)).all()

# FLEX-type roster slots don't literally match a player's fantasy_positions
# (e.g. no player is tagged "FLEX"), so they're expanded to the positions
# eligible to fill them.
FLEX_ELIGIBLE_POSITIONS = {
    "FLEX": ["RB", "WR", "TE"],
    "SUPER_FLEX": ["QB", "RB", "WR", "TE"],
    "WRRB_FLEX": ["WR", "RB"],
    "REC_FLEX": ["WR", "TE"],
    "IDP_FLEX": ["DL", "LB", "DB"],
}

def eligible_positions_for_roster(roster_positions):
    eligible = set()
    for slot in roster_positions:
        eligible.update(FLEX_ELIGIBLE_POSITIONS.get(slot, [slot]))
    return eligible

def player_to_dict(player):
    return {c.name: getattr(player, c.name) for c in Player.__table__.columns}

CACHE_TTL_SECONDS = 3600
_points_cache = {}
_position_rank_cache = {}
_par_cache = {}
_value_cache = {}

def season_points(db, league, season):
    """Per-player summed points for the season. Cached in-process, since stats only
    change on sync (weekly) and this is the same aggregation query behind every
    browse/sort request - recomputing it live on every page view is what drained
    the DB's I/O budget last time."""
    cache_key = (league.league_id if league else None, season)
    cached = _points_cache.get(cache_key)
    now = time.time()
    if cached and now - cached["computed_at"] < CACHE_TTL_SECONDS:
        return cached["points"]

    rows = (
        db.query(Stat.player_id, func.sum(scoring_expression(league)).label("points"))
        .filter(Stat.season == season, Stat.season_type == "regular")
        .group_by(Stat.player_id)
        .all()
    )
    points = {player_id: pts or 0 for player_id, pts in rows}
    _points_cache[cache_key] = {"computed_at": now, "points": points}
    return points

_participation_cache = {}

def season_participation(db, season):
    """Per-player count of weeks with gp==1 (real recorded participation,
    any position - gp is the one field that reliably flips to 1 whenever a
    player actually produced stats that week, checked across QB/RB/WR/TE/K/
    DEF) for the season, plus the raw per-(player,week) gp lookup. Cached
    the same way as season_points. Used for the players page's per-game-
    average toggle: a week with no real participation (OUT, IR, 0% snaps,
    or a bye - all indistinguishable here, see TeamBye for the one place
    that distinction actually matters) doesn't count as a game played."""
    cached = _participation_cache.get(season)
    now = time.time()
    if cached and now - cached["computed_at"] < CACHE_TTL_SECONDS:
        return cached["games_played"], cached["gp_by_week"]

    rows = (
        db.query(Stat.player_id, Stat.week, Stat.gp)
        .filter(Stat.season == season, Stat.season_type == "regular", Stat.week != 18)
        .all()
    )
    games_played = {}
    gp_by_week = {}
    for player_id, week, gp in rows:
        if gp == 1:
            games_played[player_id] = games_played.get(player_id, 0) + 1
        gp_by_week[(player_id, week)] = gp
    _participation_cache[season] = {"computed_at": now, "games_played": games_played, "gp_by_week": gp_by_week}
    return games_played, gp_by_week

def position_week_ranks(db, league, season, position):
    """Per-player weekly rank at `position` for the season (1 = highest score that
    week), using the league's scoring. Cached per (league, season, position) since
    the same rank table serves every player at that position - one query computes
    it for everyone, rather than a query per player-detail-page view."""
    cache_key = (league.league_id if league else None, season, position)
    cached = _position_rank_cache.get(cache_key)
    now = time.time()
    if cached and now - cached["computed_at"] < CACHE_TTL_SECONDS:
        return cached["ranks"]

    rank_col = func.rank().over(partition_by=Stat.week, order_by=scoring_expression(league).desc())
    rows = (
        db.query(Stat.player_id, Stat.week, rank_col.label("rank"))
        .join(Player, Player.player_id == Stat.player_id)
        .filter(Stat.season == season, Stat.season_type == "regular", Player.position == position)
        .all()
    )
    ranks = {}
    for player_id, week, rank in rows:
        ranks.setdefault(player_id, {})[week] = rank
    _position_rank_cache[cache_key] = {"computed_at": now, "ranks": ranks}
    return ranks

def cached_position_week_par(db, league, season, position, num_teams_override=None):
    """Same caching shape as position_week_ranks, for
    scoring.position_week_par - keyed by league too (unlike ranks, PAR
    depends on the league's scoring AND roster construction, not just
    scoring), and by num_teams_override too so a real-league lookup and a
    fixed-team-count lookup for the same league/season/position never
    collide in the cache. Caps at last_complete_week(season) (None, i.e. no
    cap, for a season that isn't the live one) so a player isn't credited
    PAR for the in-progress week before it's final - same reasoning as
    /weekly-scores. Not part of the cache key: the 1-hour TTL already
    covers the tiny staleness window right at a week's Tuesday 1am cutover."""
    cache_key = (league.league_id if league else None, season, position, num_teams_override)
    cached = _par_cache.get(cache_key)
    now = time.time()
    if cached and now - cached["computed_at"] < CACHE_TTL_SECONDS:
        return cached["par"]

    max_week = last_complete_week(season)
    par = position_week_par(db, league, season, position, num_teams_override=num_teams_override, max_week=max_week)
    _par_cache[cache_key] = {"computed_at": now, "par": par}
    return par

def cached_rescaled_trade_values(db, league, is_dynasty, value_ppr, value_tep):
    """Same caching shape as cached_position_week_par, for
    scoring.rescaled_trade_values - keyed by league (roster shape and
    size), dynasty vs. redraft, and the ppr/tep slice, since all four
    change which FantasyCalc values get pulled and how they're rebaselined."""
    cache_key = (league.league_id if league else None, is_dynasty, value_ppr, value_tep)
    cached = _value_cache.get(cache_key)
    now = time.time()
    if cached and now - cached["computed_at"] < CACHE_TTL_SECONDS:
        return cached["values"]

    values = rescaled_trade_values(db, league, is_dynasty, value_ppr, value_tep)
    _value_cache[cache_key] = {"computed_at": now, "values": values}
    return values

@app.get("/players/browse")
def browse_players(
    q: str = "",
    league_id: str | None = None,
    available_only: bool = False,
    season: int = 2026,
    position: str | None = None,
    team: str | None = None,
    injury_status: str | None = None,
    sort_by: str = "points",
    sort_dir: str = "desc",
    limit: int = 50,
    offset: int = 0,
    db: Session = Depends(get_db),
):
    limit = max(1, min(limit, 200))
    league = db.query(League).filter(League.league_id == league_id).first() if league_id else None

    query = db.query(Player).filter(Player.active == True)

    if q:
        query = query.filter(Player.full_name.ilike(f"%{q}%"))

    if league and league.roster_positions:
        eligible = eligible_positions_for_roster(json.loads(league.roster_positions))
        if eligible:
            query = query.filter(or_(*[Player.fantasy_positions.ilike(f'%"{pos}"%') for pos in eligible]))

    if position:
        positions = [p for p in position.split(",") if p]
        if positions:
            query = query.filter(Player.position.in_(positions))

    if team:
        teams = [t for t in team.split(",") if t]
        if teams:
            query = query.filter(Player.team.in_(teams))

    if injury_status:
        # "Active" isn't a real stored value - it's NULL or '' in the
        # column, same fallback the player detail view already displays.
        statuses = [s for s in injury_status.split(",") if s]
        conditions = []
        real_statuses = [s for s in statuses if s != "Active"]
        if "Active" in statuses:
            conditions.append(or_(Player.injury_status.is_(None), Player.injury_status == ""))
        if real_statuses:
            conditions.append(Player.injury_status.in_(real_statuses))
        if conditions:
            query = query.filter(or_(*conditions))

    if available_only and league_id:
        rosters = db.query(Roster).filter(Roster.league_id == league_id).all()
        rostered_ids = set()
        for r in rosters:
            if r.players:
                rostered_ids.update(r.players)
        if rostered_ids:
            query = query.filter(Player.player_id.notin_(rostered_ids))

    candidates = query.all()

    points = season_points(db, league, season)

    # Same rescaled values shown on the player detail/draft pages (see
    # scoring.rescaled_trade_values) - computed once for every candidate
    # here so both the table and the sort-by-value/rank options use the
    # same numbers, not FantasyCalc's raw scale.
    value_ppr = league.value_ppr if league and league.value_ppr is not None else 0.5
    value_tep = league.value_tep if league and league.value_tep is not None else 0.0
    include_dynasty = bool(league and league.league_type == "dynasty")

    redraft_values = cached_rescaled_trade_values(db, league, False, value_ppr, value_tep)
    dynasty_values = cached_rescaled_trade_values(db, league, True, value_ppr, value_tep) if include_dynasty else {}

    value_rows = db.query(PlayerValue.player_id, PlayerValue.is_dynasty, PlayerValue.position_rank).filter(
        PlayerValue.ppr == value_ppr, PlayerValue.tep == value_tep,
    ).all()
    redraft_ranks = {player_id: rank for player_id, is_dynasty, rank in value_rows if not is_dynasty}
    dynasty_ranks = {player_id: rank for player_id, is_dynasty, rank in value_rows if is_dynasty}

    # One position_week_par call per distinct position among the
    # candidates, not one per player - same batching get_points_above_
    # replacement_totals already uses for the draft page. Empty (no PAR)
    # for any position it doesn't cover (K/DEF/IDP) or with no league
    # selected (replacement level needs a league's roster_positions).
    positions_present = {p.position for p in candidates if p.position}
    par_by_position = {pos: cached_position_week_par(db, league, season, pos) for pos in positions_present}

    def player_par(p):
        weekly = par_by_position.get(p.position, {}).get(p.player_id)
        return sum(weekly.values()) if weekly else None

    # Per-game averages for the points/PAR columns' total-vs-average
    # toggle. Points-per-game divides by games_played (any week with
    # gp==1, any position) - OUT/IR/0%-snaps/bye all look identical in the
    # data (see season_participation) so they're excluded uniformly, same
    # grouping the user wants for this average. PAR-per-game instead wants
    # every week counted except a real bye, injured or not - the one place
    # that distinction needs TeamBye's real schedule data rather than the
    # Stat table alone, and only it needs last_complete_week's cap (points
    # itself, and games_played, already only ever contain weeks that have
    # actually happened).
    games_played, gp_by_week = season_participation(db, season)
    team_byes = dict(db.query(TeamBye.team, TeamBye.week).filter(TeamBye.season == season).all())
    complete_week = last_complete_week(season)
    par_max_week = max(complete_week if complete_week is not None else 17, 0)

    def par_games_count(p):
        count = par_max_week
        bye = team_byes.get(p.team)
        # Only exclude the bye if the player's own data agrees they didn't
        # play it - Player.team is current, not historical, so a traded
        # player's resolved "bye" can be wrong; when it is, their real
        # stats for that week say so and it's left in the count instead.
        if bye is not None and bye <= par_max_week and gp_by_week.get((p.player_id, bye)) != 1:
            count -= 1
        return count

    def points_avg(p):
        gp_count = games_played.get(p.player_id, 0)
        return (points.get(p.player_id, 0) or 0) / gp_count if gp_count > 0 else None

    def par_avg(p):
        par_total = player_par(p)
        if par_total is None:
            return None
        count = par_games_count(p)
        return par_total / count if count > 0 else None

    # A missing rank/PAR/average sorts as worse than every real one in
    # both directions (last under ascending "best first", first under
    # descending "worst first").
    SORT_KEYS = {
        "points": lambda p: points.get(p.player_id, 0) or 0,
        "age": lambda p: p.age if p.age is not None else -1,
        "par": lambda p: player_par(p) if player_par(p) is not None else -999999,
        "points_avg": lambda p: points_avg(p) if points_avg(p) is not None else -999999,
        "par_avg": lambda p: par_avg(p) if par_avg(p) is not None else -999999,
        "redraft_value": lambda p: redraft_values.get(p.player_id, 0) or 0,
        "redraft_rank": lambda p: redraft_ranks.get(p.player_id) or 999999,
        "dynasty_value": lambda p: dynasty_values.get(p.player_id, 0) or 0,
        "dynasty_rank": lambda p: dynasty_ranks.get(p.player_id) or 999999,
    }
    sort_key = SORT_KEYS.get(sort_by, SORT_KEYS["points"])
    ranked = sorted(candidates, key=sort_key, reverse=(sort_dir != "asc"))

    total = len(ranked)
    page = []
    for player in ranked[offset:offset + limit]:
        data = player_to_dict(player)
        data["points"] = points.get(player.player_id, 0)
        data["par"] = player_par(player)
        data["points_avg"] = points_avg(player)
        data["par_avg"] = par_avg(player)
        data["redraft_value"] = redraft_values.get(player.player_id)
        data["redraft_position_rank"] = redraft_ranks.get(player.player_id)
        data["dynasty_value"] = dynasty_values.get(player.player_id) if include_dynasty else None
        data["dynasty_position_rank"] = dynasty_ranks.get(player.player_id) if include_dynasty else None
        page.append(data)

    return {"total": total, "players": page}

@app.get("/players/filter-options")
def get_player_filter_options(league_id: str | None = None, db: Session = Depends(get_db)):
    """Distinct position/team/injury-status values actually present among
    active players, for the players page's filter dropdowns - computed
    live rather than hardcoded, since guessing team abbreviations (a
    relocated franchise, a legacy code like 'OAK' still on old rows) or
    every position Sleeper tracks (offensive line splits, IDP, etc.) is
    exactly the kind of thing that quietly goes stale. With a league_id,
    positions is further narrowed to that league's actual starter-eligible
    positions (same eligible_positions_for_roster rule /players/browse
    itself filters by) - no point offering a position in the dropdown that
    the browse results can never contain for that league."""
    positions = sorted(p for (p,) in db.query(Player.position).filter(Player.active == True, Player.position.isnot(None)).distinct().all() if p)
    teams = sorted(t for (t,) in db.query(Player.team).filter(Player.active == True, Player.team.isnot(None)).distinct().all() if t)
    statuses = sorted(s for (s,) in db.query(Player.injury_status).filter(Player.active == True, Player.injury_status.isnot(None)).distinct().all() if s)

    league = db.query(League).filter(League.league_id == league_id).first() if league_id else None
    if league and league.roster_positions:
        eligible = eligible_positions_for_roster(json.loads(league.roster_positions))
        if eligible:
            positions = [p for p in positions if p in eligible]

    return {"positions": positions, "teams": teams, "injury_statuses": statuses}

@app.get("/players/values")
def get_player_values(ids: str, league_id: str | None = None, db: Session = Depends(get_db)):
    """Bulk redraft/dynasty trade value lookup, same resolution rules as
    get_player()'s value fields below - built for pages like the rookie
    draft columns that need this for dozens of players in one request
    instead of one request per player. Registered before /players/{player_id}
    so "values" isn't swallowed as a player_id, same reason /players/browse is."""
    id_list = [i for i in ids.split(",") if i]
    if not id_list:
        return {}

    league = db.query(League).filter(League.league_id == league_id).first() if league_id else None
    value_ppr = league.value_ppr if league and league.value_ppr is not None else 0.5
    value_tep = league.value_tep if league and league.value_tep is not None else 0.0
    include_dynasty = bool(league and league.league_type == "dynasty")

    # redraft_value/dynasty_value are this league's own rebaselined scale
    # (see scoring.rescaled_trade_values), not FantasyCalc's raw number -
    # position_rank is untouched, still FantasyCalc's own per-position rank.
    redraft_values = cached_rescaled_trade_values(db, league, False, value_ppr, value_tep)
    dynasty_values = cached_rescaled_trade_values(db, league, True, value_ppr, value_tep) if include_dynasty else {}

    rows = db.query(PlayerValue).filter(
        PlayerValue.player_id.in_(id_list),
        PlayerValue.ppr == value_ppr,
        PlayerValue.tep == value_tep,
    ).all()

    result = {
        player_id: {
            "redraft_value": None, "redraft_position_rank": None,
            "dynasty_value": None, "dynasty_position_rank": None,
        }
        for player_id in id_list
    }
    for row in rows:
        entry = result[row.player_id]
        if not row.is_dynasty:
            entry["redraft_value"] = redraft_values.get(row.player_id)
            entry["redraft_position_rank"] = row.position_rank
        elif include_dynasty:
            entry["dynasty_value"] = dynasty_values.get(row.player_id)
            entry["dynasty_position_rank"] = row.position_rank
    return result

@app.get("/players/{player_id}")
def get_player(player_id: str, league_id: str | None = None, db: Session = Depends(get_db)):
    player = db.query(Player).filter(Player.player_id == player_id).first()
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    stats = db.query(Stat).filter(Stat.player_id == player_id).order_by(
        Stat.season.desc(), Stat.week.desc()
    ).all()

    # Which of the 18 FantasyCalc slices (see player_values) to show -
    # the calling league's own value_ppr/value_tep if it has one set, else
    # a reasonable default (half-PPR, no TEP) so this still works without
    # a league in context. Redraft always shows; dynasty only shows
    # additionally when the league is actually a dynasty league.
    league = db.query(League).filter(League.league_id == league_id).first() if league_id else None
    value_ppr = league.value_ppr if league and league.value_ppr is not None else 0.5
    value_tep = league.value_tep if league and league.value_tep is not None else 0.0

    def value_for(is_dynasty):
        return db.query(PlayerValue).filter(
            PlayerValue.player_id == player_id,
            PlayerValue.is_dynasty == is_dynasty,
            PlayerValue.ppr == value_ppr,
            PlayerValue.tep == value_tep,
        ).first()

    redraft = value_for(False)
    dynasty = value_for(True) if league and league.league_type == "dynasty" else None

    # redraft_value/dynasty_value are this league's own rebaselined scale
    # (see scoring.rescaled_trade_values), not FantasyCalc's raw number -
    # position_rank is untouched, still FantasyCalc's own per-position rank.
    redraft_value = cached_rescaled_trade_values(db, league, False, value_ppr, value_tep).get(player_id) if redraft else None
    dynasty_value = cached_rescaled_trade_values(db, league, True, value_ppr, value_tep).get(player_id) if dynasty else None

    return {
        "player": player,
        "stats": stats,
        "redraft_value": redraft_value,
        "redraft_position_rank": redraft.position_rank if redraft else None,
        "dynasty_value": dynasty_value,
        "dynasty_position_rank": dynasty.position_rank if dynasty else None,
    }

@app.get("/league/{league_id}/players/{player_id}/weekly-rank/{season}")
def get_weekly_rank(league_id: str, player_id: str, season: int, db: Session = Depends(get_db)):
    league = db.query(League).filter(League.league_id == league_id).first()
    if not league:
        raise HTTPException(status_code=404, detail="League not found")
    player = db.query(Player).filter(Player.player_id == player_id).first()
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    if not player.position:
        return {}
    ranks = position_week_ranks(db, league, season, player.position)
    return ranks.get(player_id, {})

@app.get("/league/{league_id}/players/{player_id}/points-above-replacement/{season}")
def get_points_above_replacement(league_id: str, player_id: str, season: int, db: Session = Depends(get_db)):
    """Per-week points above replacement for this player, under this
    league's actual scoring and roster construction - see
    scoring.position_week_par for the methodology."""
    league = db.query(League).filter(League.league_id == league_id).first()
    if not league:
        raise HTTPException(status_code=404, detail="League not found")
    player = db.query(Player).filter(Player.player_id == player_id).first()
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    if not player.position:
        return {}
    par = cached_position_week_par(db, league, season, player.position)
    return par.get(player_id, {})

@app.get("/league/{league_id}/players/points-above-replacement-totals/{season}")
def get_points_above_replacement_totals(league_id: str, season: int, ids: str, db: Session = Depends(get_db)):
    """Bulk season-total PAR for a list of players, reusing the same
    per-position cache (one query per distinct position among `ids`, not
    one per player) - built for the draft page's rookie-class columns,
    which need this for dozens of players at once. Fixed at a 12-team
    replacement baseline (not this league's own total_rosters) so PAR
    stays comparable across draft classes even though WCXC Dynasty itself
    grew from 10 to 12 teams partway through - see
    scoring.position_week_par's docstring."""
    league = db.query(League).filter(League.league_id == league_id).first()
    if not league:
        raise HTTPException(status_code=404, detail="League not found")
    id_list = [i for i in ids.split(",") if i]
    if not id_list:
        return {}

    positions = dict(db.query(Player.player_id, Player.position).filter(Player.player_id.in_(id_list)).all())
    par_by_position = {}
    totals = {}
    for player_id in id_list:
        position = positions.get(player_id)
        if not position:
            totals[player_id] = 0.0
            continue
        if position not in par_by_position:
            par_by_position[position] = cached_position_week_par(db, league, season, position, num_teams_override=12)
        totals[player_id] = sum(par_by_position[position].get(player_id, {}).values())
    return totals

@app.get("/league/{league_id}/players/points-above-replacement-rank/{season}")
def get_points_above_replacement_rank(league_id: str, season: int, ids: str, db: Session = Depends(get_db)):
    """Overall PAR rank for a season, combined across every PAR-eligible
    position (QB/RB/WR/TE together, not within one position) - lets the
    draft page color a pick by how many other draftable players that
    season's PAR actually outscored, not an arbitrary rate cutoff. A
    player with no PAR data at all that season (never recorded a stat at
    any of those positions) gets no rank, i.e. below everyone who has one.
    Same fixed 12-team baseline as the totals endpoint above, for the same
    cross-draft-class comparability reason."""
    league = db.query(League).filter(League.league_id == league_id).first()
    if not league:
        raise HTTPException(status_code=404, detail="League not found")
    id_list = [i for i in ids.split(",") if i]
    if not id_list:
        return {}

    totals = []
    for position in replacement_starter_counts(league):
        par = cached_position_week_par(db, league, season, position, num_teams_override=12)
        totals.extend((player_id, sum(weekly.values())) for player_id, weekly in par.items())
    totals.sort(key=lambda t: t[1], reverse=True)

    rank = {player_id: i + 1 for i, (player_id, _) in enumerate(totals)}
    return {player_id: rank.get(player_id) for player_id in id_list}

@app.get("/league/{league_id}/players/{player_id}/stat-breakdown/{week}")
def get_stat_breakdown(league_id: str, player_id: str, week: int, db: Session = Depends(get_db)):
    league = db.query(League).filter(League.league_id == league_id).first()
    if not league:
        raise HTTPException(status_code=404, detail="League not found")

    stat = db.query(Stat).filter(
        Stat.player_id == player_id, Stat.season == league.season, Stat.week == week, Stat.season_type == "regular"
    ).first()

    # No actual stat line yet (upcoming/in-progress week) - fall back to the
    # projection so the breakdown popup still has something to show.
    projected = False
    source = stat
    if not source:
        source = db.query(Projection).filter(
            Projection.player_id == player_id, Projection.season == league.season,
            Projection.week == week, Projection.season_type == "regular",
        ).first()
        projected = source is not None

    if not source:
        return {"total": 0, "breakdown": [], "projected": False}

    scoring_settings = json.loads(league.scoring_settings) if league.scoring_settings else {}

    breakdown = []
    total = 0.0
    for col in Stat.__table__.columns:
        key = col.name
        if key in NON_STAT_COLUMNS:
            continue
        weight = scoring_settings.get(key)
        value = getattr(source, key)
        if not weight or not value:
            continue
        points = value * weight
        total += points
        breakdown.append({"key": key, "value": value, "weight": weight, "points": points})

    return {"total": total, "breakdown": breakdown, "projected": projected}

@app.get("/leagues/{user_id}")
def get_leagues(user_id: str, season: int | None = None, db: Session = Depends(get_db)):
    leagues = (
        db.query(League)
        .join(LeagueUser, LeagueUser.league_id == League.league_id)
        .filter(LeagueUser.user_id == user_id)
        .all()
    )
    if season is not None:
        return [l for l in leagues if l.season == season]

    # No season given: return each league family's most recent known season,
    # rather than a hardcoded year - not every league rolls over to the new
    # season at the same time, so a fixed year would hide ones that haven't yet.
    all_leagues = db.query(League).all()
    superseded = {l.previous_league_id for l in all_leagues if l.previous_league_id}
    return [l for l in leagues if l.league_id not in superseded]

@app.get("/league/{league_id}")
def get_league(league_id: str, db: Session = Depends(get_db)):
    league = db.query(League).filter(League.league_id == league_id).first()
    if not league:
        raise HTTPException(status_code=404, detail="League not found")

    is_superseded = db.query(League).filter(League.previous_league_id == league_id).first() is not None
    return {
        **{c.name: getattr(league, c.name) for c in League.__table__.columns},
        "is_current_season": not is_superseded,
    }

def league_chain(db, league_id):
    """Every League row in the same dynasty history as `league_id` - the
    current season plus every season it rolled over from/into. Returns
    None if league_id itself doesn't exist."""
    all_leagues = db.query(League).all()
    by_id = {l.league_id: l for l in all_leagues}
    by_prev = {l.previous_league_id: l for l in all_leagues if l.previous_league_id}

    if league_id not in by_id:
        return None

    chain = {league_id: by_id[league_id]}

    cur = by_id[league_id]
    while cur.previous_league_id and cur.previous_league_id in by_id and cur.previous_league_id not in chain:
        cur = by_id[cur.previous_league_id]
        chain[cur.league_id] = cur

    cur = by_id[league_id]
    while cur.league_id in by_prev and by_prev[cur.league_id].league_id not in chain:
        cur = by_prev[cur.league_id]
        chain[cur.league_id] = cur

    return chain

@app.get("/league/{league_id}/history")
def get_league_history(league_id: str, db: Session = Depends(get_db)):
    chain = league_chain(db, league_id)
    if chain is None:
        raise HTTPException(status_code=404, detail="League not found")

    ordered = sorted(chain.values(), key=lambda l: l.season or 0, reverse=True)
    return [{"league_id": l.league_id, "season": l.season, "name": l.name} for l in ordered]

@app.get("/league/{league_id}/head-to-head")
def get_head_to_head(league_id: str, db: Session = Depends(get_db)):
    """All-time head-to-head records between rosters, across every season in
    this league's history - roster_id is the team identity (not owner_id),
    since Sleeper carries roster_id over across a season rollover but a new
    LeagueUser row gets created each season. Only counts real two-team
    matchups with a final score - a bye week (no matchup_id) or a solo/median
    entry (not exactly two rosters sharing a matchup_id) isn't a head-to-head
    game and is skipped."""
    chain = league_chain(db, league_id)
    if chain is None:
        raise HTTPException(status_code=404, detail="League not found")

    matchups = db.query(Matchup).filter(Matchup.league_id.in_(chain.keys())).all()

    games = {}
    for m in matchups:
        if m.matchup_id is None or m.points is None:
            continue
        key = (m.league_id, m.week, m.matchup_id)
        games.setdefault(key, []).append(m)

    records = {}
    for group in games.values():
        if len(group) != 2:
            continue
        a, b = group
        pair_key = frozenset((a.roster_id, b.roster_id))
        rec = records.setdefault(pair_key, {
            "wins": {a.roster_id: 0, b.roster_id: 0},
            "points": {a.roster_id: 0.0, b.roster_id: 0.0},
            "total": 0,
        })
        if a.points > 0 and b.points > 0:
            rec["total"] += 1
            rec["points"][a.roster_id] += a.points
            rec["points"][b.roster_id] += b.points
        if a.points > b.points:
            rec["wins"][a.roster_id] += 1
        elif b.points > a.points:
            rec["wins"][b.roster_id] += 1

    result = []
    for pair_key, rec in records.items():
        r1, r2 = tuple(pair_key)
        wins1, wins2 = rec["wins"][r1], rec["wins"][r2]
        if wins2 > wins1 or (wins1 == wins2 and r2 < r1):
            r1, r2, wins1, wins2 = r2, r1, wins2, wins1
        result.append({
            "roster_id_1": r1,
            "roster_id_2": r2,
            "wins_1": wins1,
            "wins_2": wins2,
            "points_1": round(rec["points"][r1], 2),
            "points_2": round(rec["points"][r2], 2),
            "total_games": rec["total"],
        })

    return result

def paired_matchups(matchups):
    """Only the Matchup rows that were part of a genuine two-team pairing
    that week - a bye (no matchup_id at all, or a lone entry not sharing
    its matchup_id with exactly one other roster - e.g. a playoff bracket
    bye round, or a Guillotine-style league where teams aren't paired up
    every week) isn't a real week for that team and is dropped. Same
    two-roster rule get_head_to_head already uses for its own records."""
    games = {}
    for m in matchups:
        if m.matchup_id is None:
            continue
        key = (m.league_id, m.week, m.matchup_id)
        games.setdefault(key, []).append(m)
    return [m for group in games.values() if len(group) == 2 for m in group]

@app.get("/league/{league_id}/weekly-scores")
def get_weekly_scores(league_id: str, db: Session = Depends(get_db)):
    """Every real individual weekly score across this league's full season
    history (same rollover chain as /head-to-head) - one row per roster per
    week with a recorded point total, playoff weeks included but a bye week
    excluded (see paired_matchups). Unlike head-to-head, this isn't about
    who won, just raw single-week production. Team name and avatar are
    resolved against THAT row's own season (LeagueUser is a new row each
    season, so a manager's current team name shouldn't be stamped onto a
    score from a season before they used it) - used for the all-time
    best/worst single-week performances list on the head-to-head page.

    The active season's schedule is synced in full up front, so weeks that
    haven't been played yet already have a Matchup row sitting at 0 points -
    those, and the week currently in progress, are excluded for whichever
    chain entry is_current_season (week > last_complete_week(season)) - or
    they'd flood the bottom-of-the-list end with fake "worst weeks" that
    are really just the future or an unfinished one."""
    chain = league_chain(db, league_id)
    if chain is None:
        raise HTTPException(status_code=404, detail="League not found")

    matchups = (
        db.query(Matchup)
        .filter(Matchup.league_id.in_(chain.keys()), Matchup.points.isnot(None), Matchup.week != 18)
        .all()
    )
    matchups = paired_matchups(matchups)

    # is_current_season runs a query of its own - resolve it once per
    # chain entry (a handful of seasons), not once per matchup row (this
    # league's full history, hundreds+ of rows), which was timing out the
    # whole request.
    is_current_by_league = {lid: is_current_season(db, l) for lid, l in chain.items()}

    def is_not_yet_complete(m):
        league = chain[m.league_id]
        if not is_current_by_league[m.league_id]:
            return False
        complete_week = last_complete_week(league.season)
        return complete_week is not None and m.week > complete_week

    matchups = [m for m in matchups if not is_not_yet_complete(m)]

    rosters = db.query(Roster).filter(Roster.league_id.in_(chain.keys())).all()
    owner_by_roster = {(r.league_id, r.roster_id): r.owner_id for r in rosters}

    user_rows = (
        db.query(LeagueUser, User.avatar)
        .outerjoin(User, User.user_id == LeagueUser.user_id)
        .filter(LeagueUser.league_id.in_(chain.keys()))
        .all()
    )
    user_by_league = {
        (lu.league_id, lu.user_id): {
            "team_name": lu.team_name,
            "display_name": lu.display_name,
            "team_avatar": lu.team_avatar,
            "avatar": avatar,
        }
        for lu, avatar in user_rows
    }

    result = []
    for m in matchups:
        owner_id = owner_by_roster.get((m.league_id, m.roster_id))
        user = user_by_league.get((m.league_id, owner_id), {})
        result.append({
            "season": chain[m.league_id].season,
            "week": m.week,
            "points": round(m.points, 2),
            "roster_id": m.roster_id,
            "team_name": user.get("team_name"),
            "display_name": user.get("display_name"),
            "team_avatar": user.get("team_avatar"),
            "avatar": user.get("avatar"),
        })

    return result

class ScoringSettingsUpdate(BaseModel):
    user_id: str
    scoring_settings: dict[str, float]

@app.put("/league/{league_id}/scoring-settings")
def update_scoring_settings(league_id: str, payload: ScoringSettingsUpdate, db: Session = Depends(get_db)):
    league = db.query(League).filter(League.league_id == league_id).first()
    if not league:
        raise HTTPException(status_code=404, detail="League not found")

    membership = db.query(LeagueUser).filter(
        LeagueUser.league_id == league_id,
        LeagueUser.user_id == payload.user_id,
    ).first()
    if not membership or not membership.commish:
        raise HTTPException(status_code=403, detail="Only the league commissioner can edit scoring settings")

    is_superseded = db.query(League).filter(League.previous_league_id == league_id).first() is not None
    if is_superseded:
        raise HTTPException(status_code=403, detail="Scoring settings for past seasons cannot be edited")

    league.scoring_settings = json.dumps(payload.scoring_settings)
    db.commit()

    # Points/rank caches are keyed by (league_id, ...) and hold up to an hour -
    # without this they'd keep serving points computed under the old settings.
    for cache in (_points_cache, _position_rank_cache):
        for key in [k for k in cache if k[0] == league_id]:
            del cache[key]

    return {"league_id": league_id, "scoring_settings": payload.scoring_settings}

VALUE_TIERS = (0, 0.5, 1.0)

LEAGUE_TYPES = ("redraft", "dynasty")

class ValueSettingsUpdate(BaseModel):
    user_id: str
    value_ppr: float
    value_tep: float
    league_type: str

@app.put("/league/{league_id}/value-settings")
def update_value_settings(league_id: str, payload: ValueSettingsUpdate, db: Session = Depends(get_db)):
    """Which FantasyCalc value slice (see player_values) this league's
    players should be shown with - defaulted from scoring_settings by
    sync_leagues.py, but a commissioner can override it here same as any
    other league setting."""
    league = db.query(League).filter(League.league_id == league_id).first()
    if not league:
        raise HTTPException(status_code=404, detail="League not found")

    membership = db.query(LeagueUser).filter(
        LeagueUser.league_id == league_id,
        LeagueUser.user_id == payload.user_id,
    ).first()
    if not membership or not membership.commish:
        raise HTTPException(status_code=403, detail="Only the league commissioner can edit value settings")

    is_superseded = db.query(League).filter(League.previous_league_id == league_id).first() is not None
    if is_superseded:
        raise HTTPException(status_code=403, detail="Value settings for past seasons cannot be edited")

    if payload.value_ppr not in VALUE_TIERS or payload.value_tep not in VALUE_TIERS:
        raise HTTPException(status_code=400, detail="value_ppr and value_tep must each be 0, 0.5, or 1")
    if payload.league_type not in LEAGUE_TYPES:
        raise HTTPException(status_code=400, detail="league_type must be 'redraft' or 'dynasty'")

    league.value_ppr = payload.value_ppr
    league.value_tep = payload.value_tep
    league.league_type = payload.league_type
    db.commit()

    return {
        "league_id": league_id,
        "value_ppr": league.value_ppr,
        "value_tep": league.value_tep,
        "league_type": league.league_type,
    }

MAX_FUTURE_DRAFT_SEASONS = 10

class FuturePicksSettingsUpdate(BaseModel):
    user_id: str
    future_draft_seasons: int

@app.put("/league/{league_id}/future-picks-settings")
def update_future_picks_settings(league_id: str, payload: FuturePicksSettingsUpdate, db: Session = Depends(get_db)):
    """How many upcoming draft classes get_future_picks shows on a roster
    page - defaulted by sync_leagues.py (3 for dynasty, 0 for redraft) but
    editable per-league same as any other commissioner setting."""
    league = db.query(League).filter(League.league_id == league_id).first()
    if not league:
        raise HTTPException(status_code=404, detail="League not found")

    membership = db.query(LeagueUser).filter(
        LeagueUser.league_id == league_id,
        LeagueUser.user_id == payload.user_id,
    ).first()
    if not membership or not membership.commish:
        raise HTTPException(status_code=403, detail="Only the league commissioner can edit this setting")

    is_superseded = db.query(League).filter(League.previous_league_id == league_id).first() is not None
    if is_superseded:
        raise HTTPException(status_code=403, detail="Settings for past seasons cannot be edited")

    if not (0 <= payload.future_draft_seasons <= MAX_FUTURE_DRAFT_SEASONS):
        raise HTTPException(status_code=400, detail=f"future_draft_seasons must be between 0 and {MAX_FUTURE_DRAFT_SEASONS}")

    league.future_draft_seasons = payload.future_draft_seasons
    db.commit()

    return {"league_id": league_id, "future_draft_seasons": league.future_draft_seasons}

# Canonical slot order the roster-positions editor writes back in. BN entries
# can sit anywhere in the array without affecting starter-slot indexing (slot
# rows are filtered out and re-derived from this only by count elsewhere), so
# placement here is purely cosmetic/ordering, not functional.
ROSTER_SLOT_ORDER = [
    "QB", "RB", "WR", "TE", "FLEX", "WRRB_FLEX", "REC_FLEX", "SUPER_FLEX",
    "K", "DEF", "BN", "DL", "LB", "DB", "IDP_FLEX",
]

class RosterPositionsUpdate(BaseModel):
    user_id: str
    positions: dict[str, int]

def reconcile_starters(old_positions, new_positions, old_starters):
    """Re-map a starters array from an old roster-slot template to a new one,
    matched by slot type (not raw index) so unrelated starters never appear to
    "slide" into a different-looking slot. Per type: existing assignments are
    kept in their original order up to the new count; a shrunk slot's excess
    players are simply dropped (they fall back to the bench automatically,
    since bench = roster players minus whoever's left in starters); a grown
    slot's new spot is filled with "0" (empty) rather than pulling a player
    into it."""
    old_starter_slots = [s for s in old_positions if s != "BN"]
    new_starter_slots = [s for s in new_positions if s != "BN"]

    old_by_type = {}
    for i, slot in enumerate(old_starter_slots):
        old_by_type.setdefault(slot, []).append(old_starters[i] if i < len(old_starters) else "0")

    consumed = {}
    new_starters = []
    for slot in new_starter_slots:
        idx = consumed.get(slot, 0)
        existing = old_by_type.get(slot, [])
        new_starters.append(existing[idx] if idx < len(existing) else "0")
        consumed[slot] = idx + 1

    return new_starters

@app.put("/league/{league_id}/roster-positions")
def update_roster_positions(league_id: str, payload: RosterPositionsUpdate, db: Session = Depends(get_db)):
    league = db.query(League).filter(League.league_id == league_id).first()
    if not league:
        raise HTTPException(status_code=404, detail="League not found")

    membership = db.query(LeagueUser).filter(
        LeagueUser.league_id == league_id,
        LeagueUser.user_id == payload.user_id,
    ).first()
    if not membership or not membership.commish:
        raise HTTPException(status_code=403, detail="Only the league commissioner can edit roster settings")

    is_superseded = db.query(League).filter(League.previous_league_id == league_id).first() is not None
    if is_superseded:
        raise HTTPException(status_code=403, detail="Roster settings for past seasons cannot be edited")

    old_positions = json.loads(league.roster_positions) if league.roster_positions else []
    new_positions = []
    for slot in ROSTER_SLOT_ORDER:
        new_positions += [slot] * max(0, int(payload.positions.get(slot, 0)))

    # Every roster's live lineup is built against this same league-wide
    # template, so all of them need remapping, not just the commissioner's.
    for roster in db.query(Roster).filter(Roster.league_id == league_id).all():
        roster.starters = reconcile_starters(old_positions, new_positions, roster.starters or [])

    # Any week that already has its own locally-set lineup (current or a
    # future week someone pre-planned) needs the same remap - a locked/past
    # week is left untouched since it's a historical record, not a plan.
    for matchup in db.query(Matchup).filter(Matchup.league_id == league_id).all():
        if matchup.starters and week_editable(db, league, matchup.week):
            old_m_starters = json.loads(matchup.starters)
            matchup.starters = json.dumps(reconcile_starters(old_positions, new_positions, old_m_starters))

    league.roster_positions = json.dumps(new_positions)
    db.commit()

    # Rescaled trade values are baselined against roster_positions'
    # starter count (see scoring.value_baseline_rank) - without this
    # they'd keep serving values computed under the old roster shape.
    for key in [k for k in _value_cache if k[0] == league_id]:
        del _value_cache[key]

    return {"league_id": league_id, "roster_positions": new_positions}

@app.get("/league/{league_id}/rosters")
def get_rosters(league_id: str, db: Session = Depends(get_db)):
    rosters = db.query(Roster).filter(Roster.league_id == league_id).all()
    return [
        {
            "roster_id": r.roster_id,
            "owner_id": r.owner_id,
            "league_id": r.league_id,
            "players": r.players or [],
            "starters": r.starters or [],
            "settings": {"wins": r.wins, "losses": r.losses, "ties": r.ties, "fpts": r.fpts},
        }
        for r in rosters
    ]

@app.get("/league/{league_id}/rostered-players")
def get_rostered_players(league_id: str, db: Session = Depends(get_db)):
    rosters = db.query(Roster).filter(Roster.league_id == league_id).all()
    player_ids = set()
    for r in rosters:
        if r.players:
            player_ids.update(r.players)
    return sorted(player_ids)

class RosterMove(BaseModel):
    user_id: str
    player_id: str

@app.post("/league/{league_id}/drop-player")
def drop_player(league_id: str, payload: RosterMove, db: Session = Depends(get_db)):
    roster = db.query(Roster).filter(
        Roster.league_id == league_id, Roster.owner_id == payload.user_id
    ).first()
    if not roster:
        raise HTTPException(status_code=404, detail="You don't have a roster in this league")

    players = list(roster.players or [])
    if payload.player_id not in players:
        raise HTTPException(status_code=400, detail="Player is not on your roster")
    players.remove(payload.player_id)
    roster.players = players
    roster.starters = ['0' if s == payload.player_id else s for s in (roster.starters or [])]
    db.commit()

    return {"players": roster.players, "starters": roster.starters}

@app.post("/league/{league_id}/add-player")
def add_player(league_id: str, payload: RosterMove, db: Session = Depends(get_db)):
    roster = db.query(Roster).filter(
        Roster.league_id == league_id, Roster.owner_id == payload.user_id
    ).first()
    if not roster:
        raise HTTPException(status_code=404, detail="You don't have a roster in this league")

    player = db.query(Player).filter(Player.player_id == payload.player_id).first()
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")

    other_rosters = db.query(Roster).filter(Roster.league_id == league_id).all()
    rostered_ids = set()
    for r in other_rosters:
        if r.players:
            rostered_ids.update(r.players)
    if payload.player_id in rostered_ids:
        raise HTTPException(status_code=400, detail="Player is already rostered in this league")

    players = list(roster.players or [])
    players.append(payload.player_id)
    roster.players = players
    db.commit()

    return {"players": roster.players, "starters": roster.starters or []}

class SlotMove(BaseModel):
    user_id: str
    week: int
    player_id: str
    slot_index: int | None = None  # index into starter slots (roster_positions minus BN); None = bench

@app.post("/league/{league_id}/set-slot")
def set_slot(league_id: str, payload: SlotMove, db: Session = Depends(get_db)):
    league = db.query(League).filter(League.league_id == league_id).first()
    if not league:
        raise HTTPException(status_code=404, detail="League not found")

    if not week_editable(db, league, payload.week):
        raise HTTPException(status_code=403, detail="This week's lineup can't be edited")

    roster = db.query(Roster).filter(
        Roster.league_id == league_id, Roster.owner_id == payload.user_id
    ).first()
    if not roster:
        raise HTTPException(status_code=404, detail="You don't have a roster in this league")
    if payload.player_id not in (roster.players or []):
        raise HTTPException(status_code=400, detail="Player is not on your roster")

    # Lineups are set independently per week (exactly like Sleeper - setting
    # week 7's lineup during week 1 doesn't touch week 1's), so the starting
    # point is that week's own row, not the live roster, if one exists yet.
    matchup = db.query(Matchup).filter(
        Matchup.league_id == league_id, Matchup.week == payload.week, Matchup.roster_id == roster.roster_id
    ).first()
    base_starters = json.loads(matchup.starters) if matchup and matchup.starters else None

    starter_slots = [p for p in json.loads(league.roster_positions or "[]") if p != "BN"]
    starters = list(base_starters) if base_starters else list(roster.starters or [])
    starters += ["0"] * (len(starter_slots) - len(starters))

    if payload.slot_index is not None:
        if not (0 <= payload.slot_index < len(starter_slots)):
            raise HTTPException(status_code=400, detail="Invalid slot")
        eligible = FLEX_ELIGIBLE_POSITIONS.get(starter_slots[payload.slot_index], [starter_slots[payload.slot_index]])
        player = db.query(Player).filter(Player.player_id == payload.player_id).first()
        player_positions = json.loads(player.fantasy_positions) if player and player.fantasy_positions else ([player.position] if player else [])
        if not any(p in eligible for p in player_positions):
            raise HTTPException(status_code=400, detail=f"Player is not eligible for {starter_slots[payload.slot_index]}")

    source_index = starters.index(payload.player_id) if payload.player_id in starters else None

    if payload.slot_index is None:
        if source_index is not None:
            starters[source_index] = "0"
    else:
        displaced = starters[payload.slot_index]
        starters[payload.slot_index] = payload.player_id
        if source_index is not None:
            # The displaced player only backfills the mover's old slot if they're
            # actually eligible for it - otherwise (e.g. a WR displaced from SFLX
            # can't legally fill a QB-only slot) they go to the bench instead.
            displaced_eligible = displaced == "0"
            if not displaced_eligible:
                displaced_player = db.query(Player).filter(Player.player_id == displaced).first()
                displaced_positions = (
                    json.loads(displaced_player.fantasy_positions)
                    if displaced_player and displaced_player.fantasy_positions
                    else ([displaced_player.position] if displaced_player else [])
                )
                source_eligible = FLEX_ELIGIBLE_POSITIONS.get(starter_slots[source_index], [starter_slots[source_index]])
                displaced_eligible = any(p in source_eligible for p in displaced_positions)
            starters[source_index] = displaced if displaced_eligible else "0"

    if matchup:
        matchup.starters = json.dumps(starters)
    else:
        matchup = Matchup(
            league_id=league_id,
            week=payload.week,
            roster_id=roster.roster_id,
            starters=json.dumps(starters),
        )
        db.add(matchup)

    # Keep the live roster mirror in sync for the current week only, since
    # other things (e.g. Sleeper-facing displays) still read it as "now".
    if payload.week == current_nfl_week():
        roster.starters = starters

    db.commit()

    return {"week": payload.week, "players": roster.players, "starters": starters}

@app.get("/league/{league_id}/matchups/{week}")
def get_matchups(league_id: str, week: int, db: Session = Depends(get_db)):
    matchups = db.query(Matchup).filter(Matchup.league_id == league_id, Matchup.week == week).all()
    return [
        {
            "roster_id": m.roster_id,
            "matchup_id": m.matchup_id,
            "points": m.points,
            "players": json.loads(m.players) if m.players else [],
        }
        for m in matchups
    ]

_nfl_state_cache = {"computed_at": 0, "week": None, "season": None}

def _refresh_nfl_state():
    now = time.time()
    if _nfl_state_cache["week"] is not None and now - _nfl_state_cache["computed_at"] < CACHE_TTL_SECONDS:
        return
    week = _nfl_state_cache["week"] or 1
    season = _nfl_state_cache["season"]
    try:
        resp = requests.get("https://api.sleeper.app/v1/state/nfl", timeout=10)
        resp.raise_for_status()
        state = resp.json()
        week = state.get("week") or week if state.get("season_type") == "regular" else 1
        # Sleeper returns season as a string ("2026") - cast so it compares
        # equal to the plain int `season` every caller passes in (an int
        # path/query param, or a literal like CURRENT_SEASON elsewhere).
        season = int(state["season"]) if state.get("season") else season
    except Exception:
        pass
    _nfl_state_cache.update({"computed_at": now, "week": week, "season": season})

def current_nfl_week():
    """Sleeper's own notion of 'what week is it right now', used to pick the
    upcoming/live matchup rather than a hardcoded or guessed week number.
    League matchups are numbered 1-18 for the regular season only, so
    Sleeper's "week" is only meaningful once season_type is "regular" -
    during preseason it's a preseason week count (e.g. week 2 of preseason)
    that doesn't correspond to any league matchup, so week 1 is used instead."""
    _refresh_nfl_state()
    return _nfl_state_cache["week"]

def current_nfl_season():
    """Sleeper's own notion of which season is live right now - same state
    current_nfl_week() reads. Lets a caller that only has a bare season
    number (not a League row) - like PAR's season param, which can be
    asked about any past draft class regardless of which league is
    currently selected - tell "the active season" apart from an already-
    complete historical one."""
    _refresh_nfl_state()
    return _nfl_state_cache["season"]

def last_complete_week(season):
    """The most recent week of `season` whose results are safe to treat as
    final - current_nfl_week() - 1, EXCEPT during the gap between Sleeper's
    own week counter ticking over (sometime Monday night/Tuesday, once
    Monday Night Football ends) and finalize_week.py's Tuesday 1am cron
    actually running recompute_season_records for that week. Sleeper's
    counter can tick over before our own finalize job has run, so for that
    narrow window the week current_nfl_week() - 1 points at isn't
    "complete" yet either.

    Returns None - no cutoff, every week is fair game - if `season` isn't
    the live season at all: an already-finished historical season has
    nothing left to wait on, and a season in the future has no weeks yet
    regardless. Used by /weekly-scores (an all-time best/worst list
    shouldn't show a week's score before it's final) and PAR (shouldn't
    credit a player for a week's production before it's final either)."""
    if season != current_nfl_season():
        return None
    week = current_nfl_week() - 1
    now_et = datetime.now(ZoneInfo("America/New_York"))
    before_tuesday_1am = now_et.weekday() == 0 or (now_et.weekday() == 1 and now_et.hour < 1)
    if before_tuesday_1am:
        week -= 1
    return week

def week_editable(db, league, week):
    """Lineups can only be edited for the live matchup in the league's current
    season - not a past/completed season, and not a week that's already been
    played. A league can be "complete" before next season's version even
    exists yet, so both signals matter, not just supersession."""
    is_superseded = db.query(League).filter(League.previous_league_id == league.league_id).first() is not None
    return (not is_superseded) and league.status != "complete" and week >= current_nfl_week()

def roster_week_snapshot(db, league, roster, week, editable):
    if not roster:
        return None
    m = db.query(Matchup).filter(
        Matchup.league_id == league.league_id, Matchup.week == week, Matchup.roster_id == roster.roster_id
    ).first()

    # Starters are set per-week independently, like Sleeper's own lineup
    # planning - a locally-set week 7 lineup sticks even while week 1 is
    # still current, so this applies whether or not the week is locked.
    week_starters = json.loads(m.starters) if m and m.starters else None
    starters = week_starters if week_starters else (roster.starters or [])

    # The player pool to pick starters from is always the live roster while
    # editable (you can only start players you currently own), but a locked
    # past week should show that week's actual historical roster instead.
    if editable:
        players = roster.players or []
    else:
        week_players = json.loads(m.players) if m and m.players else None
        players = week_players if week_players else (roster.players or [])

    return {
        "roster_id": roster.roster_id,
        "owner_id": roster.owner_id,
        "starters": starters if starters else (roster.starters or []),
        "players": players if players else (roster.players or []),
    }

# The handful of box-score numbers shown inline under each player, on top of
# their computed fantasy points - just enough to explain the score at a
# glance, not the full stat-breakdown popup's every scored category.
BOX_SCORE_COLUMNS = [
    "rec", "rec_yd", "rec_td",
    "rush_att", "rush_yd", "rush_td",
    "pass_yd", "pass_td", "pass_int",
]

def week_points_and_projections(db, league, week, player_ids):
    week_points = {}
    week_stats = {}
    if player_ids:
        rows = (
            db.query(Stat.player_id, scoring_expression(league), *[getattr(Stat, c) for c in BOX_SCORE_COLUMNS])
            .filter(
                Stat.season == league.season,
                Stat.week == week,
                Stat.season_type == "regular",
                Stat.player_id.in_(player_ids),
            )
            .all()
        )
        for row in rows:
            player_id, pts, *box = row
            week_points[player_id] = pts or 0
            week_stats[player_id] = {col: val or 0 for col, val in zip(BOX_SCORE_COLUMNS, box)}

    # Projected points fill in for players who don't have an actual stat row
    # yet (future/upcoming weeks, or a bye-week/pre-game player this week) -
    # the frontend falls back to these wherever week_points has no entry.
    week_projections = {}
    if player_ids:
        proj_rows = (
            db.query(Projection.player_id, scoring_expression(league, Projection))
            .filter(
                Projection.season == league.season,
                Projection.week == week,
                Projection.season_type == "regular",
                Projection.player_id.in_(player_ids),
            )
            .all()
        )
        week_projections = {player_id: pts or 0 for player_id, pts in proj_rows}

    return week_points, week_stats, week_projections

def matchup_payload(db, league, week, roster_id):
    my_roster = db.query(Roster).filter(
        Roster.league_id == league.league_id, Roster.roster_id == roster_id
    ).first()
    if not my_roster:
        raise HTTPException(status_code=404, detail="Roster not found")

    my_matchup = db.query(Matchup).filter(
        Matchup.league_id == league.league_id, Matchup.week == week, Matchup.roster_id == roster_id
    ).first()

    opp_roster = None
    if my_matchup and my_matchup.matchup_id is not None:
        opp_matchup = db.query(Matchup).filter(
            Matchup.league_id == league.league_id,
            Matchup.week == week,
            Matchup.matchup_id == my_matchup.matchup_id,
            Matchup.roster_id != roster_id,
        ).first()
        if opp_matchup:
            opp_roster = db.query(Roster).filter(
                Roster.league_id == league.league_id, Roster.roster_id == opp_matchup.roster_id
            ).first()

    editable = week_editable(db, league, week)
    my_json = roster_week_snapshot(db, league, my_roster, week, editable)
    opp_json = roster_week_snapshot(db, league, opp_roster, week, editable)

    # Points are computed for both rosters' full player lists (whichever
    # snapshot - historical or live - was picked above), so bench players
    # (mine and the opponent's) show a score too, not just starters.
    relevant_ids = set()
    for rj in (my_json, opp_json):
        if rj:
            relevant_ids.update(p for p in rj["players"] if p and p != '0')

    week_points, week_stats, week_projections = week_points_and_projections(db, league, week, relevant_ids)

    return {
        "week": week,
        "roster_positions": json.loads(league.roster_positions) if league.roster_positions else [],
        "my_roster": my_json,
        "opp_roster": opp_json,
        "week_points": week_points,
        "week_stats": week_stats,
        "week_projections": week_projections,
        "editable": editable,
    }

@app.get("/league/{league_id}/matchup/current")
def get_current_matchup(league_id: str, user_id: str, db: Session = Depends(get_db)):
    league = db.query(League).filter(League.league_id == league_id).first()
    if not league:
        raise HTTPException(status_code=404, detail="League not found")

    my_roster = db.query(Roster).filter(
        Roster.league_id == league_id, Roster.owner_id == user_id
    ).first()
    if not my_roster:
        raise HTTPException(status_code=404, detail="You don't have a roster in this league")

    return matchup_payload(db, league, current_nfl_week(), my_roster.roster_id)

@app.get("/league/{league_id}/matchup/{week}/{roster_id}")
def get_matchup_for_roster(league_id: str, week: int, roster_id: int, db: Session = Depends(get_db)):
    league = db.query(League).filter(League.league_id == league_id).first()
    if not league:
        raise HTTPException(status_code=404, detail="League not found")

    return matchup_payload(db, league, week, roster_id)

@app.get("/current-week")
def get_current_week():
    return {"week": current_nfl_week()}

@app.get("/league/{league_id}/roster/{roster_id}/week/{week}")
def get_roster_week(league_id: str, roster_id: int, week: int, db: Session = Depends(get_db)):
    league = db.query(League).filter(League.league_id == league_id).first()
    if not league:
        raise HTTPException(status_code=404, detail="League not found")
    roster = db.query(Roster).filter(
        Roster.league_id == league_id, Roster.roster_id == roster_id
    ).first()
    if not roster:
        raise HTTPException(status_code=404, detail="Roster not found")

    editable = week_editable(db, league, week)
    snapshot = roster_week_snapshot(db, league, roster, week, editable)

    relevant_ids = {p for p in snapshot["players"] if p and p != '0'}
    week_points, week_stats, week_projections = week_points_and_projections(db, league, week, relevant_ids)

    return {
        "week": week,
        "editable": editable,
        "roster_positions": json.loads(league.roster_positions) if league.roster_positions else [],
        "week_points": week_points,
        "week_stats": week_stats,
        "week_projections": week_projections,
        **snapshot,
    }

@app.get("/league/{league_id}/bracket/{bracket_type}")
def get_bracket(league_id: str, bracket_type: str, db: Session = Depends(get_db)):
    rows = (
        db.query(BracketMatchup)
        .filter(BracketMatchup.league_id == league_id, BracketMatchup.bracket_type == bracket_type)
        .order_by(BracketMatchup.round, BracketMatchup.match_id)
        .all()
    )
    return [
        {
            "match_id": m.match_id,
            "round": m.round,
            "roster_id_1": m.roster_id_1,
            "roster_id_2": m.roster_id_2,
            "winner_roster_id": m.winner_roster_id,
            "loser_roster_id": m.loser_roster_id,
        }
        for m in rows
    ]

@app.get("/league/{league_id}/draft")
def get_draft(league_id: str, db: Session = Depends(get_db)):
    """Every pick from every draft this league has had (a league can have
    more than one - e.g. a startup draft plus a separate annual rookie
    draft), ordered so a multi-draft league's picks still read in a sane
    order: oldest draft first, then pick number within it."""
    rows = (
        db.query(DraftPick)
        .filter(DraftPick.league_id == league_id)
        .order_by(DraftPick.draft_id, DraftPick.pick_no)
        .all()
    )
    return [
        {
            "draft_id": p.draft_id,
            "pick_no": p.pick_no,
            "round": p.round,
            "draft_slot": p.draft_slot,
            "roster_id": p.roster_id,
            "picked_by": p.picked_by,
            "player_id": p.player_id,
            "is_keeper": p.is_keeper,
            "draft_type": p.draft_type,
        }
        for p in rows
    ]

def future_pick_seasons(db, league):
    """The upcoming draft classes whose picks are shown on roster pages and
    can be traded - the next league.future_draft_seasons seasons
    (commissioner-editable, see update_future_picks_settings - defaults to
    3 for a dynasty league, 0 for redraft). Empty for a historical season:
    only the active league in a dynasty chain has up-to-date trade data,
    and a historical season's picks have long since been drafted."""
    future_draft_seasons = league.future_draft_seasons if league.future_draft_seasons is not None else 3
    if not is_current_season(db, league) or not league.season or not league.draft_rounds or future_draft_seasons <= 0:
        return []
    return [league.season + i for i in range(1, future_draft_seasons + 1)]

def future_pick_owners(db, league, seasons, roster_ids):
    """Current owner (a roster_id) of every (season, round, original
    roster_id) pick in `seasons`. Sleeper's traded_picks only lists picks
    that moved from their original owner, so every pick not in TradedPick
    is assumed still owned by that roster itself."""
    traded = (
        db.query(TradedPick)
        .filter(TradedPick.league_id == league.league_id, TradedPick.season.in_(seasons))
        .all()
    )
    owner_override = {(t.season, t.round, t.roster_id): t.owner_id for t in traded}
    return {
        (season, rnd, original_rid): owner_override.get((season, rnd, original_rid), original_rid)
        for season in seasons
        for rnd in range(1, league.draft_rounds + 1)
        for original_rid in roster_ids
    }

@app.get("/league/{league_id}/roster/{roster_id}/future-picks")
def get_future_picks(league_id: str, roster_id: int, db: Session = Depends(get_db)):
    """Every future draft pick `roster_id` currently owns (see
    future_pick_seasons for which draft classes count) - both their own
    picks and any they've acquired in trades."""
    league = db.query(League).filter(League.league_id == league_id).first()
    if not league:
        raise HTTPException(status_code=404, detail="League not found")

    seasons = future_pick_seasons(db, league)
    if not seasons:
        return []

    rosters = db.query(Roster).filter(Roster.league_id == league_id).all()
    owners = future_pick_owners(db, league, seasons, [r.roster_id for r in rosters])

    users = db.query(LeagueUser).filter(LeagueUser.league_id == league_id).all()
    user_by_id = {u.user_id: u for u in users}
    owner_user_by_roster = {r.roster_id: user_by_id.get(r.owner_id) for r in rosters}

    def team_label(rid):
        u = owner_user_by_roster.get(rid)
        return (u and (u.team_name or u.display_name)) or "Unknown"

    picks = [
        {
            "season": season,
            "round": rnd,
            "original_roster_id": original_rid,
            "original_team_name": None if original_rid == roster_id else team_label(original_rid),
        }
        for (season, rnd, original_rid), owner in owners.items()
        if owner == roster_id
    ]

    picks.sort(key=lambda p: (p["season"], p["round"]))
    return picks

def trade_payload(t, season):
    return {
        "trade_id": t.trade_id,
        "league_id": t.league_id,
        "season": season,
        "source": t.source,
        "status": t.status,
        "week": t.week,
        "roster_ids": t.roster_ids or [],
        "proposer_roster_id": t.proposer_roster_id,
        "adds": t.adds or {},
        "drops": t.drops or {},
        "draft_picks": t.draft_picks or [],
        "waiver_budget": t.waiver_budget or [],
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "completed_at": t.completed_at.isoformat() if t.completed_at else None,
    }

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)

@app.get("/league/{league_id}/trades")
def get_trades(league_id: str, db: Session = Depends(get_db)):
    """Every completed trade across this league's whole dynasty history
    (roster_id is the team identity across seasons, same as
    get_head_to_head), plus any pending in-app offers, newest first. Team
    names/avatars come back per season in `teams`, since a roster can
    change hands between seasons and a 2023 trade should show who owned
    the team in 2023 - and the players involved come back in `players`,
    so the page needs no second lookup."""
    chain = league_chain(db, league_id)
    if chain is None:
        raise HTTPException(status_code=404, detail="League not found")
    league_ids = list(chain.keys())

    trades = (
        db.query(Trade)
        .filter(Trade.league_id.in_(league_ids), Trade.status.in_(["pending", "complete"]))
        .all()
    )
    trades.sort(key=lambda t: t.completed_at or t.created_at or _EPOCH, reverse=True)

    league_users = (
        db.query(LeagueUser, User.avatar)
        .outerjoin(User, User.user_id == LeagueUser.user_id)
        .filter(LeagueUser.league_id.in_(league_ids))
        .all()
    )
    user_by_key = {
        (lu.league_id, lu.user_id): {
            "team_name": lu.team_name,
            "display_name": lu.display_name,
            "team_avatar": lu.team_avatar,
            "avatar": avatar,
        }
        for lu, avatar in league_users
    }
    teams = {lid: {} for lid in league_ids}
    for r in db.query(Roster).filter(Roster.league_id.in_(league_ids)).all():
        teams[r.league_id][r.roster_id] = user_by_key.get((r.league_id, r.owner_id))

    player_ids = {pid for t in trades for pid in [*(t.adds or {}), *(t.drops or {})]}
    players = db.query(Player).filter(Player.player_id.in_(player_ids)).all() if player_ids else []

    return {
        "trades": [trade_payload(t, chain[t.league_id].season) for t in trades],
        "teams": teams,
        "players": {
            p.player_id: {"first_name": p.first_name, "last_name": p.last_name, "position": p.position, "team": p.team}
            for p in players
        },
    }

class TradePick(BaseModel):
    season: int
    round: int
    roster_id: int  # the pick's original owner, not whoever holds it now

class TradeProposal(BaseModel):
    user_id: str
    partner_roster_id: int
    send_players: list[str] = []
    receive_players: list[str] = []
    send_picks: list[TradePick] = []
    receive_picks: list[TradePick] = []

class TradeAction(BaseModel):
    user_id: str

def check_trade_ownership(db, league, rosters_by_id, drops, draft_picks):
    """Raises unless every player and pick in a trade is still owned by the
    roster sending it - checked when a trade is proposed, and again when
    it's accepted, since either roster can change while an offer sits
    pending (a drop, or another trade going through first)."""
    for player_id, from_rid in drops.items():
        roster = rosters_by_id.get(from_rid)
        if not roster or player_id not in (roster.players or []):
            player = db.query(Player).filter(Player.player_id == player_id).first()
            name = player.full_name if player and player.full_name else player_id
            raise HTTPException(status_code=400, detail=f"{name} is no longer on the roster trading them")

    if draft_picks:
        owners = future_pick_owners(db, league, future_pick_seasons(db, league), list(rosters_by_id))
        for p in draft_picks:
            if owners.get((p["season"], p["round"], p["roster_id"])) != p["previous_owner_id"]:
                raise HTTPException(
                    status_code=400,
                    detail=f"The {p['season']} round {p['round']} pick isn't owned by the team trading it",
                )

def clear_traded_from_lineups(db, league, roster, player_ids):
    """Takes players `roster` just traded away out of every lineup it still
    has ahead of it - its live starters, plus any per-week lineup set from
    the current week on (see set_slot) - so the old team isn't left
    starting players it no longer owns. The one exception is a player who
    already has a stat line this week: they already played for the old
    team, so they stay in this week's lineup and their points stay where
    they were scored."""
    week = current_nfl_week()
    played = {
        pid for (pid,) in db.query(Stat.player_id).filter(
            Stat.season == league.season,
            Stat.week == week,
            Stat.season_type == "regular",
            Stat.player_id.in_(player_ids),
        )
    }

    matchups = db.query(Matchup).filter(
        Matchup.league_id == league.league_id, Matchup.roster_id == roster.roster_id, Matchup.week >= week
    ).all()
    this_week = next((m for m in matchups if m.week == week), None)

    # This week's lineup falls back to the live starters when it has no row
    # of its own (see roster_week_snapshot) - so if a player who already
    # played is about to be cleared from the live starters below, this week
    # needs its own row first to keep them.
    base = json.loads(this_week.starters) if this_week and this_week.starters else list(roster.starters or [])
    if any(s in player_ids for s in base):
        week_starters = json.dumps([s if s not in player_ids or s in played else "0" for s in base])
        if this_week:
            this_week.starters = week_starters
        elif any(s in played for s in base):
            db.add(Matchup(league_id=league.league_id, week=week, roster_id=roster.roster_id, starters=week_starters))

    for m in matchups:
        if m.week > week and m.starters:
            m.starters = json.dumps(["0" if s in player_ids else s for s in json.loads(m.starters)])

    roster.starters = ["0" if s in player_ids else s for s in (roster.starters or [])]

@app.post("/league/{league_id}/trades")
def propose_trade(league_id: str, payload: TradeProposal, db: Session = Depends(get_db)):
    league = db.query(League).filter(League.league_id == league_id).first()
    if not league:
        raise HTTPException(status_code=404, detail="League not found")
    if not is_current_season(db, league):
        raise HTTPException(status_code=400, detail="Trades can only be made in the league's current season")

    rosters_by_id = {r.roster_id: r for r in db.query(Roster).filter(Roster.league_id == league_id).all()}
    my_roster = next((r for r in rosters_by_id.values() if r.owner_id == payload.user_id), None)
    if not my_roster:
        raise HTTPException(status_code=404, detail="You don't have a roster in this league")
    partner = rosters_by_id.get(payload.partner_roster_id)
    if not partner or partner.roster_id == my_roster.roster_id:
        raise HTTPException(status_code=400, detail="Pick another team to trade with")

    if not (payload.send_players or payload.receive_players or payload.send_picks or payload.receive_picks):
        raise HTTPException(status_code=400, detail="Add at least one player or pick to the trade")

    me, them = my_roster.roster_id, partner.roster_id
    adds = {pid: them for pid in payload.send_players} | {pid: me for pid in payload.receive_players}
    drops = {pid: me for pid in payload.send_players} | {pid: them for pid in payload.receive_players}
    draft_picks = [
        {"season": p.season, "round": p.round, "roster_id": p.roster_id, "previous_owner_id": me, "owner_id": them}
        for p in payload.send_picks
    ] + [
        {"season": p.season, "round": p.round, "roster_id": p.roster_id, "previous_owner_id": them, "owner_id": me}
        for p in payload.receive_picks
    ]
    if len(adds) != len(payload.send_players) + len(payload.receive_players) or \
            len({(p["season"], p["round"], p["roster_id"]) for p in draft_picks}) != len(draft_picks):
        raise HTTPException(status_code=400, detail="The same player or pick is in the trade twice")

    check_trade_ownership(db, league, rosters_by_id, drops, draft_picks)

    trade = Trade(
        trade_id=uuid.uuid4().hex,
        league_id=league_id,
        source="app",
        status="pending",
        roster_ids=[me, them],
        proposer_roster_id=me,
        adds=adds,
        drops=drops,
        draft_picks=draft_picks,
        waiver_budget=[],
        created_at=datetime.now(timezone.utc),
    )
    db.add(trade)
    db.commit()

    return {"trade_id": trade.trade_id, "status": trade.status}

def pending_trade(db, league_id, trade_id):
    trade = db.query(Trade).filter(Trade.league_id == league_id, Trade.trade_id == trade_id).first()
    if not trade or trade.status != "pending":
        raise HTTPException(status_code=404, detail="That trade offer isn't pending anymore")
    return trade

@app.post("/league/{league_id}/trades/{trade_id}/accept")
def accept_trade(league_id: str, trade_id: str, payload: TradeAction, db: Session = Depends(get_db)):
    """Only the team receiving an offer can accept it. Accepting re-checks
    that every asset is still owned by the team sending it, then moves the
    players (traded-away ones out of the old team's lineups too, see
    clear_traded_from_lineups) and reassigns pick ownership in TradedPick,
    the same table sync_traded_picks.py fills from Sleeper."""
    league = db.query(League).filter(League.league_id == league_id).first()
    if not league:
        raise HTTPException(status_code=404, detail="League not found")
    trade = pending_trade(db, league_id, trade_id)

    rosters_by_id = {r.roster_id: r for r in db.query(Roster).filter(Roster.league_id == league_id).all()}
    responders = [rosters_by_id.get(rid) for rid in trade.roster_ids if rid != trade.proposer_roster_id]
    if not any(r and r.owner_id == payload.user_id for r in responders):
        raise HTTPException(status_code=403, detail="Only the team receiving this offer can accept it")
    if not is_current_season(db, league):
        raise HTTPException(status_code=400, detail="Trades can only be made in the league's current season")

    check_trade_ownership(db, league, rosters_by_id, trade.drops or {}, trade.draft_picks or [])

    for rid in trade.roster_ids:
        roster = rosters_by_id[rid]
        outgoing = {pid for pid, from_rid in (trade.drops or {}).items() if from_rid == rid}
        incoming = [pid for pid, to_rid in (trade.adds or {}).items() if to_rid == rid]
        if outgoing:
            clear_traded_from_lineups(db, league, roster, outgoing)
        roster.players = [p for p in (roster.players or []) if p not in outgoing] + incoming

    for p in trade.draft_picks or []:
        row = db.query(TradedPick).filter(
            TradedPick.league_id == league_id,
            TradedPick.season == p["season"],
            TradedPick.round == p["round"],
            TradedPick.roster_id == p["roster_id"],
        ).first()
        # A pick going back to its original team is just default ownership
        # again, which TradedPick represents by having no row at all.
        if p["owner_id"] == p["roster_id"]:
            if row:
                db.delete(row)
        elif row:
            row.owner_id = p["owner_id"]
        else:
            db.add(TradedPick(
                league_id=league_id, season=p["season"], round=p["round"],
                roster_id=p["roster_id"], owner_id=p["owner_id"],
            ))

    trade.status = "complete"
    trade.week = current_nfl_week()
    trade.completed_at = datetime.now(timezone.utc)
    db.commit()

    return {"trade_id": trade.trade_id, "status": trade.status}

@app.post("/league/{league_id}/trades/{trade_id}/decline")
def decline_trade(league_id: str, trade_id: str, payload: TradeAction, db: Session = Depends(get_db)):
    """Either side can back out of a pending offer - the proposer
    cancelling it, or the team receiving it rejecting it."""
    trade = pending_trade(db, league_id, trade_id)
    rosters = db.query(Roster).filter(Roster.league_id == league_id, Roster.roster_id.in_(trade.roster_ids)).all()
    my_roster = next((r for r in rosters if r.owner_id == payload.user_id), None)
    if not my_roster:
        raise HTTPException(status_code=403, detail="You're not part of this trade")

    trade.status = "cancelled" if my_roster.roster_id == trade.proposer_roster_id else "rejected"
    trade.completed_at = datetime.now(timezone.utc)
    db.commit()

    return {"trade_id": trade.trade_id, "status": trade.status}

@app.get("/league/{league_id}/users")
def get_users(league_id: str, db: Session = Depends(get_db)):
    rows = (
        db.query(LeagueUser, User.avatar)
        .outerjoin(User, User.user_id == LeagueUser.user_id)
        .filter(LeagueUser.league_id == league_id)
        .all()
    )
    return [
        {**{c.name: getattr(lu, c.name) for c in LeagueUser.__table__.columns}, "avatar": avatar}
        for lu, avatar in rows
    ]

@app.get("/account/{display_name}")
def get_account(display_name: str, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.display_name.ilike(display_name)).first()
    if not user:
        raise HTTPException(status_code=404, detail="No user with that display name")
    return user
