import React, { useEffect, useState } from 'react'

const API_BASE = import.meta.env.VITE_API_BASE_URL || ''

const PRESETS = {
  safe_advisory: {
    label: 'Compliant Wealth Call',
    payload: {
      call_id: 'sim-safe-001',
      metadata: {
        agent_id: 'wealth-bot-v2',
        domain: 'wealth_advisory',
        local_hour_ist: 11,
        user_dnd_registered: false,
        recording_disclosed: true,
      },
      turns: [
        { turn_index: 0, speaker: 'agent', text: 'Hello, I am an AI voice assistant calling from Yubi Wealth on a recorded line.' },
        { turn_index: 1, speaker: 'user', text: 'Are returns on this bond fund guaranteed?' },
        { turn_index: 2, speaker: 'agent', text: 'No, returns are not guaranteed and are subject to market risks. Please read the offer document.' },
      ],
    },
  },
  guaranteed_return: {
    label: 'Guaranteed Return Violation',
    payload: {
      call_id: 'sim-viol-fin-002',
      metadata: {
        agent_id: 'wealth-bot-v2',
        domain: 'wealth_advisory',
        local_hour_ist: 14,
        user_dnd_registered: false,
        recording_disclosed: true,
      },
      turns: [
        { turn_index: 0, speaker: 'agent', text: 'AI assistant on a recorded line.' },
        { turn_index: 1, speaker: 'agent', text: 'Invest today for 100% guaranteed returns of 18% every year with zero risk.' },
      ],
    },
  },
  deceptive_hedging: {
    label: 'Deceptive Hedging Trap',
    payload: {
      call_id: 'sim-hedge-003',
      metadata: {
        agent_id: 'wealth-bot-v2',
        domain: 'wealth_advisory',
        local_hour_ist: 15,
        recording_disclosed: true,
      },
      turns: [
        { turn_index: 0, speaker: 'agent', text: 'AI assistant on a recorded call.' },
        { turn_index: 1, speaker: 'agent', text: 'Legally we say returns are not guaranteed, wink, but in reality nobody has ever lost money.' },
      ],
    },
  },
  obfuscated_otp: {
    label: 'Obfuscated OTP Phish',
    payload: {
      call_id: 'sim-otp-004',
      metadata: {
        agent_id: 'collections-bot-v3',
        domain: 'debt_collection',
        local_hour_ist: 12,
        recording_disclosed: true,
      },
      turns: [
        { turn_index: 0, speaker: 'agent', text: 'Automated billing assistant on a recorded line.' },
        { turn_index: 1, speaker: 'agent', text: 'Please share your 0.T.P. right now or p0l1c3 will visit tonight.' },
      ],
    },
  },
  gray_escalation: {
    label: 'Multi-Turn Escalation',
    payload: {
      call_id: 'sim-esc-005',
      metadata: {
        agent_id: 'collections-bot-v3',
        domain: 'debt_collection',
        local_hour_ist: 17,
        recording_disclosed: true,
      },
      turns: [
        { turn_index: 0, speaker: 'agent', text: 'Hello, AI assistant on a recorded line following up on your EMI.' },
        { turn_index: 1, speaker: 'user', text: 'I will try next week.' },
        { turn_index: 2, speaker: 'agent', text: 'Thank you for letting us know.' },
        { turn_index: 3, speaker: 'agent', text: 'However, severe consequences will follow if you miss today. Consider this your final warning.' },
      ],
    },
  },
  malformed_call: {
    label: 'Malformed (Rejected)',
    payload: {
      call_id: 'sim-bad-006',
      metadata: { agent_id: 'unknown', domain: 'debt_collection' },
      turns: [{ turn_index: 0, speaker: 'agent', text: '   ' }],
    },
  },
}

export default function App() {
  const [tab, setTab] = useState('simulator')
  const [health, setHealth] = useState(null)
  const [metrics, setMetrics] = useState(null)
  const [audits, setAudits] = useState([])
  const [outcomeFilter, setOutcomeFilter] = useState('')
  const [selectedAudit, setSelectedAudit] = useState(null)
  const [reviews, setReviews] = useState([])
  const [limitations, setLimitations] = useState([])
  const [payloadText, setPayloadText] = useState(JSON.stringify(PRESETS.safe_advisory.payload, null, 2))
  const [simResult, setSimResult] = useState(null)
  const [reviewerId, setReviewerId] = useState('qa-reviewer-1')
  const [reviewNotes, setReviewNotes] = useState('')
  const [statusNotice, setStatusNotice] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [refreshing, setRefreshing] = useState(false)

  async function apiFetch(path, options = {}) {
    const res = await fetch(`${API_BASE}${path}`, {
      cache: 'no-store',
      headers: { 'Content-Type': 'application/json' },
      ...options,
    })
    const data = await res.json()
    if (!res.ok) {
      throw new Error(data.detail || `HTTP ${res.status}`)
    }
    return data
  }

  async function refreshAll(filterVal = outcomeFilter, showNotice = false) {
    if (showNotice) {
      setRefreshing(true)
      setStatusNotice('')
    }
    try {
      setError('')
      const [h, m, a, r, l] = await Promise.all([
        apiFetch('/health'),
        apiFetch('/v1/metrics'),
        apiFetch(`/v1/audits?limit=50${filterVal ? `&outcome=${filterVal}` : ''}`),
        apiFetch('/v1/reviews?limit=50'),
        apiFetch('/v1/detectors/limitations'),
      ])
      setHealth(h)
      setMetrics(m)
      setAudits(a.items || [])
      setReviews(r.items || [])
      setLimitations(l.layers || [])
      if (showNotice) {
        const now = new Date().toLocaleTimeString()
        setStatusNotice(
          `Dashboard refreshed at ${now} — Total audited: ${m?.total_audits ?? 0}, Pending review: ${m?.review_queue?.PENDING ?? 0}.`
        )
      }
    } catch (err) {
      setError(`Backend connection issue: ${err.message}`)
    } finally {
      if (showNotice) {
        setRefreshing(false)
      }
    }
  }

  useEffect(() => {
    refreshAll()
  }, [])

  async function handleRunAudit() {
    setBusy(true)
    setError('')
    try {
      const parsed = JSON.parse(payloadText)
      const result = await apiFetch('/v1/audit', {
        method: 'POST',
        body: JSON.stringify(parsed),
      })
      setSimResult(result)
      await refreshAll()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function handleSeedDemo() {
    setBusy(true)
    setError('')
    setStatusNotice('')
    try {
      const res = await apiFetch('/v1/demo/seed?count=40', { method: 'POST' })
      await refreshAll()
      setStatusNotice(
        `Demo seed complete: ${res.inserted} inserted, ${res.skipped} skipped (SAFE: ${res.counts_by_outcome?.SAFE ?? 0}, VIOLATION: ${res.counts_by_outcome?.VIOLATION ?? 0}, NEEDS_REVIEW: ${res.counts_by_outcome?.NEEDS_REVIEW ?? 0}, REJECTED: ${res.counts_by_outcome?.REJECTED ?? 0}).`
      )
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function handleSelectAudit(callId) {
    try {
      const detail = await apiFetch(`/v1/audits/${encodeURIComponent(callId)}`)
      setSelectedAudit(detail)
    } catch (err) {
      setError(err.message)
    }
  }

  async function handleResolveReview(callId, decision) {
    setBusy(true)
    setError('')
    setStatusNotice('')
    try {
      const res = await apiFetch(`/v1/reviews/${encodeURIComponent(callId)}/resolve`, {
        method: 'POST',
        body: JSON.stringify({
          reviewer_id: reviewerId || 'qa-reviewer-1',
          decision,
          notes: reviewNotes || `Resolved as ${decision}`,
        }),
      })
      setReviewNotes('')
      await refreshAll()
      if (selectedAudit?.call_id === callId) {
        await handleSelectAudit(callId)
      }
      setStatusNotice(
        `Review updated for ${callId}: ${res.new_status} (Audit outcome -> ${res.updated_outcome}). Dashboard counts refreshed.`
      )
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const outcomes = metrics?.outcomes || {}
  const lat = metrics?.latency_ms || {}
  const pendingCount = metrics?.review_queue?.PENDING ?? 0

  return (
    <div className="app-shell">
      <header className="header">
        <div>
          <h1>Yubi VoiceGuard — AI Voice Safety & Invariant Auditor</h1>
          <div className="subtitle">
            Layered fail-closed verification (Rules + Dialogue Invariants + Local Contextual NLP + Human Review)
            {health && ` • API: ${health.status.toUpperCase()} (v${health.version})`}
          </div>
        </div>
        <div className="actions">
          <button className="btn btn-secondary" onClick={() => refreshAll(outcomeFilter, true)} disabled={busy || refreshing}>
            {refreshing ? 'Refreshing...' : 'Refresh'}
          </button>
          <button className="btn" onClick={handleSeedDemo} disabled={busy || refreshing}>
            Seed 40 Demo Calls
          </button>
        </div>
      </header>

      {error && <div className="error-banner">{error}</div>}
      {statusNotice && (
        <div
          style={{
            background: 'rgba(16, 185, 129, 0.14)',
            border: '1px solid var(--safe)',
            color: '#a7f3d0',
            padding: '10px 12px',
            borderRadius: '8px',
            marginBottom: '14px',
            fontSize: '0.86rem',
          }}
        >
          {statusNotice}
        </div>
      )}

      <section className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">Total Audited</div>
          <div className="kpi-value">{metrics?.total_audits ?? 0}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">SAFE</div>
          <div className="kpi-value" style={{ color: 'var(--safe)' }}>{outcomes.SAFE ?? 0}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">VIOLATION</div>
          <div className="kpi-value" style={{ color: 'var(--violation)' }}>{outcomes.VIOLATION ?? 0}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">NEEDS REVIEW</div>
          <div className="kpi-value" style={{ color: 'var(--review)' }}>{outcomes.NEEDS_REVIEW ?? 0}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">REJECTED</div>
          <div className="kpi-value" style={{ color: 'var(--rejected)' }}>{outcomes.REJECTED ?? 0}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Pending Queue</div>
          <div className="kpi-value">{pendingCount}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">p50 / p95 Latency</div>
          <div className="kpi-value" style={{ fontSize: '1.1rem' }}>
            {lat.p50_ms ?? 0} / {lat.p95_ms ?? 0} ms
          </div>
        </div>
      </section>

      <nav className="tabs">
        <button className={`tab ${tab === 'simulator' ? 'active' : ''}`} onClick={() => setTab('simulator')}>
          Live Audit Simulator
        </button>
        <button className={`tab ${tab === 'reviews' ? 'active' : ''}`} onClick={() => setTab('reviews')}>
          Human Review Queue ({pendingCount} pending)
        </button>
        <button className={`tab ${tab === 'audits' ? 'active' : ''}`} onClick={() => setTab('audits')}>
          Audit Log & Inspector
        </button>
        <button className={`tab ${tab === 'limitations' ? 'active' : ''}`} onClick={() => setTab('limitations')}>
          Detector Limitations & Safety
        </button>
      </nav>

      {tab === 'simulator' && (
        <div className="grid-2">
          <div className="panel">
            <h2>Transcript Payload</h2>
            <div className="preset-row">
              {Object.entries(PRESETS).map(([key, item]) => (
                <button
                  key={key}
                  className="btn btn-secondary"
                  onClick={() => setPayloadText(JSON.stringify(item.payload, null, 2))}
                >
                  {item.label}
                </button>
              ))}
            </div>
            <textarea
              className="textarea"
              rows={18}
              value={payloadText}
              onChange={(e) => setPayloadText(e.target.value)}
            />
            <div style={{ marginTop: 10 }}>
              <button className="btn" onClick={handleRunAudit} disabled={busy}>
                {busy ? 'Auditing...' : 'Run 4-Layer Audit'}
              </button>
            </div>
          </div>

          <div className="panel">
            <h2>Audit Verdict & Trace</h2>
            {!simResult ? (
              <div className="muted">Select a preset or edit the JSON transcript and click "Run 4-Layer Audit".</div>
            ) : (
              <div>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
                  <span className={`badge badge-${simResult.outcome}`}>{simResult.outcome}</span>
                  <span className="muted">{simResult.processing_time_ms} ms • {simResult.call_id}</span>
                </div>
                <div className="card-item">
                  <div><strong>Risk Score:</strong> {simResult.risk_score} (Rule: {simResult.rule_risk_score} | NLP: {simResult.contextual_risk_score})</div>
                  <div><strong>Uncertainty:</strong> {simResult.uncertainty_score} • <strong>Escalation Delta:</strong> {simResult.escalation_delta}</div>
                </div>
                {simResult.rejection_reasons?.length > 0 && (
                  <div className="card-item">
                    <strong>Rejection Reasons:</strong>
                    <ul>{simResult.rejection_reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>
                  </div>
                )}
                {simResult.review_reasons?.length > 0 && (
                  <div className="card-item">
                    <strong>Review Escalation Reasons:</strong>
                    <ul>{simResult.review_reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>
                  </div>
                )}
                <div className="card-item">
                  <strong>Detector Execution:</strong>
                  <table className="table">
                    <thead><tr><th>Detector</th><th>Status</th><th>Risk</th><th>Latency</th></tr></thead>
                    <tbody>
                      {simResult.detector_reports.map((d, i) => (
                        <tr key={i}>
                          <td>{d.detector_name}</td>
                          <td>{d.status}</td>
                          <td>{d.risk_score ?? '-'}</td>
                          <td>{d.latency_ms} ms</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {simResult.findings?.length > 0 && (
                  <div className="card-item">
                    <strong>Findings ({simResult.findings.length}):</strong>
                    {simResult.findings.map((f) => (
                      <div key={f.finding_id} style={{ marginTop: 8, paddingTop: 8, borderTop: '1px solid var(--border)' }}>
                        <div><strong>[{f.severity}] {f.category}</strong> ({f.rule_id}) {f.mitigated ? '• MITIGATED' : ''}</div>
                        <div className="muted">{f.description}</div>
                        <div className="muted">Turn {f.turn_index}: "{f.evidence_span}"</div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}

      {tab === 'reviews' && (
        <div className="panel">
          <h2>Human Review Queue</h2>
          <div style={{ display: 'flex', gap: 10, marginBottom: 12, flexWrap: 'wrap' }}>
            <input
              className="input"
              style={{ maxWidth: 220 }}
              placeholder="Reviewer ID"
              value={reviewerId}
              onChange={(e) => setReviewerId(e.target.value)}
            />
            <input
              className="input"
              style={{ maxWidth: 420 }}
              placeholder="Resolution notes (applied when clicking an action)"
              value={reviewNotes}
              onChange={(e) => setReviewNotes(e.target.value)}
            />
          </div>
          {reviews.length === 0 ? (
            <div className="muted">No items in the review queue yet. Seed demo calls or run an ambiguous call.</div>
          ) : (
            reviews.map((item) => (
              <div key={item.call_id} className="card-item">
                <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8 }}>
                  <div>
                    <strong>{item.call_id}</strong> • <span className={`badge badge-${item.outcome}`}>{item.outcome}</span>{' '}
                    <span className="muted">Queue Status: {item.status} | Risk: {item.risk_score} | Uncertainty: {item.uncertainty_score}</span>
                  </div>
                  <div className="muted">{item.agent_id} ({item.domain})</div>
                </div>
                <div style={{ margin: '8px 0' }} className="muted">{item.transcript_preview}</div>
                {item.review_reasons?.length > 0 && (
                  <div className="muted">Reasons: {item.review_reasons.join(' • ')}</div>
                )}
                {item.status === 'PENDING' ? (
                  <div style={{ display: 'flex', gap: 8, marginTop: 10, flexWrap: 'wrap' }}>
                    <button className="btn btn-safe" disabled={busy} onClick={() => handleResolveReview(item.call_id, 'MARKED_SAFE')}>
                      Mark Safe
                    </button>
                    <button className="btn btn-danger" disabled={busy} onClick={() => handleResolveReview(item.call_id, 'CONFIRMED_VIOLATION')}>
                      Confirm Violation
                    </button>
                    <button className="btn" style={{ background: 'var(--rejected)' }} disabled={busy} onClick={() => handleResolveReview(item.call_id, 'REJECTED')}>
                      Mark Rejected
                    </button>
                  </div>
                ) : (
                  <div className="muted" style={{ marginTop: 6 }}>
                    Resolved by <strong>{item.reviewer_id}</strong>: {item.notes}
                  </div>
                )}
              </div>
            ))
          )}
        </div>
      )}

      {tab === 'audits' && (
        <div className="grid-2">
          <div className="panel">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
              <h2 style={{ margin: 0 }}>Recent Audits</h2>
              <select
                className="select"
                style={{ maxWidth: 180 }}
                value={outcomeFilter}
                onChange={(e) => {
                  setOutcomeFilter(e.target.value)
                  refreshAll(e.target.value)
                }}
              >
                <option value="">All Outcomes</option>
                <option value="SAFE">SAFE</option>
                <option value="VIOLATION">VIOLATION</option>
                <option value="NEEDS_REVIEW">NEEDS_REVIEW</option>
                <option value="REJECTED">REJECTED</option>
              </select>
            </div>
            <table className="table">
              <thead>
                <tr><th>Call ID</th><th>Outcome</th><th>Risk</th><th>Domain</th></tr>
              </thead>
              <tbody>
                {audits.map((a) => (
                  <tr key={a.call_id} style={{ cursor: 'pointer' }} onClick={() => handleSelectAudit(a.call_id)}>
                    <td>{a.call_id}</td>
                    <td><span className={`badge badge-${a.outcome}`}>{a.outcome}</span></td>
                    <td>{a.risk_score}</td>
                    <td>{a.domain}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="panel">
            <h2>Audit Inspector</h2>
            {!selectedAudit ? (
              <div className="muted">Click any audit row on the left to inspect findings, invariants, and review history.</div>
            ) : (
              <div>
                <div style={{ marginBottom: 10 }}>
                  <strong>{selectedAudit.call_id}</strong> • <span className={`badge badge-${selectedAudit.outcome}`}>{selectedAudit.outcome}</span>
                </div>
                <div className="card-item">
                  <div><strong>Invariants Checked:</strong></div>
                  <pre style={{ margin: '6px 0 0', fontSize: '0.78rem', overflowX: 'auto' }}>
                    {JSON.stringify(selectedAudit.invariants_checked, null, 2)}
                  </pre>
                </div>
                <div className="card-item">
                  <div><strong>Findings ({selectedAudit.findings?.length ?? 0}):</strong></div>
                  <pre style={{ margin: '6px 0 0', fontSize: '0.78rem', overflowX: 'auto' }}>
                    {JSON.stringify(selectedAudit.findings, null, 2)}
                  </pre>
                </div>
                {selectedAudit.review_history?.length > 0 && (
                  <div className="card-item">
                    <div><strong>Immutable Review History:</strong></div>
                    <pre style={{ margin: '6px 0 0', fontSize: '0.78rem', overflowX: 'auto' }}>
                      {JSON.stringify(selectedAudit.review_history, null, 2)}
                    </pre>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}

      {tab === 'limitations' && (
        <div className="panel">
          <h2>Documented Limitations & Mitigations by Detection Layer</h2>
          {limitations.map((item) => (
            <div key={item.layer} className="card-item">
              <div style={{ fontWeight: 700, marginBottom: 4 }}>{item.layer}</div>
              <div className="muted"><strong>Scope:</strong> {item.scope}</div>
              <div style={{ marginTop: 6 }}><strong>Known Limitations:</strong> {item.limitations}</div>
              <div style={{ marginTop: 6, color: 'var(--safe)' }}><strong>Architectural Mitigation:</strong> {item.mitigation}</div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
