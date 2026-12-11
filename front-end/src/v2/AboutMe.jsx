import { useEffect, useId, useState } from 'react'

import { apiFetch, readJson, readResult, blockedForGuest, JSON_HEADERS } from '../api'
import Icon from './Icon'

// "Bangkok, Thailand" <-> ['Bangkok', 'Thailand']
const toList = text => text.split(',').map(s => s.trim()).filter(Boolean)
const toText = list => (list || []).join(', ')

// What the fit check compares each job with: year, graduation, availability,
// and where you can work
export default function AboutMe() {
  const [form, setForm] = useState(null) // null while loading
  const [locked, setLocked] = useState(false)
  const [loadError, setLoadError] = useState(null)
  const [saving, setSaving] = useState(false)
  const [message, setMessage] = useState(null)
  const id = useId()

  useEffect(() => {
    apiFetch(`/api/me/eligibility`)
      .then(readJson)
      .then(data => {
        const p = data.profile || {}
        setLocked(!!data.locked)
        setForm({
          yearOfStudy: p.yearOfStudy ?? '',
          graduation: p.graduation || '',
          availableFrom: p.availableFrom || '',
          availableTo: p.availableTo || '',
          locations: toText(p.locations),
          workAuthorisation: toText(p.workAuthorisation),
        })
      })
      .catch(() => setLoadError('Could not load your details. If this is a new setup, run migrations/011_jd_profile_eligibility.sql in Supabase.'))
  }, [])

  const set = field => e => setForm({ ...form, [field]: e.target.value })

  async function save(e) {
    e.preventDefault()
    if (blockedForGuest()) return
    setSaving(true)
    setMessage(null)
    try {
      const body = {
        yearOfStudy: form.yearOfStudy === '' ? null : Number(form.yearOfStudy),
        graduation: form.graduation || null,
        availableFrom: form.availableFrom || null,
        availableTo: form.availableTo || null,
        locations: toList(form.locations),
        workAuthorisation: toList(form.workAuthorisation),
      }
      const res = await apiFetch(`/api/me/eligibility`, { method: 'PUT', headers: JSON_HEADERS, body: JSON.stringify(body) })
      await readResult(res, 'Could not save your details.')
      setMessage('Saved. Every job\'s fit check now uses these.')
    } catch (err) {
      setMessage(err.message)
    } finally {
      setSaving(false)
    }
  }

  if (locked) {
    return (
      <div className="card facts-empty">
        <Icon name="lock" size={15} /> Your details are hidden in guest view.{' '}
        <button className="btn sm primary" onClick={blockedForGuest}>Enter access key</button>
      </div>
    )
  }
  if (loadError) return <div className="card facts-empty">{loadError}</div>
  if (!form) return <div className="none">Loading…</div>

  return (
    <>
      <p className="facts-intro">
        The fit check on each job compares its requirements with these. Leave anything blank that you'd rather
        not check.
      </p>
      <form className="card about-form" onSubmit={save}>
        <div className="field-grid">
          <div className="field-row">
            <label htmlFor={`${id}-year`}>Year of study</label>
            <select id={`${id}-year`} value={form.yearOfStudy} onChange={set('yearOfStudy')}>
              <option value="">Not set</option>
              {[1, 2, 3, 4, 5, 6].map(y => <option key={y} value={y}>Year {y}</option>)}
            </select>
          </div>
          <div className="field-row">
            <label htmlFor={`${id}-grad`}>Graduation month</label>
            <input id={`${id}-grad`} type="month" value={form.graduation} onChange={set('graduation')} />
          </div>
          <div className="field-row">
            <label htmlFor={`${id}-from`}>Available from</label>
            <input id={`${id}-from`} type="date" value={form.availableFrom} onChange={set('availableFrom')} />
          </div>
          <div className="field-row">
            <label htmlFor={`${id}-to`}>Available to</label>
            <input id={`${id}-to`} type="date" value={form.availableTo} onChange={set('availableTo')} />
          </div>
        </div>
        <div className="field-row">
          <label htmlFor={`${id}-where`}>Where you can work <span className="field-hint">cities or countries, comma separated</span></label>
          <input id={`${id}-where`} value={form.locations} onChange={set('locations')} placeholder="e.g. Bangkok, Thailand, Singapore" />
        </div>
        <div className="field-row">
          <label htmlFor={`${id}-auth`}>Countries you can work in without a visa <span className="field-hint">comma separated</span></label>
          <input id={`${id}-auth`} value={form.workAuthorisation} onChange={set('workAuthorisation')} placeholder="e.g. Thailand" />
        </div>
        {message && <div className="facts-msg">{message}</div>}
        <button className="btn primary" disabled={saving}>{saving ? 'Saving…' : 'Save'}</button>
      </form>
    </>
  )
}
