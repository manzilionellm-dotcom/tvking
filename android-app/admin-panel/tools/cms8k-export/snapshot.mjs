export const systems = ['M3U', 'MAG', 'E2']
export const today = () => new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Stockholm' }).format(new Date())

export function append(state, page, date) {
  if (date !== state.date) throw Error('La journée a changé. Effacer le relevé et recommencer.')
  if (page.error) throw Error(page.error)
  if (page.system === 'log') {
    state.log = page.rows
    return
  }
  if (!systems.includes(page.system)) throw Error('Source inconnue.')
  const prior = state.lists[page.system] || { total: page.total, order: page.order, rows: [] }
  if (prior.total !== page.total || prior.order !== page.order)
    throw Error('Total ou tri modifié. Effacer le relevé et recommencer.')
  const first = Math.max(0, page.start - 1)
  if (first > prior.rows.length) throw Error('Page manquante. Reprendre à la ligne ' + (prior.rows.length + 1) + '.')
  for (const [i, row] of page.rows.entries()) {
    const old = prior.rows[first+i]
    if (old && (old.key !== row.key || old.created !== row.created))
      throw Error('Ordre modifié. Effacer le relevé et recommencer.')
  }
  // La position détermine la ligne. Deux lignes peuvent partager le même identifiant.
  prior.rows.splice(first, page.rows.length, ...page.rows)
  state.lists[page.system] = prior
  state.bouquets = [...new Set([...state.bouquets, ...page.bouquets])]
}

export const complete = state => systems.every(s => state.lists[s] && state.lists[s].rows.length === state.lists[s].total)

export function snapshot(state, balance) {
  if (!complete(state)) throw Error('Capturer toutes les pages des trois listes, y compris les listes vides.')
  if (balance !== '' && (!/^\d+(\.\d+)?$/.test(balance) || !Number.isFinite(Number(balance)))) throw Error('Solde invalide.')
  const rows = systems.flatMap(s => state.lists[s].rows)
  const counts = new Map(), recent = new Map()
  for (const {key} of rows) counts.set(key, (counts.get(key) || 0) + 1)
  for (const operation of state.log || []) {
    const last = recent.get(operation.key)
    if (!last || operation.date > last.date) recent.set(operation.key, operation)
    else if (operation.date === last.date && operation.event !== last.event)
      recent.set(operation.key, {...last, event: 'unknown'})
  }
  const lines = rows.map(({key, ...row}, i) => {
    const latest = recent.get(key)
    const event = counts.get(key) === 1 && latest && latest.date >= row.created ? latest.event : 'unknown'
    return { ref: 'L' + String(i+1).padStart(3, '0'), ...row, event }
  })
  const operations = (state.log || []).map(({key, ...operation}) => operation)
  return { format: 'atlas-cms-v1', date: state.date, credits: balance === '' ? null : Number(balance),
    lines, bouquets: state.bouquets, operations }
}
