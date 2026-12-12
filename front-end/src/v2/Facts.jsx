import { useId, useState } from 'react'

import { apiFetch, readResult, blockedForGuest, JSON_HEADERS } from '../api'
import GithubImport from './GithubImport'
import Icon from './Icon'

// The tools and metrics inputs are comma separated: "a, b" <-> ['a', 'b']
const toList = text => text.split(',').map(s => s.trim()).filter(Boolean)
const toText = list => (list || []).join(', ')

function sourceLabel(fact) {
  if (fact.source === 'cv') return `From your CV › ${fact.sourceRef}`
  if (fact.source === 'github') return `From GitHub › ${fact.sourceRef}`
  return 'Added by you'
}

// Add a fact, or edit one. onSave gets { project, text, tools, metrics } and
// throws with the server's message if saving fails.
export function FactForm({ initial, saveLabel, onSave, onCancel }) {
  const [text, setText] = useState(initial?.text || '')
  const [project, setProject] = useState(initial?.project || '')
  const [tools, setTools] = useState(toText(initial?.tools))
  const [metrics, setMetrics] = useState(toText(initial?.metrics))
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState(null)
  const id = useId() // keeps label links unique when two forms are open

  async function submit(e) {
    e.preventDefault()
    setSaving(true)
    setError(null)
    try {
      await onSave({ project, text, tools: toList(tools), metrics: toList(metrics) })
    } catch (err) {
      setError(err.message)
      setSaving(false)
    }
  }

  return (
    <form className="fact-form" onSubmit={submit}>
      <div className="field-row">
        <label htmlFor={`${id}-text`}>Fact</label>
        <textarea id={`${id}-text`} rows={2} value={text} onChange={e => setText(e.target.value)} required
          placeholder="One true thing you did, e.g. Cut Fabric capacity 86% by merging 10 plant notebooks into one pipeline" />
      </div>
      <div className="field-grid">
        <div className="field-row">
          <label htmlFor={`${id}-project`}>Project or role</label>
          <input id={`${id}-project`} value={project} onChange={e => setProject(e.target.value)} required placeholder="e.g. EGCO, Data Engineering Intern" />
        </div>
        <div className="field-row">
          <label htmlFor={`${id}-tools`}>Tools <span className="field-hint">comma separated</span></label>
          <input id={`${id}-tools`} value={tools} onChange={e => setTools(e.target.value)} placeholder="e.g. PySpark, Microsoft Fabric" />
        </div>
      </div>
      <div className="field-row">
        <label htmlFor={`${id}-metrics`}>Numbers and results <span className="field-hint">comma separated</span></label>
        <input id={`${id}-metrics`} value={metrics} onChange={e => setMetrics(e.target.value)} placeholder="e.g. 86%, 10 plants" />
      </div>
      {error && <div className="url-msg">{error}</div>}
      <div className="fact-actions">
        <button className="btn sm primary" disabled={saving}>{saving ? 'Saving…' : saveLabel}</button>
        <button type="button" className="btn sm quiet" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  )
}

function FactRow({ fact, onChange, onRemove }) {
  const [editing, setEditing] = useState(false)
  const [askingDelete, setAskingDelete] = useState(false)
  const [busy, setBusy] = useState(false)

  async function save(changes) {
    const res = await apiFetch(`/api/facts/${fact.id}`, {
      method: 'PATCH',
      headers: JSON_HEADERS,
      body: JSON.stringify(changes),
    })
    onChange(await readResult(res, 'Could not save the fact.'))
  }

  async function confirm() {
    if (blockedForGuest()) return
    setBusy(true)
    try {
      await save({ confirmed: true })
    } catch (err) {
      alert(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function remove() {
    setBusy(true)
    try {
      await readResult(await apiFetch(`/api/facts/${fact.id}`, { method: 'DELETE' }), 'Could not delete the fact.')
      onRemove(fact.id)
    } catch (err) {
      alert(err.message)
      setBusy(false)
    }
  }

  if (editing) {
    return (
      <li className="fact editing">
        {/* Saving an edit confirms it: you've just read it and fixed it */}
        <FactForm
          initial={fact}
          saveLabel="Save and confirm"
          onSave={async values => { await save({ ...values, confirmed: true }); setEditing(false) }}
          onCancel={() => setEditing(false)}
        />
      </li>
    )
  }

  const tags = [...fact.tools.map(t => ['tool', t]), ...fact.metrics.map(m => ['metric', m])]
  return (
    <li className={`fact${fact.confirmed ? ' confirmed' : ''}`}>
      <div className="fact-main">
        <div className="fact-text">{fact.text}</div>
        {tags.length > 0 && (
          <div className="fact-tags">
            {tags.map(([kind, value]) => <span key={kind + value} className={`badge ${kind}`}>{value}</span>)}
          </div>
        )}
        <div className="fact-source">{sourceLabel(fact)}</div>
      </div>
      <div className="fact-side">
        {askingDelete ? (
          <>
            <span className="fact-ask">Delete this fact?</span>
            <button className="btn sm" onClick={remove} disabled={busy}>Delete</button>
            <button className="btn sm quiet" onClick={() => setAskingDelete(false)}>Keep</button>
          </>
        ) : (
          <>
            {fact.confirmed
              ? <span className="fact-ok"><Icon name="check" size={13} /> Confirmed</span>
              : <button className="btn sm primary" onClick={confirm} disabled={busy}>Confirm</button>}
            <button className="iconbtn" title="Edit" aria-label="Edit fact" onClick={() => !blockedForGuest() && setEditing(true)}>
              <Icon name="pencil" size={14} />
            </button>
            <button className="iconbtn danger" title="Delete" aria-label="Delete fact" onClick={() => !blockedForGuest() && setAskingDelete(true)}>
              <Icon name="trash" size={14} />
            </button>
          </>
        )}
      </div>
    </li>
  )
}

// Facts grouped by project, in the order they were first added
function groupByProject(facts) {
  const groups = new Map()
  for (const fact of facts) {
    if (!groups.has(fact.project)) groups.set(fact.project, [])
    groups.get(fact.project).push(fact)
  }
  return [...groups].map(([project, items]) => ({ project, facts: items }))
}

// The fact bank: what CV tailoring is allowed to claim. facts is null while
// loading; loadError is set when the list couldn't be fetched.
export default function Facts({ facts, setFacts, locked, loadError, hasCv }) {
  const [filter, setFilter] = useState('all') // 'all' or 'todo'
  const [adding, setAdding] = useState(false)
  const [seeding, setSeeding] = useState(false)
  const [importing, setImporting] = useState(false)
  const [message, setMessage] = useState(null)

  async function findFacts() {
    if (blockedForGuest()) return
    setSeeding(true)
    setMessage(null)
    try {
      const data = await readResult(await apiFetch(`/api/facts/seed`, { method: 'POST' }), 'Reading facts from your CV failed.')
      setFacts(data.facts)
      setMessage(data.added
        ? `Found ${data.added} new fact${data.added === 1 ? '' : 's'}. Read each one and confirm it if it's true and your own work.`
        : 'No new facts: every line of your CV has been read already.')
    } catch (err) {
      setMessage(err.message)
    } finally {
      setSeeding(false)
    }
  }

  async function addFact(values) {
    const res = await apiFetch(`/api/facts`, { method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(values) })
    const fact = await readResult(res, 'Could not add the fact.')
    setFacts(prev => [...prev, fact])
    setAdding(false)
  }

  async function confirmAll(ids) {
    if (blockedForGuest()) return
    try {
      const res = await apiFetch(`/api/facts/confirm`, { method: 'POST', headers: JSON_HEADERS, body: JSON.stringify({ ids }) })
      setFacts((await readResult(res, 'Could not confirm the facts.')).facts)
    } catch (err) {
      alert(err.message)
    }
  }

  const replaceFact = updated => setFacts(prev => prev.map(f => (f.id === updated.id ? updated : f)))
  const removeFact = id => setFacts(prev => prev.filter(f => f.id !== id))

  if (locked) {
    return (
      <div className="card facts-empty">
        <Icon name="lock" size={15} /> Facts are hidden in guest view.{' '}
        <button className="btn sm primary" onClick={blockedForGuest}>Enter access key</button>
      </div>
    )
  }
  if (loadError) return <div className="card facts-empty">{loadError}</div>
  if (facts === null) return <div className="none">Loading facts…</div>

  const toConfirm = facts.filter(f => !f.confirmed)
  const shown = filter === 'todo' ? toConfirm : facts

  return (
    <>
      <p className="facts-intro">
        CV tailoring only uses facts you've confirmed. Read each one: confirm it if it's true and your own work, fix
        the wording, or delete it.
      </p>
      <div className="facts-toolbar">
        <div className="seg">
          <button className={filter === 'all' ? 'active' : ''} onClick={() => setFilter('all')}>All ({facts.length})</button>
          <button className={filter === 'todo' ? 'active' : ''} onClick={() => setFilter('todo')}>To confirm ({toConfirm.length})</button>
        </div>
        <div className="facts-buttons">
          <button className="btn sm" onClick={findFacts} disabled={seeding || !hasCv} title={hasCv ? '' : 'Upload your CV first'}>
            {seeding ? 'Reading your CV…' : 'Find facts in my CV'}
          </button>
          <button className="btn sm" onClick={() => !blockedForGuest() && setImporting(true)}>Import from GitHub</button>
          <button className="btn sm primary" onClick={() => !blockedForGuest() && setAdding(true)}>
            <Icon name="plus" size={13} /> Add fact
          </button>
        </div>
      </div>
      {message && <div className="facts-msg">{message}</div>}
      {importing && <GithubImport setFacts={setFacts} onClose={() => setImporting(false)} />}

      {adding && (
        <div className="card fact-new">
          <FactForm saveLabel="Add fact" onSave={addFact} onCancel={() => setAdding(false)} />
        </div>
      )}

      {facts.length === 0 ? (
        <div className="card facts-empty">
          No facts yet. {hasCv
            ? 'Click Find facts in my CV to read them from your CV, or add one by hand.'
            : 'Upload your CV on the CV tab first, or add a fact by hand.'}
        </div>
      ) : shown.length === 0 ? (
        <div className="card facts-empty">Every fact is confirmed.</div>
      ) : (
        groupByProject(shown).map(group => {
          const unconfirmedIds = group.facts.filter(f => !f.confirmed).map(f => f.id)
          return (
            <div className="card fact-group" key={group.project}>
              <div className="fact-group-head">
                <h3>{group.project}</h3>
                {unconfirmedIds.length > 1 && (
                  <button className="btn sm quiet" onClick={() => confirmAll(unconfirmedIds)}>
                    Confirm all {unconfirmedIds.length}
                  </button>
                )}
              </div>
              <ul className="fact-list">
                {group.facts.map(f => <FactRow key={f.id} fact={f} onChange={replaceFact} onRemove={removeFact} />)}
              </ul>
            </div>
          )
        })
      )}
    </>
  )
}
