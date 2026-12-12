import { useEffect, useState } from 'react'

import { apiFetch, readResult, blockedForGuest, JSON_HEADERS } from '../api'

const POLL_MS = 2000
const LIVE = ['queued', 'running']
const ANSWERS = [['mine', 'Mine'], ['teammate', "Teammate's (removes it)"], ['unsure', 'Not sure']]
const ANSWER_LABEL = { mine: 'Mine', teammate: "Teammate's: removed", unsure: 'Not sure' }

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`

// One question about whose work a GitHub fact is
function Question({ q, onAnswer }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  async function answer(value) {
    if (blockedForGuest()) return
    setBusy(true)
    setError(null)
    try {
      await onAnswer(q.id, value)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="gh-question">
      <div className="fact-text">Did you do this yourself? <i>{q.fact}</i></div>
      <div className="fit-note">{q.why}.</div>
      {q.answer ? (
        <div className="fact-ok">{ANSWER_LABEL[q.answer]}</div>
      ) : (
        <div className="facts-buttons">
          {ANSWERS.map(([value, label]) => (
            <button key={value} className="btn sm" disabled={busy} onClick={() => answer(value)}>{label}</button>
          ))}
        </div>
      )}
      {error && <p className="url-msg">{error}</p>}
    </div>
  )
}

// What an import found: how many facts it added, and what it left out and why
function Summary({ run }) {
  const r = run.result
  if (!r) return null
  return (
    <>
      <p className="facts-msg">
        {r.added
          ? `Added ${plural(r.added, 'fact')} from ${plural(r.repos.length, 'repository')}, unconfirmed (below, marked From GitHub). Confirm the ones that are true and your own work.`
          : `No new facts from ${plural(r.repos.length, 'repository')}.`}
        {run.stoppedReason && ` Stopped early: ${run.stoppedReason}.`}
      </p>
      {(r.duplicates.length > 0 || r.dropped.length > 0) && (
        <details className="gh-left-out">
          <summary>Left out: {r.duplicates.length} you already have, {r.dropped.length} that its source didn't back</summary>
          <ul>
            {r.duplicates.map((d, i) => <li key={`d${i}`}>{d.text} <span className="fit-note">· same as “{d.sameAs}”</span></li>)}
            {r.dropped.map((d, i) => <li key={`x${i}`}>{d.text} <span className="fit-note">· {d.repo}: {d.reason}</span></li>)}
          </ul>
        </details>
      )}
    </>
  )
}

// Import from GitHub: reads your public repositories in the background and
// adds facts for you to confirm. setFacts gets the new list when it's done.
export default function GithubImport({ setFacts, onClose }) {
  const [run, setRun] = useState(undefined) // undefined while loading, null when never run
  const [username, setUsername] = useState('')
  const [error, setError] = useState(null)
  const live = run && LIVE.includes(run.status)

  // Load the latest import, then keep polling while it's going
  useEffect(() => {
    let timer
    let cancelled = false
    async function load() {
      try {
        const data = await readResult(await apiFetch(`/api/facts/import-github`), 'Could not load the GitHub import.')
        if (cancelled) return
        setRun(data.run ?? null)
        if (data.run?.username) setUsername(u => u || data.run.username)
        if (data.run && LIVE.includes(data.run.status)) timer = setTimeout(load, POLL_MS)
        else if (data.run?.status === 'done') {
          const facts = await readResult(await apiFetch(`/api/facts`), 'Could not load your facts.')
          if (!cancelled) setFacts(facts.facts)
        }
      } catch (err) {
        if (!cancelled) setError(err.message)
      }
    }
    load()
    return () => { cancelled = true; clearTimeout(timer) }
  }, [run?.runId, live])

  async function start(e) {
    e.preventDefault()
    if (blockedForGuest()) return
    setError(null)
    try {
      const res = await apiFetch(`/api/facts/import-github`, {
        method: 'POST', headers: JSON_HEADERS, body: JSON.stringify({ username }),
      })
      setRun((await readResult(res, 'Could not start the GitHub import.')).run)
    } catch (err) {
      setError(err.message)
    }
  }

  async function answer(id, value) {
    const res = await apiFetch(`/api/facts/import-github/answers/${id}`, {
      method: 'POST', headers: JSON_HEADERS, body: JSON.stringify({ answer: value }),
    })
    const data = await readResult(res, 'Could not save your answer.')
    setRun(data.run)
    setFacts(data.facts)
  }

  const open = (run?.questions || []).filter(q => !q.answer).length
  return (
    <div className="card gh-import">
      <div className="fact-group-head">
        <h3>Import from GitHub</h3>
        <button className="btn sm quiet" onClick={onClose}>Close</button>
      </div>
      <p className="fit-note">
        Reads your public repositories (the most recently active, not forks) and adds facts from them for you to
        confirm. Nothing is used for tailoring until you confirm it.
      </p>
      {!live && (
        <form className="gh-form" onSubmit={start}>
          <input value={username} onChange={e => setUsername(e.target.value)} placeholder="GitHub username"
            aria-label="GitHub username" />
          <button className="btn sm primary" disabled={!username.trim()}>{run ? 'Read again' : 'Read my GitHub'}</button>
        </form>
      )}
      {error && <p className="url-msg">{error}</p>}
      {run && (
        <>
          {(live || run.status === 'failed') && run.log?.length > 0 && (
            <ul className="gh-log">{run.log.slice(-6).map((line, i) => <li key={i}>{line}</li>)}</ul>
          )}
          {live && <p className="fit-note">Reading… this takes about a minute. You can leave this page.</p>}
          {run.status === 'failed' && <p className="url-msg">{run.stoppedReason}</p>}
          {run.status === 'done' && <Summary run={run} />}
          {run.questions?.length > 0 && (
            <div className="gh-questions">
              <div className="fit-note">
                {open ? `${plural(open, 'question')} about whose work a fact is:` : 'Your answers:'}
              </div>
              {run.questions.map(q => <Question key={q.id} q={q} onAnswer={answer} />)}
            </div>
          )}
        </>
      )}
    </div>
  )
}
