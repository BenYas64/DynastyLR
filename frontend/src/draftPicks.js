export function ordinal(n) {
  const suffixes = ['th', 'st', 'nd', 'rd']
  const v = n % 100
  return n + (suffixes[(v - 20) % 10] || suffixes[v] || suffixes[0])
}

// "2027 1st", plus the pick's original team in parentheses when it's not
// the team that now holds it - shared by the roster page's Draft Picks
// section and the trade pages.
export function pickLabel(season, round, originalTeamName) {
  const base = `${season} ${ordinal(round)}`
  return originalTeamName ? `${base} (${originalTeamName})` : base
}
