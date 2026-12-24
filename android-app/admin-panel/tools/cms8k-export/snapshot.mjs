export const systems = ['M3U', 'MAG', 'E2']
export const today = () => new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Stockholm' }).format(new Date())
export const MAX_OPERATIONS = 10000
export const partialLog = state => !!state.log && state.log.length < state.logTotal

function appendLog(state, { start, total, order, rows }) {
  const prior = state.log || []
  if (state.log && (state.logTotal !== total || state.logOrder !== order))
    throw Error('Total ou tri du journal modifié. Effacer le journal puis reprendre à la première page.')
  const first = Math.max(0, start - 1)
  const end = first + rows.length
  if (!Number.isSafeInteger(start) || !Number.isSafeInteger(total) || total < 0 ||
      (total === 0 ? start !== 0 || end !== 0 : start < 1 || !rows.length || end > total))
    throw Error('Pagination incohérente du journal.')
  if (first > prior.length)
    throw Error('Page du journal manquante. Reprendre à la ligne ' + (prior.length + 1) + '.')
  if (end > MAX_OPERATIONS)
    throw Error('Limite de 10 000 opérations. Page refusée en entier. Exporter le relevé précédent ou réduire la taille des pages.')

  // Les opérations identiques à deux positions distinctes restent deux opérations.
  // Vérifier tout chevauchement avant de modifier le lot, même si la page a changé de taille.
  let previous = prior[first - 1]
  for (const [i, row] of rows.entries()) {
    const old = prior[first + i]
    if (old && (old.key !== row.key || old.date !== row.date || old.system !== row.system ||
                old.event !== row.event || old.cost !== row.cost))
      throw Error('Journal modifié. Effacer le journal puis reprendre à la première page.')
    if (previous && row.date > previous.date)
      throw Error('Dates du journal dans le désordre. Vérifier le tri de la plus récente à la plus ancienne.')
    previous = row
  }
  state.log = prior.concat(rows.slice(prior.length - first))
  state.logTotal = total
  state.logOrder = order
}

export function append(state, page, date) {
  if (date !== state.date) throw Error('La journée a changé. Effacer le relevé et recommencer.')
  if (page.error) throw Error(page.error)
  if (page.system === 'log') return appendLog(state, page)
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

export function exportBlob(state, balance) {
  const blob = new Blob([JSON.stringify(snapshot(state, balance))], {type:'application/json'})
  if (blob.size > 5_000_000) throw Error('Le fichier dépasse la limite de 5 Mo de l’import Atlas.')
  return blob
}

export function snapshot(state, balance) {
  if (!complete(state)) throw Error('Capturer toutes les pages des trois listes, y compris les listes vides.')
  if (balance !== '' && (!/^\d+(\.\d+)?$/.test(balance) || Number(balance) > 1e9)) throw Error('Solde invalide.')
  const rows = systems.flatMap(s => state.lists[s].rows)
  if (rows.length > 20000 || state.bouquets.length > 3000 || state.log?.length > MAX_OPERATIONS)
    throw Error('Le relevé dépasse la capacité de l’import Atlas.')
  // Une page non relevée peut contenir une autre opération du même jour pour cette ligne.
  const uncertainDay = partialLog(state) ? state.log.at(-1)?.date : undefined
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
    const event = counts.get(key) === 1 && latest && latest.system === row.system &&
      latest.date >= row.created && latest.date <= state.date && latest.date !== uncertainDay ? latest.event : 'unknown'
    return { ref: 'L' + String(i+1).padStart(3, '0'), ...row, event }
  })
  const operations = (state.log || []).map(({date, event, system, cost}) => ({date, event, system, cost}))
  return { format: 'atlas-cms-v1', date: state.date, credits: balance === '' ? null : Number(balance),
    lines, bouquets: state.bouquets, operations }
}
