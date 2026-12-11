import { useState } from 'react'

import { CopyButton, RuleIssues } from './Suggestions'

const TYPE_LABEL = {
  rewrite: 'Rewrite', add: 'Add', cut: 'Cut', skills: 'Skills line', header: 'Header', reorder: 'Reorder', budget: 'Length',
}
const MAX_OPTIONAL_SHOWN = 3
// Changes to the bullets themselves, as opposed to the header, order, skills or length
const BULLET_TYPES = ['rewrite', 'add', 'cut']

// One line saying what kinds of change there are, e.g. "Header and project
// order only · no bullet changes needed"
function planSummary(changes, bulletChanges) {
  if (changes.length === 0) return 'Nothing to change.'
  const other = [...new Set(changes.filter(c => !BULLET_TYPES.includes(c.type)).map(c => TYPE_SUMMARY[c.type]))]
  const bullets = bulletChanges === 0
    ? 'no bullet changes needed'
    : `${bulletChanges} bullet change${bulletChanges === 1 ? '' : 's'}`
  return other.length ? `${other.join(', ')} · ${bullets}` : bullets.charAt(0).toUpperCase() + bullets.slice(1)
}

const TYPE_SUMMARY = {
  header: 'Header line', reorder: 'Project order', skills: 'Skills line', budget: 'Length',
}

// Why a change can't simply be used yet: a claim no confirmed fact backs, or
// a warning from the checks (numbers from two facts, the wrong project)
function confirmReasons(c) {
  return [...c.unsupported.map(u => `"${u}" isn't in a confirmed fact`), ...c.warnings]
}

function ChangeCard({ change: c }) {
  return (
    <div className={`change-card ${c.priority}${c.status === 'confirm_first' ? ' confirm-first' : ''}`}>
      <div className="change-head">
        <span className={`change-priority ${c.priority}`}>{c.priority === 'must_fix' ? 'Must fix' : 'Optional'}</span>
        <span className="change-type">{TYPE_LABEL[c.type] || c.type}</span>
        <span className="change-where">{c.where}</span>
      </div>
      {c.original && (
        <div className="bullet-was"><span className="bullet-tag">{c.type === 'cut' ? 'Cut this' : 'Was'}</span>{c.original}</div>
      )}
      {c.newText && (
        <div className="bullet-now">
          <span className="bullet-text">{c.newText}</span>
          <CopyButton text={c.newText} />
        </div>
      )}
      {c.order && <ol className="change-order">{c.order.map(o => <li key={o}>{o}</li>)}</ol>}
      <div className="change-why">{c.reason}</div>
      {c.facts.length > 0 && (
        <details className="change-facts">
          <summary>Based on {c.facts.length} of your facts</summary>
          <ul>{c.facts.map(f => <li key={f.id}>{f.text}</li>)}</ul>
        </details>
      )}
      {c.status === 'confirm_first' && (
        <div className="change-confirm"><b>Check before using:</b> {confirmReasons(c).join('. ')}.</div>
      )}
      <RuleIssues issues={c.issues} />
    </div>
  )
}

// The planner's result: a verdict, the change cards (must-fix first), and
// what it chose to leave alone. Behaviour spec: "ready to send" shows at most
// 3 optional items; the rest are one click away.
export default function Plan({ plan }) {
  const [showAll, setShowAll] = useState(false)
  const { verdict, changes, keepAsIs } = plan
  const ready = verdict.status === 'ready'
  const must = changes.filter(c => c.priority === 'must_fix')
  const optional = changes.filter(c => c.priority === 'optional')
  const shownOptional = showAll ? optional : ready ? optional.slice(0, MAX_OPTIONAL_SHOWN) : []
  const hidden = optional.length - shownOptional.length
  const bulletChanges = changes.filter(c => BULLET_TYPES.includes(c.type)).length

  return (
    <div className="plan">
      <div className={`plan-verdict ${verdict.status}`}>
        {ready
          ? <>✓ Ready to send{shownOptional.length > 0 && ` · ${shownOptional.length} optional tweak${shownOptional.length === 1 ? '' : 's'}`}</>
          : <>{verdict.mustFix} must-fix change{verdict.mustFix === 1 ? '' : 's'}</>}
        <div className="plan-summary">{planSummary(changes, bulletChanges)}</div>
      </div>
      {changes.length === 0 && <p className="fit-note">No changes suggested: your CV already fits this job.</p>}
      {must.map(c => <ChangeCard key={c.id} change={c} />)}
      {shownOptional.map(c => <ChangeCard key={c.id} change={c} />)}
      {hidden > 0 && (
        <button className="btn sm quiet" onClick={() => setShowAll(true)}>
          Show {hidden} {ready ? 'more ' : ''}optional change{hidden === 1 ? '' : 's'}
        </button>
      )}
      {keepAsIs.length > 0 && (
        <details className="plan-keep">
          <summary>Keep as is ({keepAsIs.length})</summary>
          <ul>{keepAsIs.map(k => <li key={k.where}><b>{k.where}</b>: {k.why}</li>)}</ul>
        </details>
      )}
      <p className="fit-note">Copy the new text into your CV file. Accept, edit and reject buttons come next.</p>
    </div>
  )
}
