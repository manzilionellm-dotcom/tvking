// Exécutée seule dans le monde isolé, sur action de l’utilisateur. Aucune navigation.
export async function capture(salt) {
  const sources = { '/users?t=lines': 'M3U', '/users?t=mag': 'MAG', '/users?t=e2': 'E2', '/logs?t=subs': 'log' }
  const system = sources[location.pathname + location.search]
  if (location.origin !== 'https://cms-8k.net' || !system) return { error: 'Page non prise en charge.' }
  const log = system === 'log'
  const visible = el => el.getClientRects().length > 0 && getComputedStyle(el).visibility === 'visible'
  const shown = selector => [...document.querySelectorAll(selector)].filter(visible)
  if (shown('.dataTables_processing, .dt-processing').length) return { error: 'Chargement en cours. Réessayer après affichage.' }
  if (shown('.dataTables_filter input, .dt-search input').some(el => el.value.trim()) ||
      shown('#filter_state, #filter_template, #filter_reseller, #filter_reseller_from').some(el => el.selectedIndex > 0))
    return { error: 'Retirer les filtres et la recherche avant la capture.' }
  const infos = shown('.dataTables_info, .dt-info')
  const info = infos.length === 1 && infos[0].innerText.trim()
  const match = info && /^Showing ([\d,]+) to ([\d,]+) of ([\d,]+) entries$/.exec(info)
  if (!match) return { error: 'Pagination anglaise requise, sans filtre.' }
  const [start, end, total] = match.slice(1).map(n => Number(n.replaceAll(',', '')))
  if (!(total === 0 && start === 0 && end === 0) &&
      !(start >= 1 && end >= start && end <= total && total <= 100000 && end - start < 1000))
    return { error: 'Pagination incohérente.' }
  const shift = system === 'E2' ? -2 : 0
  const headers = log
    ? [[1,'Username'], [3,'Date'], [4,'Credits'], [5,'Type'], [6,'System']]
    : [[0, system === 'M3U' ? 'Username' : 'MAC'], [3+shift,'Expire'], [7+shift,'Active'], [10+shift,'CON'], [12+shift,'Created']]
  const tables = shown('table').filter(t => headers.every(([i, label]) => t.tHead?.rows[0]?.cells[i]?.innerText.trim() === label))
  if (tables.length !== 1) return { error: 'Colonnes inattendues. Vérifier la langue et la liste.' }
  const table = tables[0]
  const sort = () => [...table.tHead.rows[0].cells].map(c => c.getAttribute('aria-sort') || '').join('|')
  const order = sort()
  if (log && table.tHead.rows[0].cells[3].getAttribute('aria-sort') === 'ascending')
    return { error: 'Trier le journal par date, de la plus récente à la plus ancienne.' }
  const domRows = [...table.tBodies[0].rows].filter(r => visible(r) && r.cells.length > 1)
  if (domRows.length !== (total ? end - start + 1 : 0)) return { error: 'Liste incomplète. Attendre la fin du chargement.' }
  const dates = s => /^20\d\d-\d\d-\d\d$/.test(s) && Number.isFinite(Date.parse(s)) && new Date(s).toISOString().slice(0,10) === s
  const statusMap = new Map([['Yes','active'], ['Almost Expired','soon'], ['Expired','expired'], ['Disabled','disabled']])
  const text = new TextEncoder()
  const rows = []
  for (const row of domRows) {
    // Réserver la lecture aux colonnes vérifiées ci-dessus.
    if (row.cells.length !== table.tHead.rows[0].cells.length ||
        headers.some(([i]) => row.cells[i].colSpan !== 1 || !visible(row.cells[i])))
      return { error: 'Élargir la fenêtre pour afficher les colonnes attendues.' }
    const col = i => row.cells[i].innerText.trim()
    const source = log ? col(6).toUpperCase() : system
    const id = col(log ? 1 : 0).replace(/\s/g, '')
    if (!id || !['M3U','MAG','E2'].includes(source)) return { error: 'Ligne non reconnue.' }
    const canonical = source === 'M3U' ? id : id.toUpperCase().replace(/[:-]/g,'')
    const digest = await crypto.subtle.digest('SHA-256', text.encode(JSON.stringify([salt, source, canonical])))
    const key = Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2,'0')).join('')
    if (log) {
      const date = col(3).slice(0,10), event = col(5), cost = col(4)
      if (!dates(date) || !['New','Renew','Demo'].includes(event)) return { error: 'Opération non reconnue. Journal facultatif.' }
      const amount = /^\d+(\.\d+)?$/.test(cost) ? Number(cost) : null
      if (amount > 1e9) return { error: 'Montant hors limite dans le journal.' }
      rows.push({ key, date, event, system: source, cost: amount })
    } else {
      const expires = col(3+shift), created = col(12+shift), status = statusMap.get(col(7+shift))
      const usage = col(10+shift)
      const con = /^(\d+)\s*\/\s*\d+$/.exec(usage)
      const offline = ['expired','disabled'].includes(status) && /^[-–—]?$/.test(usage)
      if (!dates(expires) || !dates(created) || !status || (!con && !offline)) return { error: 'Date, état ou compteur non reconnu.' }
      const chars = id.replace(/[^A-Za-z0-9]/g, '')
      const tail = chars.length >= 10 ? chars.slice(-4) : chars.length >= 5 ? chars.slice(-2) : ''
      rows.push({ key, end: tail, system, expires, created, status, online: !!con && Number(con[1]) > 0 })
    }
  }
  if (!infos[0].isConnected || infos[0].innerText.trim() !== info || !table.isConnected || sort() !== order ||
      shown('.dataTables_processing, .dt-processing').length || domRows.some(r => !r.isConnected))
    return { error: 'La page a changé pendant la capture. Recommencer.' }
  const bouquets = log ? [] : [...(shown('#filter_template')[0]?.options || [])].map(o => o.text.trim()).filter(v => v && v !== 'All')
  if (bouquets.some(v => v.length > 160 || /[<>\u0000-\u001f]|:\/\/|api[_-]?key|password|(?:token|pass|username|authorization|secret)\s*[:=]/i.test(v)))
    return { error: 'Nom de bouquet non conforme. Vérifier les libellés avant export.' }
  return { system, start, total, order, rows, bouquets }
}
