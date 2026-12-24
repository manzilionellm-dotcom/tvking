import { test } from 'node:test'
import assert from 'node:assert/strict'
import { JSDOM } from 'jsdom'
import { capture } from './capture.mjs'
import { append, complete, snapshot } from './snapshot.mjs'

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
