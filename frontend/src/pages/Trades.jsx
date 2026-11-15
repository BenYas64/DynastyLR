import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useAccount } from '../AccountContext.jsx'
import { usePlayerModal } from '../PlayerModalContext.jsx'
import { teamName, teamAvatarUrl } from '../teamDisplay.js'
import { headshotUrl, onHeadshotError } from '../playerHeadshot.js'
import { pickLabel } from '../draftPicks.js'

const API = 'https://api.dynastylr.site'

function formatDate(iso) {
  return iso ? new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' }) : ''
}

const buttonStyle = {
  padding: '6px 14px',
  fontSize: '14px',
  borderRadius: '6px',
  cursor: 'pointer',
}

export default function Trades() {
  const { user, selectedLeagueId } = useAccount()
  const [data, setData] = useState(null)
  const [league, setLeague] = useState(null)
  const [myRosterId, setMyRosterId] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const [teamFilter, setTeamFilter] = useState('')
  const [acting, setActing] = useState(null)
  const [actionError, setActionError] = useState(null)

  const load = () => {
    if (!selectedLeagueId) return
    setLoading(true)
    setError(null)
    Promise.all([
      fetch(`${API}/league/${selectedLeagueId}/trades`).then(r => r.json()),
      fetch(`${API}/league/${selectedLeagueId}`).then(r => r.json()),
      fetch(`${API}/league/${selectedLeagueId}/rosters`).then(r => r.json()),
    ]).then(([tradesData, leagueData, rosters]) => {
      setData(tradesData)
      setLeague(leagueData)
      setMyRosterId(rosters.find(r => user && r.owner_id === user.user_id)?.roster_id ?? null)
      setLoading(false)
    }).catch(err => {
      setError(err.message)
      setLoading(false)
    })
  }

  useEffect(load, [selectedLeagueId, user])

  useEffect(() => {
    setTeamFilter('')
  }, [selectedLeagueId])

  const respond = (tradeId, action) => {
    setActing(tradeId)
    setActionError(null)
    fetch(`${API}/league/${selectedLeagueId}/trades/${tradeId}/${action}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ user_id: user.user_id }),
    })
      .then(r => {
        if (!r.ok) return r.json().then(d => { throw new Error(d.detail || 'Failed to update trade') })
        return r.json()
      })
      .then(() => {
        setActing(null)
        load()
      })
      .catch(err => {
        setActing(null)
        setActionError({ tradeId, message: err.message })
      })
  }

  if (!selectedLeagueId) return (
    <p style={{ padding: '20px' }}>
      Sign in and select a league on the Account page to view trades.
    </p>
  )
  if (error) return <p style={{ padding: '20px', color: 'red' }}>Error: {error}</p>
  if (loading || !data) return <p style={{ padding: '20px' }}>Loading trades...</p>

  const teamsFor = (trade) => data.teams[trade.league_id] || {}
  const canPropose = myRosterId != null && league?.is_current_season && league?.status !== 'complete'

  // Offers are only shown to the two teams involved, same as Sleeper.
  const pending = data.trades.filter(t => t.status === 'pending' && myRosterId != null && t.roster_ids.includes(myRosterId))
  const completed = data.trades.filter(t => t.status === 'complete')

  // Every roster that's been part of a trade, labeled with its current
  // season's team name where it still exists, else the most recent one.
  const currentTeams = data.teams[selectedLeagueId] || {}
  const teamOptions = [...new Set(completed.flatMap(t => t.roster_ids))]
    .map(rosterId => ({
      rosterId,
      name: teamName(currentTeams[rosterId] ?? completed.map(t => teamsFor(t)[rosterId]).find(Boolean)),
    }))
    .sort((a, b) => a.name.localeCompare(b.name))

  const filtered = teamFilter === ''
    ? completed
    : completed.filter(t => t.roster_ids.includes(Number(teamFilter)))

  return (
    <div style={{ padding: '20px', fontFamily: 'sans-serif' }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: '12px' }}>
        <h2 style={{ margin: 0 }}>Trades</h2>
        {canPropose && (
          <Link
            to="/trades/new"
            style={{ ...buttonStyle, background: '#1a1a2e', color: '#fff', textDecoration: 'none' }}
          >
            Propose a Trade
          </Link>
        )}
      </div>

      {pending.length > 0 && (
        <>
          <h3 style={{ marginTop: '24px' }}>Trade Offers</h3>
          {pending.map(trade => {
            const teams = teamsFor(trade)
            const incoming = trade.proposer_roster_id !== myRosterId
            const otherRosterId = trade.roster_ids.find(rid => rid !== myRosterId)
            const label = incoming
              ? `Offer from ${teamName(teams[trade.proposer_roster_id])} · ${formatDate(trade.created_at)}`
              : `Your offer to ${teamName(teams[otherRosterId])} · ${formatDate(trade.created_at)}`
            return (
              <TradeCard key={trade.trade_id} trade={trade} teams={teams} players={data.players} label={label}>
                <div style={{ display: 'flex', gap: '8px', marginTop: '12px' }}>
                  {incoming && (
                    <button
                      onClick={() => respond(trade.trade_id, 'accept')}
                      disabled={acting === trade.trade_id}
                      style={{ ...buttonStyle, border: 'none', background: '#16a34a', color: '#fff' }}
                    >
                      Accept
                    </button>
                  )}
                  <button
                    onClick={() => respond(trade.trade_id, 'decline')}
                    disabled={acting === trade.trade_id}
                    style={{ ...buttonStyle, border: '1px solid #ccc', background: '#fff', color: '#d32f2f' }}
                  >
                    {incoming ? 'Decline' : 'Cancel Offer'}
                  </button>
                </div>
                {actionError?.tradeId === trade.trade_id && (
                  <p style={{ color: 'red', fontSize: '13px', margin: '8px 0 0' }}>{actionError.message}</p>
                )}
              </TradeCard>
            )
          })}
        </>
      )}

      <h3 style={{ marginTop: '24px' }}>Trade History</h3>
      {completed.length === 0 ? (
        <p>No trades yet.</p>
      ) : (
        <>
          <select
            value={teamFilter}
            onChange={e => setTeamFilter(e.target.value)}
            style={{ padding: '8px', fontSize: '14px', marginBottom: '16px' }}
          >
            <option value="">All Teams</option>
            {teamOptions.map(opt => (
              <option key={opt.rosterId} value={opt.rosterId}>{opt.name}</option>
            ))}
          </select>

          {filtered.map((trade, i) => (
            <div key={trade.trade_id}>
              {(i === 0 || filtered[i - 1].season !== trade.season) && (
                <h4 style={{ margin: '16px 0 8px', color: '#666' }}>{trade.season} Season</h4>
              )}
              <TradeCard
                trade={trade}
                teams={teamsFor(trade)}
                players={data.players}
                label={`${formatDate(trade.completed_at)}${trade.source === 'app' ? ' · made in DynastyLR' : ''}`}
              />
            </div>
          ))}
        </>
      )}
    </div>
  )
}

function TradeCard({ trade, teams, players, label, children }) {
  return (
    <div style={{ border: '1px solid #ddd', borderRadius: '8px', padding: '12px', marginBottom: '12px', maxWidth: '900px' }}>
      <div style={{ color: '#666', fontSize: '13px', marginBottom: '10px' }}>{label}</div>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '16px' }}>
        {trade.roster_ids.map(rosterId => (
          <TradeSide key={rosterId} rosterId={rosterId} trade={trade} teams={teams} players={players} />
        ))}
      </div>
      {children}
    </div>
  )
}

// One team's side of a trade: everything it received.
function TradeSide({ rosterId, trade, teams, players }) {
  const { openPlayer } = usePlayerModal()
  const team = teams[rosterId]
  const received = Object.keys(trade.adds).filter(pid => trade.adds[pid] === rosterId)
  // Sleeper can drop a player in the same transaction to make roster room -
  // a drop with no matching add is one of those, not a traded player.
  const dropped = Object.keys(trade.drops).filter(pid => trade.drops[pid] === rosterId && !(pid in trade.adds))
  const picks = trade.draft_picks.filter(p => p.owner_id === rosterId)
  const faab = trade.waiver_budget.filter(w => w.receiver === rosterId)
  const playerName = (pid) => players[pid] ? `${players[pid].first_name} ${players[pid].last_name}` : pid

  return (
    <div style={{ flex: '1 1 240px', minWidth: 0 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontWeight: 'bold', marginBottom: '6px' }}>
        {teamAvatarUrl(team) && (
          <img src={teamAvatarUrl(team)} alt="" style={{ width: '24px', height: '24px', borderRadius: '50%' }} />
        )}
        {teamName(team)}
      </div>
      <div style={{ fontSize: '12px', color: '#666', textTransform: 'uppercase', letterSpacing: '0.5px', marginBottom: '4px' }}>
        Receives
      </div>
      {received.map(pid => (
        <div
          key={pid}
          onClick={() => openPlayer(pid)}
          style={{ display: 'flex', alignItems: 'center', gap: '8px', padding: '3px 0', cursor: 'pointer' }}
        >
          <img
            src={headshotUrl(pid)}
            alt=""
            style={{ width: '24px', height: '24px', borderRadius: '50%', objectFit: 'cover', background: '#ddd', flexShrink: 0 }}
            onError={onHeadshotError}
          />
          <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
            {playerName(pid)}
            {players[pid] && <span style={{ color: '#666' }}> - {players[pid].position} - {players[pid].team || 'FA'}</span>}
          </span>
        </div>
      ))}
      {picks.map(p => (
        <div key={`${p.season}-${p.round}-${p.roster_id}`} style={{ padding: '3px 0' }}>
          {pickLabel(p.season, p.round, p.roster_id !== rosterId ? teamName(teams[p.roster_id]) : null)}
        </div>
      ))}
      {faab.map((w, i) => (
        <div key={i} style={{ padding: '3px 0' }}>${w.amount} FAAB</div>
      ))}
      {received.length + picks.length + faab.length === 0 && (
        <div style={{ color: '#bbb', padding: '3px 0' }}>Nothing</div>
      )}
      {dropped.map(pid => (
        <div key={pid} style={{ color: '#d32f2f', fontSize: '13px', padding: '3px 0' }}>Dropped {playerName(pid)}</div>
      ))}
    </div>
  )
}
