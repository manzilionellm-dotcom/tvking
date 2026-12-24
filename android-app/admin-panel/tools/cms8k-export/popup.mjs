import { capture } from './capture.mjs'
import { append, complete, snapshot, systems, today } from './snapshot.mjs'

const $ = id => document.getElementById(id)
const store = chrome.storage.session
const reset = () => ({ date: today(), salt: crypto.randomUUID(), lists: {}, bouquets: [] })
let state = (await store.get('batch')).batch || reset()

function render(message = '') {
  $('summary').textContent = [state.date + ' · Stockholm', ...systems.map(s => {
    const list = state.lists[s]
    return s + '   ' + (list ? list.rows.length + ' / ' + list.total : 'à relever')
  }), 'Journal   ' + (state.log ? state.log.length + ' opérations récentes' : 'facultatif, absent'),
  state.bouquets.length + ' bouquets'].join('\n')
  $('save').disabled = !complete(state) || state.date !== today()
  $('note').textContent = message || (state.date !== today() ? 'Relevé ancien. Effacer et recommencer.' :
    complete(state) ? 'Listes complètes. Vérifier les totaux du panel.' : 'Relevé partiel. Capturer aussi les listes vides.')
}
render()
$('read').onclick = async () => {
  $('read').disabled = $('clear').disabled = $('save').disabled = true
  try {
    const [tab] = await chrome.tabs.query({currentWindow: true, active: true})
    if (!/^https:\/\/cms-8k\.net\/(users\?t=(lines|mag|e2)|logs\?t=subs)(#.*)?$/.test(tab?.url || '')) {
      render('Ouvrir une liste ou le journal des abonnements de CMS-8K.')
      return
    }
    const [{result}] = await chrome.scripting.executeScript({target: {tabId: tab.id}, func: capture, args: [state.salt]})
    const next = structuredClone(state)
    try { append(next, result, today()) } catch (e) { render(e.message); return }
    await store.set({batch: next})
    state = next
    render()
  } catch { render('Lecture impossible. Vérifier la page et la capacité de stockage de session.') }
  finally { $('read').disabled = $('clear').disabled = false }
}
$('clear').onclick = async () => {
  await store.remove('batch')
  state = reset()
  $('credits').value = ''
  render('Relevé effacé.')
}
$('save').onclick = () => {
  if (state.date !== today()) return render()
  try {
    const data = snapshot(state, $('credits').value.trim().replace(',', '.'))
    const link = document.createElement('a')
    link.href = URL.createObjectURL(new Blob([JSON.stringify(data)], {type:'application/json'}))
    link.download = 'Atlas-CMS-' + state.date + '.json'
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 5000)
    render('Export demandé. Vérifier le fichier privé puis effacer le relevé.')
  } catch (e) { render(e.message) }
}
