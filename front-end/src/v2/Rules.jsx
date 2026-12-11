import { useState } from 'react'

import { apiFetch, readResult, blockedForGuest, JSON_HEADERS } from '../api'
import Icon from './Icon'

// The settings a rule can have (its params), with a label and a hint each
const PARAM_INFO = {
  chars_per_line: ['Characters per line', 'The longest bullet that fits on one line in your CV.'],
  orphan_fraction: ['Shortest second line', 'As a share of a line: 0.25 means a quarter of a line.'],
  inflated_words: ['Words to flag', 'Comma separated.'],
  skill_aliases: ['Other words that show a skill', 'One skill per line, e.g. Git: GitHub, GitLab'],
}

const SOURCE_LABEL = { default: 'default', user: 'mine', learned: 'learned' }

// Params <-> what the form fields show: numbers as they are, lists comma
// separated, and skill aliases as "Skill: word, word" lines
function paramsToFields(params) {
  return Object.fromEntries(Object.entries(params).map(([name, value]) => {
    if (Array.isArray(value)) return [name, value.join(', ')]
    if (value && typeof value === 'object') {
      return [name, Object.entries(value).map(([skill, words]) => `${skill}: ${words.join(', ')}`).join('\n')]
    }
    return [name, String(value)]
  }))
}

function fieldsToParams(fields, original) {
  const split = text => text.split(',').map(s => s.trim()).filter(Boolean)
  return Object.fromEntries(Object.entries(fields).map(([name, text]) => {
    const was = original[name]
    if (Array.isArray(was)) return [name, split(text)]
    if (was && typeof was === 'object') {
      const pairs = text.split('\n').map(line => line.split(':')).filter(([skill, words]) => skill.trim() && words)
      return [name, Object.fromEntries(pairs.map(([skill, words]) => [skill.trim(), split(words)]))]
    }
    return [name, Number(text)]
  }))
}

function ParamsForm({ rule, onSave, onCancel }) {
  const [fields, setFields] = useState(paramsToFields(rule.params))
  const [error, setError] = useState(null)
  const [saving, setSaving] = useState(false)

  async function submit(e) {
    e.preventDefault()
    setSaving(true)
    setError(null)
    try {
      await onSave({ params: fieldsToParams(fields, rule.params) })
    } catch (err) {
      setError(err.message)
      setSaving(false)
    }
  }

  return (
    <form className="rule-form" onSubmit={submit}>
      {Object.entries(fields).map(([name, value]) => {
        const [label, hint] = PARAM_INFO[name] || [name, '']
        const isNumber = typeof rule.params[name] === 'number'
        return (
          <div className="field-row" key={name}>
            <label>{label} <span className="field-hint">{hint}</span></label>
            {isNumber ? (
              <input type="number" step="any" value={value} onChange={e => setFields({ ...fields, [name]: e.target.value })} />
            ) : (
              <textarea rows={4} value={value} onChange={e => setFields({ ...fields, [name]: e.target.value })} />
            )}
          </div>
        )
      })}
      {error && <div className="url-msg">{error}</div>}
      <div className="fact-actions">
        <button className="btn sm primary" disabled={saving}>{saving ? 'Saving…' : 'Save settings'}</button>
        <button type="button" className="btn sm quiet" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  )
}

function TextForm({ initial, saveLabel, onSave, onCancel, scopes }) {
  const [text, setText] = useState(initial?.text || '')
  const [scope, setScope] = useState(initial?.scope || 'all')
  const [error, setError] = useState(null)
  const [saving, setSaving] = useState(false)

  async function submit(e) {
    e.preventDefault()
    setSaving(true)
    setError(null)
    try {
      await onSave(scopes ? { text, scope } : { text })
    } catch (err) {
      setError(err.message)
      setSaving(false)
    }
  }

  return (
    <form className="rule-form" onSubmit={submit}>
      <textarea rows={2} value={text} onChange={e => setText(e.target.value)} required
        placeholder="e.g. Never use the word 'utilize'" />
      {scopes && (
        <div className="field-row rule-scope">
          <label>Applies to</label>
          <select value={scope} onChange={e => setScope(e.target.value)}>
            <option value="all">All jobs</option>
            {Object.entries(scopes).map(([key, label]) => (
              <option key={key} value={`company_type:${key}`}>Only {label}</option>
            ))}
          </select>
        </div>
      )}
      {error && <div className="url-msg">{error}</div>}
      <div className="fact-actions">
        <button className="btn sm primary" disabled={saving}>{saving ? 'Saving…' : saveLabel}</button>
        <button type="button" className="btn sm quiet" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  )
}

function RuleRow({ rule, onChange, onRemove }) {
  const [mode, setMode] = useState(null) // null, 'text' or 'params'
  const [busy, setBusy] = useState(false)

  async function save(changes) {
    const res = await apiFetch(`/api/rules/${rule.id}`, {
      method: 'PATCH',
      headers: JSON_HEADERS,
      body: JSON.stringify(changes),
    })
    onChange(await readResult(res, 'Could not save the rule.'))
  }

  // For the toggle and reset: no form to show the error in
  async function quickSave(changes) {
    if (blockedForGuest()) return
    setBusy(true)
    try {
      await save(changes)
    } catch (err) {
      alert(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function remove() {
    if (blockedForGuest()) return
    setBusy(true)
    try {
      await readResult(await apiFetch(`/api/rules/${rule.id}`, { method: 'DELETE' }), 'Could not delete the rule.')
      onRemove(rule.id)
    } catch (err) {
      alert(err.message)
      setBusy(false)
    }
  }

  const open = next => !blockedForGuest() && setMode(next)
  const hasParams = Object.keys(rule.params).length > 0

  return (
    <li className={`rule${rule.active ? '' : ' off'}`}>
      <input
        type="checkbox"
        checked={rule.active}
        disabled={busy}
        onChange={e => quickSave({ active: e.target.checked })}
        aria-label={rule.active ? 'Turn this rule off' : 'Turn this rule on'}
      />
      <div className="rule-main">
        {mode === 'text' ? (
          <TextForm
            initial={rule}
            saveLabel="Save"
            onSave={async values => { await save(values); setMode(null) }}
            onCancel={() => setMode(null)}
          />
        ) : (
          <div className="rule-text">{rule.text}</div>
        )}
        <div className="rule-tags">
          <span className={`rule-tag ${rule.source}`}>{SOURCE_LABEL[rule.source]}</span>
          {rule.checked === 'code' && <span className="rule-tag">checked by code</span>}
          {rule.checked === 'later' && <span className="rule-tag">checked in a later step</span>}
          {rule.edited && (
            <>
              <span className="rule-tag">edited</span>
              <button className="linkbtn" disabled={busy} onClick={() => quickSave({ reset: true })}>Reset to default</button>
            </>
          )}
        </div>
        {mode === 'params' && (
          <ParamsForm rule={rule} onSave={async values => { await save(values); setMode(null) }} onCancel={() => setMode(null)} />
        )}
      </div>
      <div className="fact-side">
        {hasParams && (
          <button className="iconbtn" title="Settings" aria-label="Rule settings" onClick={() => open(mode === 'params' ? null : 'params')}>
            <Icon name="settings" size={14} />
          </button>
        )}
        {/* A hard rule's wording describes its check in code, so only soft rules are edited */}
        {rule.kind === 'soft' && (
          <button className="iconbtn" title="Edit wording" aria-label="Edit rule" onClick={() => open('text')}>
            <Icon name="pencil" size={14} />
          </button>
        )}
        {rule.source !== 'default' && (
          <button className="iconbtn danger" title="Delete" aria-label="Delete rule" disabled={busy} onClick={remove}>
            <Icon name="trash" size={14} />
          </button>
        )}
      </div>
    </li>
  )
}

function RuleGroup({ title, hint, rules, onChange, onRemove }) {
  if (rules.length === 0) return null
  return (
    <div className="card fact-group">
      <div className="fact-group-head">
        <h3>{title}</h3>
      </div>
      {hint && <p className="rule-hint">{hint}</p>}
      <ul className="fact-list">
        {rules.map(r => <RuleRow key={r.id} rule={r} onChange={onChange} onRemove={onRemove} />)}
      </ul>
    </div>
  )
}

// The CV rules tailoring follows. rules is null while loading.
export default function Rules({ rules, setRules, companyTypes, locked, loadError }) {
  const [adding, setAdding] = useState(false)

  async function addRule(values) {
    const res = await apiFetch(`/api/rules`, { method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(values) })
    const rule = await readResult(res, 'Could not add the rule.')
    setRules(prev => [...prev, rule])
    setAdding(false)
  }

  const replaceRule = updated => setRules(prev => prev.map(r => (r.id === updated.id ? updated : r)))
  const removeRule = id => setRules(prev => prev.filter(r => r.id !== id))

  if (locked) {
    return (
      <div className="card facts-empty">
        <Icon name="lock" size={15} /> Your CV rules are hidden in guest view.{' '}
        <button className="btn sm primary" onClick={blockedForGuest}>Enter access key</button>
      </div>
    )
  }
  if (loadError) return <div className="card facts-empty">{loadError}</div>
  if (rules === null) return <div className="none">Loading rules…</div>

  const groupProps = { onChange: replaceRule, onRemove: removeRule }
  const forAllJobs = rules.filter(r => r.kind === 'soft' && r.scope === 'all')

  return (
    <>
      <div className="facts-toolbar">
        <p className="facts-intro rule-intro">
          The rules CV tailoring follows. Every rule you leave on is given to the AI, and the ones checked by code
          show a badge on suggested bullets when they're broken.
        </p>
        <button className="btn sm primary" onClick={() => !blockedForGuest() && setAdding(true)}>
          <Icon name="plus" size={13} /> Add rule
        </button>
      </div>

      {adding && (
        <div className="card fact-new">
          <TextForm saveLabel="Add rule" scopes={companyTypes} onSave={addRule} onCancel={() => setAdding(false)} />
        </div>
      )}

      <RuleGroup
        title="Hard rules"
        hint="Must hold. A rule broken here shows a red badge."
        rules={rules.filter(r => r.kind === 'hard')}
        {...groupProps}
      />
      <RuleGroup
        title="Style rules"
        hint="Preferences. The ones checked by code show an amber badge; the rest guide the AI."
        rules={forAllJobs}
        {...groupProps}
      />
      {Object.entries(companyTypes).map(([key, label]) => (
        <RuleGroup
          key={key}
          title={`Only for ${label}`}
          rules={rules.filter(r => r.scope === `company_type:${key}`)}
          {...groupProps}
        />
      ))}
    </>
  )
}
