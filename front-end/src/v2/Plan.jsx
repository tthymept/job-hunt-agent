import { useEffect, useState } from 'react'

import { apiFetch, readResult, blockedForGuest, JSON_HEADERS } from '../api'
import { FactForm } from './Facts'
import { CopyButton, RuleIssues } from './Suggestions'

const TYPE_LABEL = {
  rewrite: 'Rewrite', add: 'Add', cut: 'Cut', skills: 'Skills line', header: 'Header', reorder: 'Reorder', budget: 'Length',
}
const MAX_OPTIONAL_SHOWN = 3
// Changes to the bullets themselves, as opposed to the header, order, skills or length
const BULLET_TYPES = ['rewrite', 'add', 'cut']
// Changes with text you can edit; a cut or a reorder can only be accepted or rejected
const TEXT_TYPES = ['rewrite', 'add', 'skills', 'header']
const REASONS = [
  ['too_long', 'Too long'], ['not_my_wording', 'Not my wording'], ['not_true', 'Not true'],
  ['not_relevant', 'Not relevant'], ['other', 'Other'],
]
const REASON_LABEL = Object.fromEntries(REASONS)
const CHECK_DELAY_MS = 500

const TYPE_SUMMARY = {
  header: 'Header line', reorder: 'Project order', skills: 'Skills line', budget: 'Length',
}

// One line saying what kinds of change there are, e.g. "Header line, Project
// order · no bullet changes needed"
function planSummary(changes, bulletChanges) {
  if (changes.length === 0) return 'Nothing to change.'
  const other = [...new Set(changes.filter(c => !BULLET_TYPES.includes(c.type)).map(c => TYPE_SUMMARY[c.type]))]
  const bullets = bulletChanges === 0
    ? 'no bullet changes needed'
    : `${bulletChanges} bullet change${bulletChanges === 1 ? '' : 's'}`
  return other.length ? `${other.join(', ')} · ${bullets}` : bullets.charAt(0).toUpperCase() + bullets.slice(1)
}

// Why a change can't simply be used yet: a claim no confirmed fact backs, or
// a warning from the checks (numbers from two facts, the wrong project)
function confirmReasons(c) {
  return [...c.unsupported.map(u => `"${u}" isn't in a confirmed fact`), ...c.warnings]
}

// "Internship Experience › EGCO › bullet 2" -> "EGCO", a project for a new fact
function projectOf(where) {
  const parts = (where || '').split(' › ')
  return parts.length >= 2 ? parts[1] : parts[0]
}

// Edit a change's text, with what it breaks checked as you type
function EditBox({ change: c, check, onSave, onCancel, busy }) {
  const [text, setText] = useState(c.decision?.finalText || c.newText || '')
  const [result, setResult] = useState(null)

  useEffect(() => {
    const timer = setTimeout(() => {
      if (text.trim()) check(c.id, text).then(setResult).catch(() => setResult(null))
    }, CHECK_DELAY_MS)
    return () => clearTimeout(timer)
  }, [text])

  return (
    <div className="change-edit">
      <textarea rows={3} value={text} onChange={e => setText(e.target.value)} aria-label="Your version" />
      {result && (
        <div className="change-check">
          {c.type !== 'header' && (
            <span className={result.lines > 2 ? 'check-bad' : ''}>
              {result.measured ? '' : 'About '}{result.lines} line{result.lines === 1 ? '' : 's'}
            </span>
          )}
          {result.unsupported.length > 0 && (
            <span className="check-bad">Not in your confirmed facts: {result.unsupported.join(', ')}</span>
          )}
          <RuleIssues issues={result.issues} />
        </div>
      )}
      <div className="fact-actions">
        <button className="btn sm primary" disabled={busy || !text.trim()} onClick={() => onSave(text)}>
          {busy ? 'Saving…' : 'Save my version'}
        </button>
        <button className="btn sm quiet" onClick={onCancel}>Cancel</button>
      </div>
    </div>
  )
}

const DECISION_LABEL = { accept: '✓ Accepted', edit: '✎ Edited', reject: '✗ Rejected' }

function ChangeCard({ change: c, act, check, locked }) {
  const [mode, setMode] = useState(null) // null, 'edit', 'reject' or 'fact'
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [note, setNote] = useState(null)
  const decision = c.decision

  async function send(payload) {
    if (blockedForGuest()) return
    setBusy(true)
    setError(null)
    try {
      await act(c.id, payload)
      setMode(null)
      setNote(null)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function addFact(values) {
    const res = await apiFetch(`/api/facts`, { method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(values) })
    await readResult(res, 'Could not add the fact.')
    setMode(null)
    setNote('Fact added. You can accept the change now.')
  }

  const open = next => !blockedForGuest() && setMode(next)
  const confirmFirst = c.status === 'confirm_first'
  const shownText = decision?.action === 'edit' ? decision.finalText : c.newText

  return (
    <div className={`change-card ${c.priority}${confirmFirst && !decision ? ' confirm-first' : ''}${decision ? ` decided ${decision.action}` : ''}`}>
      <div className="change-head">
        <span className={`change-priority ${c.priority}`}>{c.priority === 'must_fix' ? 'Must fix' : 'Optional'}</span>
        <span className="change-type">{TYPE_LABEL[c.type] || c.type}</span>
        <span className="change-where">{c.where}</span>
        {decision && (
          <span className={`change-decision ${decision.action}`}>
            {DECISION_LABEL[decision.action]}{decision.reasonTag && ` · ${REASON_LABEL[decision.reasonTag]}`}
          </span>
        )}
      </div>
      {c.original && (
        <div className="bullet-was"><span className="bullet-tag">{c.type === 'cut' ? 'Cut this' : 'Was'}</span>{c.original}</div>
      )}
      {shownText && mode !== 'edit' && (
        <div className="bullet-now">
          {decision?.action === 'edit' && <span className="bullet-tag">Your version</span>}
          <span className="bullet-text">{shownText}</span>
          <CopyButton text={shownText} />
        </div>
      )}
      {c.order && <ol className="change-order">{c.order.map(o => <li key={o}>{o}</li>)}</ol>}
      <div className="change-why">{c.reason}</div>
      {c.writer && !decision && (
        <div className={`change-writer${c.writer.passed ? '' : ' needs-edit'}`}>
          {c.writer.passed
            ? `Polished: the first draft had ${c.writer.problemsBefore.join('; ')}. Fixed and checked again.`
            : `Needs your edit: the writer couldn't fix ${c.writer.problemsBefore.join('; ')} in ${c.writer.turns} tries.`}
        </div>
      )}
      {c.facts.length > 0 && (
        <details className="change-facts">
          <summary>Based on {c.facts.length} of your facts</summary>
          <ul>{c.facts.map(f => <li key={f.id}>{f.text}</li>)}</ul>
        </details>
      )}
      {confirmFirst && !decision && (
        <div className="change-confirm"><b>Check before using:</b> {confirmReasons(c).join('. ')}.</div>
      )}
      {!decision && <RuleIssues issues={c.issues} />}

      {c.type !== 'budget' && !locked && (
        <div className="change-actions">
          {decision ? (
            <button className="btn sm quiet" disabled={busy} onClick={() => send({ action: 'undo' })}>Undo</button>
          ) : mode === 'edit' ? (
            <EditBox change={c} check={check} busy={busy}
              onSave={text => send({ action: 'edit', finalText: text })} onCancel={() => setMode(null)} />
          ) : mode === 'reject' ? (
            <div className="reason-chips">
              <span className="fit-note">Why? (optional)</span>
              {REASONS.map(([tag, label]) => (
                <button key={tag} className="btn sm" disabled={busy} onClick={() => send({ action: 'reject', reasonTag: tag })}>{label}</button>
              ))}
              <button className="btn sm quiet" disabled={busy} onClick={() => send({ action: 'reject' })}>No reason</button>
              <button className="btn sm quiet" onClick={() => setMode(null)}>Cancel</button>
            </div>
          ) : mode === 'fact' ? (
            <div className="change-edit">
              <FactForm
                initial={{ text: c.newText, project: projectOf(c.where), tools: [], metrics: c.unsupported }}
                saveLabel="Add fact"
                onSave={addFact}
                onCancel={() => setMode(null)}
              />
            </div>
          ) : (
            <>
              <button className="btn sm primary" disabled={busy || c.warnings?.length > 0}
                title={c.warnings?.length ? 'Edit this change first' : ''} onClick={() => send({ action: 'accept' })}>
                Accept
              </button>
              {TEXT_TYPES.includes(c.type) && <button className="btn sm" onClick={() => open('edit')}>Edit</button>}
              <button className="btn sm" onClick={() => open('reject')}>Reject</button>
              {confirmFirst && c.unsupported.length > 0 && (
                <button className="btn sm quiet" onClick={() => open('fact')}>Add as fact</button>
              )}
            </>
          )}
        </div>
      )}
      {note && <p className="fit-note change-msg">{note}</p>}
      {error && <p className="url-msg change-msg">{error}</p>}
    </div>
  )
}

// The CV as plain text: the header line, then each section and its entries
function cvText(final) {
  const lines = []
  if (final.header) lines.push(final.header, '')
  for (const section of final.cv.sections || []) {
    lines.push((section.title || '').toUpperCase())
    for (const entry of section.entries || []) {
      const about = [entry.heading, entry.subheading, entry.dates].filter(Boolean).join(' | ')
      if (about) lines.push(about)
      for (const bullet of entry.bullets || []) lines.push(`- ${bullet}`)
    }
    lines.push('')
  }
  return lines.join('\n').trim()
}

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`

function lengthText(delta, measured) {
  const about = measured ? '' : 'About '
  if (delta < 0) return `${about}${plural(-delta, 'line')} shorter than the CV you started from`
  if (delta === 0) return `${measured ? 'The' : 'About the'} same length as the CV you started from`
  return `${about}${plural(delta, 'line')} longer than the CV you started from`
}

// Whether the final CV still fits on one page, measured from the CV's PDF:
// [fits, text]. page is {pages, spareLines}; negative spareLines is lines over.
function pageText(page) {
  if (page.pages > 1) return [false, `The CV you started from is already ${page.pages} pages`]
  if (page.spareLines < 0) {
    return [false, `About ${plural(Math.ceil(-page.spareLines), 'line')} over one page: cut or shorten something before sending`]
  }
  const room = Math.floor(page.spareLines)
  return [true, room > 0 ? `Fits on one page, with room for ${plural(room, 'more line')}` : 'Fits on one page, just']
}

// What Finish review found when it checked the final CV as a whole. Only
// problems your changes brought in count; ones already in the CV you started
// from are listed out of the way.
function FinalCheck({ check }) {
  const fresh = check.problems.filter(p => p.new)
  const before = check.problems.filter(p => !p.new)
  // Measured: the page decides. Not measured: the CV may not get longer
  const [fits, fitText] = check.page ? pageText(check.page) : [check.lineDelta <= 0, null]
  const issues = fresh.length + (fits ? 0 : 1)
  return (
    <div className={`final-check ${check.status}`}>
      <b>{check.status === 'ready' ? '✓ Final check passed' : `⚠ Final check: ${plural(issues, 'thing')} to look at`}</b>
      <ul>
        {fitText && <li>{fits ? '✓' : '⚠'} {fitText}</li>}
        <li>{check.page || check.lineDelta <= 0 ? '✓' : '⚠'} {lengthText(check.lineDelta, Boolean(check.page))}
          {!check.page && <span className="fit-note"> · estimated: the CV's PDF couldn't be measured</span>}</li>
        {fresh.length === 0
          ? <li>✓ Your changes don't break any rule, including rules that compare lines with each other</li>
          : fresh.map((p, i) => <li key={i}>⚠ {p.message} <span className="fit-note">{p.where}</span></li>)}
        {check.undecided > 0 && <li>{plural(check.undecided, 'change')} you didn't decide on were left out</li>}
      </ul>
      {before.length > 0 && (
        <details className="final-before">
          <summary>{plural(before.length, 'problem')} already in the CV you started from</summary>
          <ul>{before.map((p, i) => <li key={i}>{p.message} <span className="fit-note">{p.where}</span></li>)}</ul>
        </details>
      )}
      <p className="fit-note">Your decisions are locked. To change them, run the tailoring again.</p>
    </div>
  )
}

// The CV the run started from, with every accepted or edited change made
function FinalCv({ final, review, finalCheck, onFinish }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  if (!final) return null
  const changed = new Set(final.changed)
  const undecided = review.total - review.reviewed

  async function finish() {
    if (blockedForGuest()) return
    setBusy(true)
    setError(null)
    try {
      await onFinish()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="card final-cv">
      <div className="fit-head">
        <h4>Final CV</h4>
        <span className="fit-note">{review.reviewed} of {review.total} changes reviewed</span>
      </div>
      <p className="fit-note">Your CV with every change you accepted or edited. Copy it into your CV file.</p>
      {finalCheck ? <FinalCheck check={finalCheck} /> : (
        <div className="finish-review">
          <button className="btn sm primary" disabled={busy} onClick={finish}>Finish review</button>
          <span className="fit-note">
            Locks your decisions and checks the whole CV: its length, and rules that compare lines with each other
            {undecided > 0 && `. ${plural(undecided, 'change')} you haven't decided on will be left out`}.
          </span>
          {error && <p className="url-msg change-msg">{error}</p>}
        </div>
      )}
      <div className="fact-actions">
        <CopyButton text={cvText(final)} label="Copy all" />
        <CopyButton text={final.changed.join('\n')} label={`Copy changed lines only (${final.changed.length})`} />
      </div>
      <details className="final-preview">
        <summary>Preview</summary>
        {final.header && <p className="final-header">{final.header}</p>}
        {(final.cv.sections || []).map((section, i) => (
          <div key={i}>
            <h5>{section.title}</h5>
            {(section.entries || []).map((entry, j) => (
              <div key={j}>
                <div className="final-entry">{[entry.heading, entry.subheading, entry.dates].filter(Boolean).join(' | ')}</div>
                <ul>
                  {(entry.bullets || []).map((b, k) => <li key={k} className={changed.has(b) ? 'final-changed' : ''}>{b}</li>)}
                </ul>
              </div>
            ))}
          </div>
        ))}
      </details>
    </div>
  )
}

// The planner's result: a verdict, the change cards to accept, edit or reject
// (must-fix first), what it chose to leave alone, and the final CV.
// Behaviour spec: "ready to send" shows at most 3 optional items; the rest
// are one click away.
export default function Plan({ run, trackingId, onRunUpdate }) {
  const [showAll, setShowAll] = useState(false)
  const plan = run.result.plan
  const { verdict, changes, keepAsIs } = plan
  const ready = verdict.status === 'ready'
  const must = changes.filter(c => c.priority === 'must_fix')
  const optional = changes.filter(c => c.priority === 'optional')
  const shownOptional = showAll ? optional : ready ? optional.slice(0, MAX_OPTIONAL_SHOWN) : []
  const hidden = optional.length - shownOptional.length
  const bulletChanges = changes.filter(c => BULLET_TYPES.includes(c.type)).length

  async function act(changeId, payload) {
    const res = await apiFetch(`/api/tracker/${trackingId}/tailor-run/changes/${changeId}`, {
      method: 'PUT',
      headers: JSON_HEADERS,
      body: JSON.stringify({ runId: run.runId, ...payload }),
    })
    onRunUpdate((await readResult(res, 'Could not save your decision.')).run)
  }

  async function check(changeId, text) {
    const res = await apiFetch(`/api/tracker/${trackingId}/tailor-run/changes/${changeId}/check`, {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify({ runId: run.runId, text }),
    })
    return readResult(res, 'Could not check the text.')
  }

  async function finish() {
    const res = await apiFetch(`/api/tracker/${trackingId}/tailor-run/finish`, {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify({ runId: run.runId }),
    })
    onRunUpdate((await readResult(res, 'Could not finish the review.')).run)
  }

  const cardProps = { act, check, locked: Boolean(run.finalCheck) }
  return (
    <div className="plan">
      <div className={`plan-verdict ${verdict.status}`}>
        {ready
          ? <>✓ Ready to send{shownOptional.length > 0 && ` · ${shownOptional.length} optional tweak${shownOptional.length === 1 ? '' : 's'}`}</>
          : <>{verdict.mustFix} must-fix change{verdict.mustFix === 1 ? '' : 's'}</>}
        <div className="plan-summary">{planSummary(changes, bulletChanges)}</div>
      </div>
      {changes.length === 0 && <p className="fit-note">No changes suggested: your CV already fits this job.</p>}
      {must.map(c => <ChangeCard key={c.id} change={c} {...cardProps} />)}
      {shownOptional.map(c => <ChangeCard key={c.id} change={c} {...cardProps} />)}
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
      <FinalCv final={run.finalCv} review={run.review} finalCheck={run.finalCheck} onFinish={finish} />
    </div>
  )
}
