import { capture } from './capture.mjs'
import { append, complete, exportBlob, MAX_OPERATIONS, partialLog, systems, today } from './snapshot.mjs'

const $ = id => document.getElementById(id)
const store = chrome.storage.session
const reset = () => ({ date: today(), salt: crypto.randomUUID(), lists: {}, bouquets: [] })
let state

function render(message = '', error = false) {
  const progress = !state.log ? 'facultatif, absent' : state.log.length + ' / ' + state.logTotal +
    (!partialLog(state) ? ' relevées' : state.log.length === MAX_OPERATIONS
      ? ' · partiel, limite atteinte' : ' · partiel, suite à la ligne ' + (state.log.length + 1))
  $('summary').textContent = [state.date + ' · Stockholm', ...systems.map(s => {
    const list = state.lists[s]
    return s + '   ' + (list ? list.rows.length + ' / ' + list.total : 'à relever')
  }), 'Journal   ' + progress,
  state.bouquets.length + ' bouquets'].join('\n')
  $('clearLog').hidden = !state.log
  $('save').disabled = !complete(state) || state.date !== today()
  $('save').textContent = partialLog(state) ? 'Exporter avec journal partiel' : 'Exporter pour Atlas'
  $('note').toggleAttribute('data-error', error)
  $('note').textContent = message || (state.date !== today() ? 'Relevé ancien. Effacer et recommencer.' :
    !complete(state) ? 'Relevé partiel. Capturer aussi les listes vides.' :
    partialLog(state) ? 'Journal partiel. Les opérations du jour le plus ancien restent sans rapprochement.' :
    'Listes complètes. Vérifier les totaux du panel.')
}
function busy(value) {
  $('read').disabled = $('clear').disabled = $('clearLog').disabled = value
  if (value) $('save').disabled = true
}
try {
  state = (await store.get('batch')).batch || reset()
  render()
} catch {
  busy(true)
  $('note').toggleAttribute('data-error', true)
  $('note').textContent = 'Stockage de session indisponible. Fermer puis rouvrir l’extension.'
}
$('read').onclick = async () => {
  busy(true)
  try {
    const [tab] = await chrome.tabs.query({currentWindow: true, active: true})
    if (!/^https:\/\/cms-8k\.net\/(users\?t=(lines|mag|e2)|logs\?t=subs)(#.*)?$/.test(tab?.url || '')) {
      render('Ouvrir une liste ou le journal des abonnements de CMS-8K.', true)
      return
    }
    const [{result}] = await chrome.scripting.executeScript({target: {tabId: tab.id}, func: capture, args: [state.salt]})
    const next = structuredClone(state)
    if (!result) throw Error()
    try { append(next, result, today()) } catch (e) { render(e.message, true); return }
    await store.set({batch: next})
    state = next
    render()
  } catch { render('Lecture impossible. Vérifier la page et la capacité de stockage de session. Relevé précédent conservé.', true) }
  finally { busy(false) }
}
async function clear(logOnly) {
  busy(true)
  try {
    if (logOnly) {
      const {log, logTotal, logOrder, ...next} = state
      await store.set({batch: next})
      state = next
      render('Journal effacé. Listes conservées. Reprendre à la première page du journal.')
    } else {
      await store.remove('batch')
      state = reset()
      $('credits').value = ''
      render('Relevé effacé.')
    }
  } catch { render('Effacement impossible. Relevé conservé.', true) }
  finally { busy(false) }
}
$('clearLog').onclick = () => clear(true)
$('clear').onclick = () => clear(false)
$('save').onclick = () => {
  if (state.date !== today()) return render()
  try {
    const blob = exportBlob(state, $('credits').value.trim().replace(',', '.'))
    const link = document.createElement('a')
    link.href = URL.createObjectURL(blob)
    link.download = 'Atlas-CMS-' + state.date + '.json'
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 5000)
    render('Export demandé. Vérifier le fichier privé puis effacer le relevé.')
  } catch (e) { render(e.message, true) }
}
