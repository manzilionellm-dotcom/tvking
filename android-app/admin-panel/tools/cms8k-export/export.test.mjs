import { test } from 'node:test'
import { readFile } from 'node:fs/promises'
import assert from 'node:assert/strict'
import { JSDOM } from 'jsdom'
import { capture } from './capture.mjs'
import { append, complete, exportBlob, MAX_OPERATIONS, partialLog, snapshot, today } from './snapshot.mjs'

const date = '2026-01-02'
const empty = () => ({ date, lists: {}, bouquets: [] })
const fake = 'FAKEUSER1234'
const blank = system => ({system, start:0, total:0, order:'', rows:[], bouquets:[]})

function fixture(log = false) {
  const title = log ? ['#','Username','Reseller','Date','Credits','Type','System','Action'] :
    ['Username','Password','Link','Expire','Package','Notes','Reseller','Active','STB','Speed','CON','Watching','Created','Country','Action']
  const values = log ? ['1',fake,null,date,'0','Demo','M3U',null] :
    [fake,null,null,'2026-01-03',null,null,null,'Almost Expired',null,null,'1/1',null,date,null,null]
  const html = '<div class="dataTables_info">Showing 1 to 1 of 1 entries</div><table><thead><tr>' +
    title.map(h => '<th>'+h+'</th>').join('')+'</tr></thead><tbody><tr>'+
    values.map(v => '<td>'+(v ?? 'FORBIDDEN')+'</td>').join('')+'</tr></tbody></table>'
  const {window:w} = new JSDOM(html,{url:'https://cms-8k.net/'+(log?'logs?t=subs':'users?t=lines')})
  w.Element.prototype.getClientRects = () => [1]
  Object.defineProperty(w.HTMLElement.prototype,'innerText',{get(){
    assert(!this.textContent.includes('FORBIDDEN'), 'Champ interdit lu')
    return this.textContent
  }})
  Object.assign(globalThis, {document:w.document, location:w.location, getComputedStyle: w.getComputedStyle})
}
test('aucune information de connexion, liaison ponctuelle et neutralisation des ambiguïtés',async () => {
  fixture()
  const page = await capture('one')
  assert.equal(page.rows[0].end,'1234')
  assert.notEqual(page.rows[0].key,(await capture('two')).rows[0].key)
  assert.equal(page.rows[0].online,true)
  const state = empty()
  append(state,page,date)
  append(state,page,date)
  assert.equal(state.lists.M3U.rows.length,1)
  assert(!complete(state))
  assert.throws(()=>snapshot(state,''))
  append(state,blank('MAG'),date)
  append(state,blank('E2'),date)
  assert(complete(state))
  assert.equal(snapshot(state,'').lines[0].event,'unknown')
  fixture(true)
  append(state,await capture('one'),date)
  assert(!JSON.stringify(state).includes(fake))
  const out = snapshot(state,'12')
  assert.equal(out.lines[0].event,'Demo')
  assert.equal(out.credits,12)
  assert(!JSON.stringify(out).includes(page.rows[0].key))
  assert(!JSON.stringify(out).includes('FORBIDDEN'))
  state.log.push({...state.log[0],event:'Renew'})
  assert.equal(snapshot(state,'').lines[0].event,'unknown')
  assert.throws(()=>snapshot(state,'-1'))
})
test('refus des doublons de page, des sauts, du changement de tri et de date', async () => {
  fixture()
  const page = {...await capture('one'),total:2}
  const state = empty()
  assert.throws(()=>append(state,{...page,start:2},date))
  append(state,page,date)
  assert.throws(()=>append(state,{...page,order:'desc'},date))
  assert.throws(()=>append(state,page,'2026-01-03'))
  append(state,{...page,start:2},date)
  append(state,{...page,start:2},date)
  assert.equal(state.lists.M3U.rows.length,2)
  fixture(true)
  append(state,await capture('one'),date)
  append(state,blank('MAG'),date)
  append(state,blank('E2'),date)
  assert(snapshot(state,'').lines.every(l => l.event === 'unknown'))
})
test('origine, champ déplacé, filtre et statut incomplet sont refusés',async () => {
  fixture()
  globalThis.location = new URL('https://cms-8k.net.invalid/users?t=lines')
  assert((await capture('one')).error)
  fixture()
  document.querySelector('th').textContent = 'Other'
  assert((await capture('one')).error)
  fixture()
  document.querySelector('.dataTables_info').textContent += ' (filtered from 10 entries)'
  assert((await capture('one')).error)
  fixture()
  document.querySelectorAll('td')[10].textContent = '—'
  assert((await capture('one')).error)
  document.querySelectorAll('td')[7].textContent = 'Expired'
  assert.equal((await capture('one')).rows[0].online,false)
})
test('liste vide E2 reconnue malgré son format réduit',async () => {
  fixture()
  globalThis.location = new URL('https://cms-8k.net/users?t=e2')
  const head = document.querySelector('thead tr')
  head.cells[0].textContent = 'MAC'
  head.deleteCell(2)
  head.deleteCell(1)
  document.querySelector('.dataTables_info').textContent = 'Showing 0 to 0 of 0 entries'
  document.querySelector('tbody').innerHTML = '<tr><td colspan="13">No data available</td></tr>'
  const page = await capture('one')
  assert.equal(page.system,'E2')
  assert.equal(page.total,0)
  assert.deepEqual(page.rows,[])
})

async function journal(start, total, days, order = 'descending') {
  fixture(true)
  document.querySelectorAll('th')[3].setAttribute('aria-sort', order)
  const tbody = document.querySelector('tbody')
  const template = tbody.rows[0]
  tbody.replaceChildren(...days.map(day => {
    const row = template.cloneNode(true)
    row.cells[3].textContent = day + ' 12:00:00'
    return row
  }))
  const end = total ? start + days.length - 1 : 0
  document.querySelector('.dataTables_info').textContent =
    'Showing ' + start + ' to ' + end + ' of ' + total + ' entries'
  return capture('one')
}

test('journal sur plusieurs pages, relecture et recouvrement sans dédoublonner deux opérations identiques', async () => {
  const state = empty()
  fixture()
  append(state, await capture('one'), date)
  for (const sys of ['MAG','E2']) append(state, blank(sys), date)
  const first = await journal(1, 4, [date, date])
  const second = await journal(3, 4, ['2026-01-01', '2025-12-31'])
  append(state, first, date)
  append(state, first, date)
  assert.equal(state.log.length, 2)
  assert(partialLog(state))
  assert.equal(snapshot(state, '').lines[0].event, 'unknown', 'jour à cheval sur deux pages')
  append(state, await journal(2, 4, [date, '2026-01-01']), date)
  assert.equal(state.log.length, 3)
  assert.equal(snapshot(state, '').lines[0].event, 'Demo')
  append(state, second, date)
  append(state, first, date)
  assert(!partialLog(state))
  assert.equal(state.log.length, 4)
  const result = snapshot(state, '')
  assert.deepEqual(result.operations.map(op => op.date), [date, date, '2026-01-01','2025-12-31'])
  assert.deepEqual(Object.keys(result.operations[0]).sort(), ['cost','date','event','system'])
  assert(!JSON.stringify(result).includes(first.rows[0].key))
  assert(!JSON.stringify(state).includes(fake))
})

test('journal refusé sans mutation en cas de trou, de changement ou de dates désordonnées', async () => {
  const first = await journal(1, 3, ['2026-01-01'])
  const second = await journal(2, 3, ['2025-12-31'])
  const state = empty()
  assert.throws(() => append(state, second, date), /ligne 1/)
  assert.deepEqual(state, empty())
  append(state, first, date)
  const valid = structuredClone(state)
  for (const page of [
    {...second, start:3}, {...second, total:4}, {...second, order:'other'}, {...second, start:0},
    await journal(2, 3, [date]), await journal(2, 3, ['2025-12-30','2025-12-31']),
    await journal(2, 3, [date], 'ascending'),
    ...Object.entries({key:'other', system:'MAG', date:'2025-12-30', event:'Renew', cost:2})
      .map(([k,v]) => ({...first, rows:[{...first.rows[0], [k]:v}, second.rows[0]]}))
  ]) {
    assert.throws(() => append(state, page, date))
    assert.deepEqual(state, valid)
  }
  append(state, second, date)
  assert.equal(state.log.length, 2)
  const blankState = empty()
  append(blankState, await journal(0,0,[]), date)
  assert(!partialLog(blankState))
  assert.equal(blankState.log.length, 0)
})

test('plafond de 10 000 opérations, page excédentaire refusée sans tronquer le lot', async () => {
  const state = empty()
  for (const sys of ['M3U','MAG','E2']) append(state, blank(sys), date)
  const page = await journal(1, MAX_OPERATIONS + 1, [date])
  for (let start=1; start<=MAX_OPERATIONS; start+=1000) {
    append(state, {...page, start, rows: Array(1000).fill(page.rows[0])}, date)
  }
  assert.throws(() => append(state, {...page, start:MAX_OPERATIONS+1}, date), /10 000/)
  assert(partialLog(state))
  assert.equal(snapshot(state,'').operations.length, 10000)
  assert.throws(() => snapshot(state, '1000000001'), /Solde/)
})

test('fenêtre de capture, progression, refus et reprise après erreur de stockage sans perdre les listes', async t => {
  const first = await journal(1, 3, [date])
  const second = await journal(2, 3, [date])
  const state = {...empty(), date:today(), salt:'one'}
  for (const sys of ['M3U','MAG','E2']) append(state, blank(sys), state.date)
  let current = first, full = false, batch = structuredClone(state)
  const html = await readFile(new URL('popup.html',import.meta.url), 'utf8')
  const dom = new JSDOM(html)
  globalThis.document = dom.window.document
  globalThis.chrome = {
    storage:{session:{
      get: async () => ({batch:structuredClone(batch)}),
      set: async next => {
        if (full) throw Error('quota')
        batch = structuredClone(next.batch)
      },
      remove: async () => { batch = undefined }
    }},
    tabs:{query: async () => [{url:'https://cms-8k.net/logs?t=subs', id:1}]},
    scripting:{executeScript: async () => [{result:current}]}
  }
  t.after(() => { delete globalThis.chrome; dom.window.close() })
  await import('./popup.mjs')
  const el = id => document.getElementById(id)
  await el('read').onclick()
  assert.match(el('summary').textContent, /1 \/ 3.*ligne 2/)
  assert.match(el('save').textContent, /partiel/)
  full = true
  current = second
  await el('read').onclick()
  assert.equal(batch.log.length, 1)
  assert.match(el('note').textContent, /stockage/)
  await el('clearLog').onclick()
  assert.equal(batch.log.length, 1)
  assert.equal(el('read').disabled, false)
  full = false
  current = {...second, total:4}
  await el('read').onclick()
  assert.match(el('note').textContent, /Total ou tri/)
  assert(el('note').hasAttribute('data-error'))
  current = second
  await el('read').onclick()
  assert.equal(batch.log.length, 2)
  assert(!el('note').hasAttribute('data-error'))
  await el('clearLog').onclick()
  assert.deepEqual(batch, state)
  assert(el('clearLog').hidden)
  assert.equal(el('save').disabled, false)
  await el('clear').onclick()
  assert.equal(batch, undefined)
  assert(el('save').disabled)
})

test('date seule ou horodatée sans tri explicite, montant hors limite et dates incompatibles', async () => {
  const state = empty()
  fixture()
  append(state, await capture('one'), date)
  for (const sys of ['MAG','E2']) append(state, blank(sys), date)
  fixture(true)
  const cells = document.querySelectorAll('td')
  for (const suffix of ['', 'T23:59:59Z', 'T23:59:59.222-05:00', ' 12:00:00']) {
    cells[3].textContent = date + suffix
    const page = await capture('one')
    assert.equal(page.rows[0].date, date)
    append(state, page, date)
  }
  assert.equal(snapshot(state, '').lines[0].event, 'Demo')
  for (const badDate of ['2025-12-31','2026-01-03']) {
    const changed = structuredClone(state)
    changed.log[0].date = badDate
    assert.equal(snapshot(changed, '').lines[0].event, 'unknown')
  }
  cells[4].textContent = '1000000001'
  assert.match((await capture('one')).error, /Montant/)
})

test('limites des listes, des bouquets et du nombre d’octets UTF-8 du JSON', async () => {
  const state = empty()
  fixture()
  const page = await capture('one')
  const rows = Array(20000).fill({...page.rows[0],status:'disabled',online:false})
  state.lists.M3U = {...page, total:rows.length, rows}
  for (const sys of ['MAG','E2']) append(state, blank(sys), date)
  state.bouquets = Array(3001).fill('a')
  assert.throws(() => snapshot(state, ''), /capacité/)
  state.bouquets = Array(3000).fill('a')
  state.lists.M3U.total = rows.push(page.rows[0])
  assert.throws(() => snapshot(state, ''), /capacité/)
  rows.pop()
  state.lists.M3U.total = rows.length
  state.log = Array(10000).fill({...(await journal(1,1,[date])).rows[0],cost:1e9})
  state.logTotal = state.log.length
  assert(exportBlob(state, '1000000000').size <= 5_000_000)
  state.bouquets = Array(3000).fill('中'.repeat(160))
  assert(JSON.stringify(snapshot(state, '')).length < 5_000_000)
  assert.throws(() => exportBlob(state, ''), /5 Mo/)
})
