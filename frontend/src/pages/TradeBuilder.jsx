import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { useAccount } from '../AccountContext.jsx'
import { teamName, teamAvatarUrl } from '../teamDisplay.js'
import { headshotUrl, onHeadshotError } from '../playerHeadshot.js'
import { pickLabel } from '../draftPicks.js'

const API = 'https://api.dynastylr.site'

const pickKey = (pick) => `${pick.season}-${pick.round}-${pick.original_roster_id}`

function toggle(set, key) {
  const next = new Set(set)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  return next
}

export default function TradeBuilder() {
  const { user, selectedLeagueId } = useAccount()
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const [league, setLeague] = useState(null)
  const [rosters, setRosters] = useState([])
  const [users, setUsers] = useState({})
  const [partnerId, setPartnerId] = useState(searchParams.get('with') || '')
  const [players, setPlayers] = useState({})
  const [values, setValues] = useState({})
  const [picks, setPicks] = useState({ mine: [], theirs: [] })
  // Selected assets per side - player_ids for players, pickKey() for picks.
  const [sendPlayers, setSendPlayers] = useState(new Set())
  const [receivePlayers, setReceivePlayers] = useState(new Set())
  const [sendPicks, setSendPicks] = useState(new Set())
  const [receivePicks, setReceivePicks] = useState(new Set())
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState(null)

  useEffect(() => {
    if (!selectedLeagueId) return
    setLoading(true)
    setError(null)
    Promise.all([
      fetch(`${API}/league/${selectedLeagueId}`).then(r => r.json()),
      fetch(`${API}/league/${selectedLeagueId}/rosters`).then(r => r.json()),
      fetch(`${API}/league/${selectedLeagueId}/users`).then(r => r.json()),
    ]).then(([leagueData, rostersData, usersData]) => {
      const userMap = {}
      usersData.forEach(u => { userMap[u.user_id] = u })
      setLeague(leagueData)
      setRosters(rostersData)
      setUsers(userMap)
      setLoading(false)
    }).catch(err => {
      setError(err.message)
      setLoading(false)
    })
  }, [selectedLeagueId])

  const myRoster = rosters.find(r => user && r.owner_id === user.user_id)
  const partner = rosters.find(r => String(r.roster_id) === partnerId && r !== myRoster)

  // Both sides' players, values and picks - refetched whenever the trade
  // partner changes, which also clears whatever was selected for the last one.
  useEffect(() => {
    setSendPlayers(new Set())
    setReceivePlayers(new Set())
    setSendPicks(new Set())
    setReceivePicks(new Set())
    if (!myRoster || !partner) return
    const ids = [...(myRoster.players || []), ...(partner.players || [])]
    Promise.all([
      ids.length ? fetch(`${API}/players/by-ids?ids=${ids.join(',')}`).then(r => r.json()) : [],
      ids.length ? fetch(`${API}/players/values?ids=${ids.join(',')}&league_id=${selectedLeagueId}`).then(r => r.json()) : {},
      fetch(`${API}/league/${selectedLeagueId}/roster/${myRoster.roster_id}/future-picks`).then(r => r.json()),
      fetch(`${API}/league/${selectedLeagueId}/roster/${partner.roster_id}/future-picks`).then(r => r.json()),
    ]).then(([playersData, valuesData, myPicks, theirPicks]) => {
      const playersMap = {}
      playersData.forEach(p => { playersMap[p.player_id] = p })
      setPlayers(playersMap)
      setValues(valuesData)
      setPicks({ mine: myPicks, theirs: theirPicks })
    }).catch(err => setError(err.message))
  }, [selectedLeagueId, myRoster, partner])

  if (!selectedLeagueId) return (
    <p style={{ padding: '20px' }}>Sign in and select a league on the Account page to propose a trade.</p>
  )
  if (!user) return <p style={{ padding: '20px' }}>Sign in on the Account page to propose a trade.</p>
  if (error) return <p style={{ padding: '20px', color: 'red' }}>Error: {error}</p>
  if (loading || !league) return <p style={{ padding: '20px' }}>Loading...</p>
  if (!myRoster) return <p style={{ padding: '20px' }}>You don't have a roster in this league.</p>
  if (!league.is_current_season || league.status === 'complete') return (
    <p style={{ padding: '20px' }}>Trades can only be proposed in the league's current season.</p>
  )

  // Dynasty leagues trade on dynasty value, redraft leagues on redraft value -
  // /players/values only returns dynasty_value for a dynasty league anyway.
  const isDynasty = league.league_type === 'dynasty'
  const valueOf = (pid) => (isDynasty ? values[pid]?.dynasty_value : values[pid]?.redraft_value) ?? null
  const sumValue = (ids) => [...ids].reduce((sum, pid) => sum + (valueOf(pid) || 0), 0)

  const partnerOptions = rosters
    .filter(r => r !== myRoster)
    .map(r => ({ rosterId: r.roster_id, name: teamName(users[r.owner_id]) }))
    .sort((a, b) => a.name.localeCompare(b.name))

  const sendValue = sumValue(sendPlayers)
  const receiveValue = sumValue(receivePlayers)
  const nothingSelected = sendPlayers.size + receivePlayers.size + sendPicks.size + receivePicks.size === 0

  const submit = () => {
    const picksFor = (list, keys) => list
      .filter(p => keys.has(pickKey(p)))
      .map(p => ({ season: p.season, round: p.round, roster_id: p.original_roster_id }))
    setSubmitting(true)
    setSubmitError(null)
    fetch(`${API}/league/${selectedLeagueId}/trades`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        user_id: user.user_id,
        partner_roster_id: partner.roster_id,
        send_players: [...sendPlayers],
        receive_players: [...receivePlayers],
        send_picks: picksFor(picks.mine, sendPicks),
        receive_picks: picksFor(picks.theirs, receivePicks),
      }),
    })
      .then(r => {
        if (!r.ok) return r.json().then(d => { throw new Error(d.detail || 'Failed to propose trade') })
        return r.json()
      })
      .then(() => navigate('/trades'))
      .catch(err => {
        setSubmitting(false)
        setSubmitError(err.message)
      })
  }

  return (
    <div style={{ padding: '20px', fontFamily: 'sans-serif' }}>
      <Link to="/trades">&larr; Back to Trades</Link>
      <h2 style={{ marginTop: '10px' }}>Propose a Trade</h2>

      <select
        value={partner ? String(partner.roster_id) : ''}
        onChange={e => setPartnerId(e.target.value)}
        style={{ padding: '8px', fontSize: '14px' }}
      >
        <option value="">Choose a team to trade with...</option>
        {partnerOptions.map(opt => (
          <option key={opt.rosterId} value={opt.rosterId}>{opt.name}</option>
        ))}
      </select>

      {partner && (
        <>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '24px', marginTop: '20px' }}>
            <AssetColumn
              title="You send"
              owner={users[myRoster.owner_id]}
              playerIds={myRoster.players || []}
              picks={picks.mine}
              players={players}
              valueOf={valueOf}
              selectedPlayers={sendPlayers}
              selectedPicks={sendPicks}
              onTogglePlayer={pid => setSendPlayers(s => toggle(s, pid))}
              onTogglePick={key => setSendPicks(s => toggle(s, key))}
            />
            <AssetColumn
              title="You receive"
              owner={users[partner.owner_id]}
              playerIds={partner.players || []}
              picks={picks.theirs}
              players={players}
              valueOf={valueOf}
              selectedPlayers={receivePlayers}
              selectedPicks={receivePicks}
              onTogglePlayer={pid => setReceivePlayers(s => toggle(s, pid))}
              onTogglePick={key => setReceivePicks(s => toggle(s, key))}
            />
          </div>

          <div style={{ marginTop: '20px', padding: '12px', border: '1px solid #ddd', borderRadius: '8px', maxWidth: '640px' }}>
            <p style={{ margin: '0 0 6px' }}>
              You send {sendPlayers.size} player{sendPlayers.size === 1 ? '' : 's'}
              {sendPicks.size > 0 && ` + ${sendPicks.size} pick${sendPicks.size === 1 ? '' : 's'}`}
              {' '}&middot; {sendValue.toLocaleString()} {isDynasty ? 'dynasty' : 'redraft'} value
            </p>
            <p style={{ margin: '0 0 6px' }}>
              You receive {receivePlayers.size} player{receivePlayers.size === 1 ? '' : 's'}
              {receivePicks.size > 0 && ` + ${receivePicks.size} pick${receivePicks.size === 1 ? '' : 's'}`}
              {' '}&middot; {receiveValue.toLocaleString()} {isDynasty ? 'dynasty' : 'redraft'} value
            </p>
            <p style={{ margin: '0 0 12px', color: '#666', fontSize: '13px' }}>
              Player values only - draft picks aren't valued.
            </p>
            <button
              onClick={submit}
              disabled={nothingSelected || submitting}
              style={{
                padding: '8px 16px', fontSize: '14px', borderRadius: '6px', border: 'none',
                background: nothingSelected ? '#9e9e9e' : '#1a1a2e', color: '#fff',
                cursor: nothingSelected || submitting ? 'not-allowed' : 'pointer',
              }}
            >
              {submitting ? 'Sending...' : 'Propose Trade'}
            </button>
            {submitError && <p style={{ color: 'red', fontSize: '13px', margin: '8px 0 0' }}>{submitError}</p>}
          </div>
        </>
      )}
    </div>
  )
}

function AssetColumn({
  title, owner, playerIds, picks, players, valueOf,
  selectedPlayers, selectedPicks, onTogglePlayer, onTogglePick,
}) {
  const sorted = [...playerIds].sort((a, b) => {
    const diff = (valueOf(b) ?? -1) - (valueOf(a) ?? -1)
    if (diff !== 0) return diff
    return (players[a]?.last_name || a).localeCompare(players[b]?.last_name || b)
  })

  const rowStyle = (selected) => ({
    display: 'flex', alignItems: 'center', gap: '8px', padding: '6px 4px',
    borderBottom: '1px solid #eee', cursor: 'pointer',
    background: selected ? 'rgba(147, 197, 253, 0.25)' : 'transparent',
  })

  return (
    <div style={{ flex: '1 1 320px', minWidth: 0, maxWidth: '520px' }}>
      <h3 style={{ display: 'flex', alignItems: 'center', gap: '8px', margin: '0 0 8px' }}>
        {teamAvatarUrl(owner) && (
          <img src={teamAvatarUrl(owner)} alt="" style={{ width: '28px', height: '28px', borderRadius: '50%' }} />
        )}
        {title}: {teamName(owner)}
      </h3>

      {sorted.map(pid => {
        const player = players[pid]
        const value = valueOf(pid)
        return (
          <label key={pid} style={rowStyle(selectedPlayers.has(pid))}>
            <input type="checkbox" checked={selectedPlayers.has(pid)} onChange={() => onTogglePlayer(pid)} />
            <img
              src={headshotUrl(pid)}
              alt=""
              style={{ width: '28px', height: '28px', borderRadius: '50%', objectFit: 'cover', background: '#ddd', flexShrink: 0 }}
              onError={onHeadshotError}
            />
            <span style={{ flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {player ? `${player.first_name} ${player.last_name}` : pid}
              {player && <span style={{ color: '#666' }}> - {player.position} - {player.team || 'FA'}</span>}
            </span>
            <span style={{ color: '#666', fontSize: '13px' }}>{value != null ? value.toLocaleString() : '-'}</span>
          </label>
        )
      })}

      {picks.length > 0 && (
        <>
          <h4 style={{ margin: '16px 0 4px', fontSize: '14px', textTransform: 'uppercase', letterSpacing: '0.5px', color: '#666' }}>
            Draft Picks
          </h4>
          {picks.map(pick => {
            const key = pickKey(pick)
            return (
              <label key={key} style={rowStyle(selectedPicks.has(key))}>
                <input type="checkbox" checked={selectedPicks.has(key)} onChange={() => onTogglePick(key)} />
                {pickLabel(pick.season, pick.round, pick.original_team_name)}
              </label>
            )
          })}
        </>
      )}
    </div>
  )
}
