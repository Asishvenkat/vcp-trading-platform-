const sections = [
  [
    'Interface',
    'React, TypeScript, TanStack Query and Vite use same-origin authenticated HTTP and a desk WebSocket. Research Studio uses historical catalog bars, while the original dashboard follows its synthetic clock.',
  ],
  [
    'Market data',
    'Read-only FYERS history and operator CSV uploads enter the validated SQL catalog. Session-aware diagnostics identify gaps. The screener uses corporate action factors only as of the selected date.',
  ],
  [
    'Signals',
    'An encrypted Telethon session polls opted-in groups. Rule parsing and optional AI review produce candidates. Manual and scheduled research share source preferences, freshness checks, validation evidence and journal records. Desktop exports enter isolated historical analysis.',
  ],
  [
    'Execution',
    'The paper engine applies costs, quantity limits and risk before virtual fills. Synthetic replay and FYERS observations have separate books. The broker adapter has no working order route.',
  ],
  [
    'Storage',
    'SQLAlchemy and Alembic manage PostgreSQL or local SQLite. Indexed candles, signal records and saved experiments coexist with locked JSON account snapshots. Snapshots simplify atomic updates but become expensive as history grows.',
  ],
  [
    'Workers',
    'One FastAPI process coordinates replay, polling, scheduled research, protection and outbox delivery. Redis and ARQ handle minute maintenance with local fallback.',
  ],
  [
    'Security and deployment',
    'TLS proxy → single web worker → private database and queue. Operator sessions use Argon2id, opaque cookies and origin checks. Store provider credentials outside Git and isolate each deployment.',
  ],
  [
    'Verification',
    'Pytest checks engine behavior, data boundaries and migrations. Vitest covers scanner interactions. Playwright exercises full browser journeys. External integrations require separate credentialed verification.',
  ],
]
export default function Architecture() {
  return (
    <article className="intel">
      <div className="panel">
        <h2>PivotFlow · System architecture</h2>
        <div className="signalbar">
          {[
            'Market data + research',
            '→',
            'Signal validation',
            '→',
            'Paper ledger',
            '→',
            'Journal + reports',
          ].map((x, i) => (
            <strong key={i}>{x}</strong>
          ))}
        </div>
        <p>Research and simulation only. No live order submission.</p>
      </div>
      <div
        className="rulegrid"
        style={{ gridTemplateColumns: 'repeat(auto-fit,minmax(min(100%,300px),1fr))' }}
      >
        {sections.map(([label, text]) => (
          <section key={label} className="panel">
            <h3>{label}</h3>
            <p className="muted">{text}</p>
          </section>
        ))}
      </div>
    </article>
  )
}
