// The questions JARVIS asks before it acts. A critical one needs a typed word; a spoken yes never counts.
import { ShieldAlert } from 'lucide-react';
import { useEffect, useState } from 'react';
import { api } from '../lib/api';
import { useLive, type Approval } from '../lib/live';
import { Act, Button, Level } from './kit';
import { Diff } from './text';

const HIDDEN = new Set(['diff', 'why', 'steps']);

function Detail({ a }: { a: Approval }) {
  const d = a.detail ?? {};
  const rest = Object.entries(d).filter(([k, v]) => !HIDDEN.has(k) && v !== '' && v !== null && v !== false && !(Array.isArray(v) && !v.length) && v !== a.target);
  return (
    <>
      {a.target && <pre className="out" style={{ margin: 0 }}>{a.target}</pre>}
      {d.why && <p className="soft">{d.why}</p>}
      {Array.isArray(d.steps) && <ol className="stack tight" style={{ paddingLeft: 4, listStyle: 'none' }}>{d.steps.map((s: string) => <li key={s}>{s}</li>)}</ol>}
      {rest.length > 0 && <dl className="facts small">{rest.map(([k, v]) => <div key={k} style={{ display: 'contents' }}><dt>{k.replace(/_/g, ' ')}</dt><dd>{Array.isArray(v) ? v.join(', ') : typeof v === 'object' ? JSON.stringify(v) : String(v)}</dd></div>)}</dl>}
      {d.diff && <Diff text={d.diff} height={230} />}
    </>
  );
}

function Ask({ a }: { a: Approval }) {
  const [typed, setTyped] = useState('');
  const [left, setLeft] = useState(0);
  useEffect(() => {
    const tick = () => setLeft(Math.max(0, Math.round(a.expires_at - Date.now() / 1000)));
    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  }, [a.expires_at]);
  const answer = (approve: boolean, scope = 'once') => api(`/approvals/${a.id}`, { body: { approve, scope, confirm: typed } });
  const right = !a.confirm_phrase || typed.trim().toLowerCase() === a.confirm_phrase.toLowerCase();
  return (
    <section className={`asking ${a.level >= 4 ? 'critical' : ''}`} role="alertdialog" aria-label={a.summary}>
      <div>
        <div className="row"><ShieldAlert size={17} className={a.level >= 4 ? 'bad' : 'warn'} aria-hidden /><span className="small soft grow">{a.level >= 4 ? 'This cannot be undone' : 'JARVIS asks first'}, because {a.reason}</span><Level level={a.level} /></div>
        <h2 className="break">{a.summary}</h2>
        <Detail a={a} />
        {a.confirm_phrase && <label className="field"><span>Type <b className="mono strong">{a.confirm_phrase}</b> to confirm</span><input value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" spellCheck={false} /></label>}
      </div>
      <footer>
        <Act tone={a.level >= 4 ? 'stop' : 'main'} disabled={!right} run={() => answer(true)}>{a.level >= 4 ? 'Do it' : 'Allow once'}</Act>
        {a.can_grant && a.run_id && <Act title={`Covers ${a.covers}`} run={() => answer(true, 'run')}>Allow for this task</Act>}
        <Button onClick={() => void answer(false).catch(() => undefined)}>Decline</Button>
        {a.can_grant && a.run_id && a.covers && <span className="small faint grow break" style={{ alignSelf: 'center' }}>For this task it covers {a.covers}.</span>}
        <span className="small faint" style={{ marginLeft: 'auto', alignSelf: 'center' }}>{left > 90 ? `${Math.round(left / 60)} min left` : `${left} s left`}</span>
      </footer>
    </section>
  );
}

export function Asks() {
  const approvals = useLive((s) => s.approvals);
  if (!approvals.length) return null;
  return <div className="asks">{approvals.slice(0, 4).map((a) => <Ask key={a.id} a={a} />)}{approvals.length > 4 && <p className="small soft">{approvals.length - 4} more are waiting.</p>}</div>;
}
