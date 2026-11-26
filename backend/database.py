import os
from dotenv import load_dotenv
from sqlalchemy import create_engine, Column, Integer, String, Float, Boolean, Text, DateTime, Index
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker

load_dotenv()

DATABASE_URL = os.environ["DATABASE_URL"]

# No pool limits meant the long-running backend process held onto up to 15
# connections (SQLAlchemy's defaults) indefinitely for days of uptime, with
# nothing recycling or health-checking them - a quiet way to exhaust
# Supabase's free-tier connection limit even with near-zero traffic. A
# smaller cap, periodic recycling, and pre-use liveness checks keep this
# process's footprint small and self-healing instead.
engine = create_engine(
    DATABASE_URL,
    pool_size=5,
    max_overflow=5,
    pool_recycle=300,
    pool_pre_ping=True,
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

class Player(Base):
    __tablename__ = "players"
    player_id = Column(String, primary_key=True)
    first_name = Column(String)
    last_name = Column(String)
    full_name = Column(String)
    position = Column(String)
    fantasy_positions = Column(String)
    team = Column(String)
    team_abbr = Column(String)
    number = Column(Integer)
    age = Column(Integer)
    height = Column(String)
    weight = Column(String)
    college = Column(String)
    high_school = Column(String)
    birth_date = Column(String)
    birth_city = Column(String)
    birth_state = Column(String)
    birth_country = Column(String)
    years_exp = Column(Integer)
    status = Column(String)
    active = Column(Boolean)
    injury_status = Column(String)
    injury_body_part = Column(String)
    injury_notes = Column(String)
    injury_start_date = Column(String)
    practice_participation = Column(String)
    practice_description = Column(String)
    depth_chart_position = Column(String)
    depth_chart_order = Column(Integer)
    search_rank = Column(Integer)
    sport = Column(String)
    sportradar_id = Column(String)
    espn_id = Column(String)
    yahoo_id = Column(String)
    rotowire_id = Column(String)
    rotoworld_id = Column(String)
    fantasy_data_id = Column(String)
    stats_id = Column(String)
    gsis_id = Column(String)
    hashtag = Column(String)
    news_updated = Column(String)
    team_changed_at = Column(String)

class Stat(Base):
    __tablename__ = "player stats"
    player_id = Column(String, primary_key=True)
    season = Column(Integer, primary_key=True)
    week = Column(Integer, primary_key=True)
    season_type = Column(String, primary_key=True, default="regular")
    team = Column(String)
    opponent = Column(String)
    pts_ppr = Column(Float)
    pts_half_ppr = Column(Float)
    pts_std = Column(Float)
    pass_att = Column(Integer)
    pass_cmp = Column(Integer)
    pass_yd = Column(Integer)
    pass_td = Column(Integer)
    pass_int = Column(Integer)
    rush_att = Column(Integer)
    rush_yd = Column(Integer)
    rush_td = Column(Integer)
    rec = Column(Integer)
    rec_yd = Column(Integer)
    rec_td = Column(Integer)
    rec_tgt = Column(Integer)
    fum_lost = Column(Integer)
    anytime_tds = Column(Float)
    blk_kick = Column(Float)
    blk_kick_ret_td = Column(Float)
    blk_kick_ret_yd = Column(Float)
    blk_pr_td = Column(Float)
    bonus_def_fum_td_50p = Column(Float)
    bonus_def_int_td_50p = Column(Float)
    bonus_fd_qb = Column(Float)
    bonus_fd_rb = Column(Float)
    bonus_fd_te = Column(Float)
    bonus_fd_wr = Column(Float)
    bonus_pass_cmp_25 = Column(Float)
    bonus_pass_yd_300 = Column(Float)
    bonus_pass_yd_400 = Column(Float)
    bonus_rec_rb = Column(Float)
    bonus_rec_te = Column(Float)
    bonus_rec_wr = Column(Float)
    bonus_rec_yd_100 = Column(Float)
    bonus_rec_yd_200 = Column(Float)
    bonus_rush_att_20 = Column(Float)
    bonus_rush_rec_yd_100 = Column(Float)
    bonus_rush_rec_yd_200 = Column(Float)
    bonus_rush_yd_100 = Column(Float)
    bonus_rush_yd_200 = Column(Float)
    bonus_sack_2p = Column(Float)
    bonus_tkl_10p = Column(Float)
    cmp_pct = Column(Float)
    def_2pt = Column(Float)
    def_3_and_out = Column(Float)
    def_4_and_stop = Column(Float)
    def_forced_punts = Column(Float)
    def_kr = Column(Float)
    def_kr_lng = Column(Float)
    def_kr_td = Column(Float)
    def_kr_yd = Column(Float)
    def_kr_ypa = Column(Float)
    def_pass_def = Column(Float)
    def_pr = Column(Float)
    def_pr_lng = Column(Float)
    def_pr_td = Column(Float)
    def_pr_yd = Column(Float)
    def_pr_ypa = Column(Float)
    def_snp = Column(Float)
    def_st_ff = Column(Float)
    def_st_fum_rec = Column(Float)
    def_st_td = Column(Float)
    def_st_tkl_solo = Column(Float)
    def_td = Column(Float)
    down_3_att = Column(Float)
    down_3_conv = Column(Float)
    down_3_pct = Column(Float)
    down_4_att = Column(Float)
    down_4_conv = Column(Float)
    down_4_pct = Column(Float)
    fan_pts_allow = Column(Float)
    fan_pts_allow_def = Column(Float)
    fan_pts_allow_k = Column(Float)
    fan_pts_allow_qb = Column(Float)
    fan_pts_allow_rb = Column(Float)
    fan_pts_allow_te = Column(Float)
    fan_pts_allow_wr = Column(Float)
    fd = Column(Float)
    ff = Column(Float)
    ff_misc = Column(Float)
    fg_blkd = Column(Float)
    fg_ret_td = Column(Float)
    fg_ret_yd = Column(Float)
    fga = Column(Float)
    fgm = Column(Float)
    fgm_0_19 = Column(Float)
    fgm_20_29 = Column(Float)
    fgm_30_39 = Column(Float)
    fgm_40_49 = Column(Float)
    fgm_50_59 = Column(Float)
    fgm_50p = Column(Float)
    fgm_60p = Column(Float)
    fgm_lng = Column(Float)
    fgm_pct = Column(Float)
    fgm_yds = Column(Float)
    fgm_yds_over_30 = Column(Float)
    fgmiss = Column(Float)
    fgmiss_20_29 = Column(Float)
    fgmiss_30_39 = Column(Float)
    fgmiss_40_49 = Column(Float)
    fgmiss_50_59 = Column(Float)
    fgmiss_50p = Column(Float)
    fgmiss_60p = Column(Float)
    first_td = Column(Float)
    fum = Column(Float)
    fum_rec = Column(Float)
    fum_rec_ez_tds = Column(Float)
    fum_rec_td = Column(Float)
    fum_ret_yd = Column(Float)
    g2g_att = Column(Float)
    g2g_conv = Column(Float)
    g2g_pct = Column(Float)
    gms_active = Column(Float)
    gp = Column(Float)
    gs = Column(Float)
    idp_blk_kick = Column(Float)
    idp_def_td = Column(Float)
    idp_ff = Column(Float)
    idp_fum_rec = Column(Float)
    idp_fum_ret_yd = Column(Float)
    idp_int = Column(Float)
    idp_int_ret_yd = Column(Float)
    idp_pass_def = Column(Float)
    idp_pass_def_3p = Column(Float)
    idp_qb_hit = Column(Float)
    idp_sack = Column(Float)
    idp_sack_yd = Column(Float)
    idp_safe = Column(Float)
    idp_tkl = Column(Float)
    idp_tkl_ast = Column(Float)
    idp_tkl_loss = Column(Float)
    idp_tkl_solo = Column(Float)
    int = Column(Float)
    int_ret_yd = Column(Float)
    kick_pts = Column(Float)
    kr = Column(Float)
    kr_lng = Column(Float)
    kr_td = Column(Float)
    kr_yd = Column(Float)
    kr_ypa = Column(Float)
    misc_ret_yd = Column(Float)
    misc_td = Column(Float)
    off_snp = Column(Float)
    off_yd = Column(Float)
    off_yd_per_play = Column(Float)
    opp_fd = Column(Float)
    opp_off_yd = Column(Float)
    opp_off_yd_per_play = Column(Float)
    opp_pass_fd = Column(Float)
    opp_rush_fd = Column(Float)
    pa = Column(Float)
    pass_2pt = Column(Float)
    pass_air_yd = Column(Float)
    pass_cmp_40p = Column(Float)
    pass_fd = Column(Float)
    pass_inc = Column(Float)
    pass_int_td = Column(Float)
    pass_lng = Column(Float)
    pass_rtg = Column(Float)
    pass_rush_yd = Column(Float)
    pass_rz_att = Column(Float)
    pass_sack = Column(Float)
    pass_sack_yds = Column(Float)
    pass_td_40p = Column(Float)
    pass_td_50p = Column(Float)
    pass_td_lng = Column(Float)
    pass_ypa = Column(Float)
    pass_ypc = Column(Float)
    penalty = Column(Float)
    penalty_yd = Column(Float)
    pos_rank_half_ppr = Column(Float)
    pos_rank_ppr = Column(Float)
    pos_rank_std = Column(Float)
    pr = Column(Float)
    pr_lng = Column(Float)
    pr_td = Column(Float)
    pr_yd = Column(Float)
    pr_ypa = Column(Float)
    pts_allow = Column(Float)
    pts_allow_0 = Column(Float)
    pts_allow_1_6 = Column(Float)
    pts_allow_14_20 = Column(Float)
    pts_allow_21_27 = Column(Float)
    pts_allow_28_34 = Column(Float)
    pts_allow_35p = Column(Float)
    pts_allow_7_13 = Column(Float)
    pts_idp = Column(Float)
    punt_blkd = Column(Float)
    punt_in_20 = Column(Float)
    punt_net_yd = Column(Float)
    punt_tb = Column(Float)
    punt_yds = Column(Float)
    punts = Column(Float)
    qb_hit = Column(Float)
    rec_0_4 = Column(Float)
    rec_10_19 = Column(Float)
    rec_20_29 = Column(Float)
    rec_2pt = Column(Float)
    rec_30_39 = Column(Float)
    rec_40p = Column(Float)
    rec_5_9 = Column(Float)
    rec_air_yd = Column(Float)
    rec_drop = Column(Float)
    rec_fd = Column(Float)
    rec_lng = Column(Float)
    rec_rz_tgt = Column(Float)
    rec_td_40p = Column(Float)
    rec_td_50p = Column(Float)
    rec_td_lng = Column(Float)
    rec_yar = Column(Float)
    rec_ypr = Column(Float)
    rec_ypt = Column(Float)
    rush_2pt = Column(Float)
    rush_40p = Column(Float)
    rush_btkl = Column(Float)
    rush_fd = Column(Float)
    rush_lng = Column(Float)
    rush_rec_yd = Column(Float)
    rush_rz_att = Column(Float)
    rush_td_40p = Column(Float)
    rush_td_50p = Column(Float)
    rush_td_lng = Column(Float)
    rush_tkl_loss = Column(Float)
    rush_tkl_loss_yd = Column(Float)
    rush_yac = Column(Float)
    rush_ypa = Column(Float)
    rz_att = Column(Float)
    rz_conv = Column(Float)
    rz_pct = Column(Float)
    sack = Column(Float)
    sack_yd = Column(Float)
    sacks = Column(Float)
    safe = Column(Float)
    snp = Column(Float)
    sp_fumble_recoveries = Column(Float)
    st_ff = Column(Float)
    st_fum_rec = Column(Float)
    st_snp = Column(Float)
    st_td = Column(Float)
    st_tkl_solo = Column(Float)
    td = Column(Float)
    tkl = Column(Float)
    tkl_ast = Column(Float)
    tkl_ast_misc = Column(Float)
    tkl_loss = Column(Float)
    tkl_solo = Column(Float)
    tkl_solo_misc = Column(Float)
    tm_def_snp = Column(Float)
    tm_off_snp = Column(Float)
    tm_snp = Column(Float)
    tm_st_snp = Column(Float)
    xp_blkd = Column(Float)
    xpa = Column(Float)
    xpm = Column(Float)
    xpmiss = Column(Float)
    yds_allow = Column(Float)
    yds_allow_0_100 = Column(Float)
    yds_allow_100_199 = Column(Float)
    yds_allow_200_299 = Column(Float)
    yds_allow_300_349 = Column(Float)
    yds_allow_350_399 = Column(Float)
    yds_allow_400_449 = Column(Float)
    yds_allow_450_499 = Column(Float)
    yds_allow_500_549 = Column(Float)
    yds_allow_550p = Column(Float)

    # Season-wide aggregations (e.g. summing every player's points for a
    # season) filter by season/season_type without constraining player_id,
    # so they can't use the primary key's index (which leads with
    # player_id) - that forced a full scan of this table on every cache
    # miss, which measured at over 20 minutes once this table reached
    # ~870k rows. This index lets those queries jump straight to the
    # matching rows instead - and week as a third column lets a one-week
    # read (sync_stats.py's change detection on every --live poll) jump
    # straight to that week too, rather than walking the whole season.
    #
    # Separately, this table is set (directly in Postgres - there's no
    # model-level way to declare it) to re-ANALYZE after a fixed 20,000
    # changed rows rather than the default 10% of the table: with ~85% of
    # it being past seasons, 10% (~87k rows) is more than a whole new
    # season ever writes, so the planner's statistics never learned the
    # current season existed and costed every query against it as "1 row"
    # - which is what made each per-roster points query walk all 24k rows
    # of 2026 on every live poll. See the 2026-11-25 outage.
    __table_args__ = (Index("ix_player_stats_season_season_type_week", "season", "season_type", "week"),)

# Same columns as Stat (built from it directly so the two schemas can never
# drift apart), but for Sleeper's projected stats rather than actual ones -
# kept in a separate table since projections are a moving forecast that gets
# overwritten multiple times before kickoff, not a historical record.
_PROJECTION_KEY_COLUMNS = {"player_id", "season", "week", "season_type"}
_projection_attrs = {
    "__tablename__": "player_projections",
    "player_id": Column(String, primary_key=True),
    "season": Column(Integer, primary_key=True),
    "week": Column(Integer, primary_key=True),
    "season_type": Column(String, primary_key=True, default="regular"),
    # Same reasoning as Stat's index above - a season-wide aggregation here
    # would hit the same full-scan problem as this table grows, and
    # sync_projections.py's daily change detection reads one week at a time.
    "__table_args__": (Index("ix_player_projections_season_season_type_week", "season", "season_type", "week"),),
}
for _col in Stat.__table__.columns:
    if _col.name not in _PROJECTION_KEY_COLUMNS:
        _projection_attrs[_col.name] = Column(_col.type.__class__())
Projection = type("Projection", (Base,), _projection_attrs)

class User(Base):
    __tablename__ = "users"
    user_id = Column(String, primary_key=True)
    display_name = Column(String)
    avatar = Column(String)

class League(Base):
    __tablename__ = "leagues"
    league_id = Column(String, primary_key=True)
    name = Column(String)
    season = Column(Integer)
    status = Column(String)
    total_rosters = Column(Integer)
    scoring_settings = Column(String)
    roster_positions = Column(String)
    playoff_week_start = Column(Integer)
    previous_league_id = Column(String)
    # Per-league opt-in to the "median game" scoring format - a roster also
    # wins/loses/ties against the league's weekly median score, on top of
    # its real head-to-head matchup. Only set true for leagues that actually
    # use this Sleeper feature, not a default for every league.
    league_median = Column(Boolean)
    # Which FantasyCalc value slice to show this league's players with - not
    # the league's real scoring (scoring_settings is still that), just which
    # of the 3x3 PPR/TEP combinations in player_values best matches it.
    # Defaulted from scoring_settings (see sync_leagues.py) but editable like
    # any other league setting.
    value_ppr = Column(Float)
    value_tep = Column(Float)
    # "redraft" or "dynasty" - which value(s) get shown for this league's
    # players. Redraft value always shows regardless of this; dynasty value
    # only shows additionally when this is "dynasty".
    league_type = Column(String)
    # Sleeper settings.draft_rounds - how many rounds this league's draft
    # runs, used to know how many future-season picks a team has by default
    # (see TradedPick/sync_traded_picks.py) since Sleeper's traded_picks
    # endpoint only lists picks that moved, not every pick that exists.
    draft_rounds = Column(Integer)
    # How many upcoming draft classes to show on a roster page (see
    # main.py's get_future_picks). Defaulted by sync_leagues.py to 3 for a
    # dynasty league, 0 for redraft (no persistent future picks to show),
    # but editable per-league like any other setting here.
    future_draft_seasons = Column(Integer)

class Roster(Base):
    __tablename__ = "rosters"
    league_id = Column(String, primary_key=True)
    roster_id = Column(Integer, primary_key=True)
    owner_id = Column(String)
    wins = Column(Integer)
    losses = Column(Integer)
    ties = Column(Integer)
    fpts = Column(Float)
    players = Column(JSONB)
    starters = Column(JSONB)

class LeagueUser(Base):
    __tablename__ = "league_users"
    league_id = Column(String, primary_key=True)
    user_id = Column(String, primary_key=True)
    display_name = Column(String)
    team_name = Column(String)
    team_avatar = Column(String)
    commish = Column(Boolean, nullable=False, default=False)

class Matchup(Base):
    __tablename__ = "matchups"
    league_id = Column(String, primary_key=True)
    week = Column(Integer, primary_key=True)
    roster_id = Column(Integer, primary_key=True)
    matchup_id = Column(Integer)
    points = Column(Float)
    players = Column(Text)
    starters = Column(Text)

class BracketMatchup(Base):
    __tablename__ = "bracket_matchups"
    league_id = Column(String, primary_key=True)
    bracket_type = Column(String, primary_key=True)  # "winners" or "losers"
    match_id = Column(Integer, primary_key=True)
    round = Column(Integer)
    roster_id_1 = Column(Integer)
    roster_id_2 = Column(Integer)
    winner_roster_id = Column(Integer)
    loser_roster_id = Column(Integer)

class DraftPick(Base):
    __tablename__ = "draft_picks"
    league_id = Column(String, primary_key=True)
    draft_id = Column(String, primary_key=True)
    pick_no = Column(Integer, primary_key=True)
    round = Column(Integer)
    draft_slot = Column(Integer)
    roster_id = Column(Integer)
    picked_by = Column(String)
    player_id = Column(String)
    is_keeper = Column(Boolean)
    # "rookie" or "other" (startup/supplemental/expansion) - from Sleeper's
    # own draft settings.player_type (1 = rookies-only pool), not inferred
    # from round count, which isn't reliable (a supplemental all-player
    # draft can be just as short as a rookie draft). Denormalized onto every
    # pick rather than a separate Draft table, since nothing else needs
    # draft-level metadata yet.
    draft_type = Column(String)

class PlayerValue(Base):
    """Trade value from FantasyCalc - a market signal derived from real
    completed trades, not an expert ranking. FantasyCalc returns different
    numbers per format, so one player has up to 18 rows here: dynasty or
    redraft x ppr (0/0.5/1) x tep (0/0.5/1, i.e. none/te+/te++) - always for
    a 12-team, Superflex (numQbs=2) league, since that's what every league
    in this project actually is. A league picks which row applies to it via
    League.value_ppr/value_tep (is_dynasty is chosen per use, not per
    league, since the same league wants both dynasty and redraft views)."""
    __tablename__ = "player_values"
    player_id = Column(String, primary_key=True)
    is_dynasty = Column(Boolean, primary_key=True)
    ppr = Column(Float, primary_key=True)
    tep = Column(Float, primary_key=True)
    value = Column(Integer)
    overall_rank = Column(Integer)
    position_rank = Column(Integer)
    trend_30_day = Column(Integer)
    fetched_at = Column(DateTime)

class TradedPick(Base):
    """A future draft pick that has moved from its original team, synced
    from Sleeper's /league/{league_id}/traded_picks (see
    sync_traded_picks.py). Sleeper only returns deviations from default
    ownership - a (league_id, season, round, roster_id) combo NOT in this
    table is still owned by roster_id itself. Only synced for each dynasty
    chain's current/active league_id (see scoring.is_current_season), since
    that's the only league_id Sleeper keeps this up to date for."""
    __tablename__ = "traded_picks"
    league_id = Column(String, primary_key=True)
    season = Column(Integer, primary_key=True)
    round = Column(Integer, primary_key=True)
    roster_id = Column(Integer, primary_key=True)  # original owner of the pick
    owner_id = Column(Integer)  # current owner (roster_id)

class Trade(Base):
    """A trade between rosters - either a completed one imported from
    Sleeper's /league/{league_id}/transactions/{week} (see sync_trades.py,
    keyed by Sleeper's own transaction_id), or one proposed in-app (see
    main.py's propose_trade). Stored in Sleeper's own shape for both so they
    render the same way: adds/drops map player_id -> the roster_id that
    player moved to/from, draft_picks is a list of {season, round, roster_id
    (the pick's original owner), previous_owner_id, owner_id}, and
    waiver_budget is a list of {sender, receiver, amount} FAAB transfers
    (Sleeper-only - the app itself doesn't track FAAB)."""
    __tablename__ = "trades"
    trade_id = Column(String, primary_key=True)
    league_id = Column(String)
    source = Column(String)  # "sleeper" or "app"
    status = Column(String)  # "pending", "complete", "rejected" or "cancelled"
    week = Column(Integer)
    roster_ids = Column(JSONB)
    proposer_roster_id = Column(Integer)
    adds = Column(JSONB)
    drops = Column(JSONB)
    draft_picks = Column(JSONB)
    waiver_budget = Column(JSONB)
    created_at = Column(DateTime(timezone=True))
    completed_at = Column(DateTime(timezone=True))
    __table_args__ = (Index("ix_trades_league_id", "league_id"),)

class TeamBye(Base):
    """An NFL team's single bye week for a season, from Sleeper's real
    schedule (see sync_schedule.py) - not derivable from Stat rows alone,
    since a bye week and an individual DNP look identical there (see
    scoring.position_week_par's per-game-average callers)."""
    __tablename__ = "team_byes"
    season = Column(Integer, primary_key=True)
    team = Column(String, primary_key=True)
    week = Column(Integer)

def init_db():
    Base.metadata.create_all(bind=engine)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
