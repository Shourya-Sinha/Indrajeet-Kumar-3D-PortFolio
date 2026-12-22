import { FileDown, ShieldCheck } from 'lucide-react';
import { useState } from 'react';
import { api, download } from '../lib/api';
import { cap, clockSeconds, count, took, when, words } from '../lib/format';
import { openConversation, toast, useData } from '../lib/live';
import { Act, Dot, Empty, Head, Level, Loading, Modal, Panel, Spark, Tabs, Tag, statusTone } from '../ui/kit';

type M = Record<string, any>;
const KINDS = ['command', 'tool', 'permission', 'security', 'settings', 'model', 'memory', 'automation', 'system', 'notice', 'error'];

function Activity() {
  const [kind, setKind] = useState(''), [status, setStatus] = useState(''), [text, setText] = useState(''), [open, setOpen] = useState<M | null>(null), [older, setOlder] = useState<M[]>([]);
  const query = `/audit?kind=${kind}&status=${status}&text=${encodeURIComponent(text)}&limit=120`;
  const { data, error, reload } = useData<M[]>(query, ['audit']);
  const rows = [...(data ?? []), ...older.filter((o) => !(data ?? []).some((d) => d.id === o.id))];
  const reset = () => setOlder([]);
  return (
    <Panel flush title="Everything that happened" actions={<><input value={text} onChange={(e) => (setText(e.target.value), reset())} placeholder="Search" aria-label="Search" style={{ width: 180, minHeight: 28 }} /><select value={kind} onChange={(e) => (setKind(e.target.value), reset())} aria-label="Kind" style={{ width: 'auto', minHeight: 28 }}><option value="">All kinds</option>{KINDS.map((k) => <option key={k} value={k}>{words(k)}</option>)}</select><select value={status} onChange={(e) => (setStatus(e.target.value), reset())} aria-label="Result" style={{ width: 'auto', minHeight: 28 }}><option value="">Any result</option>{['ok', 'failed', 'denied', 'blocked', 'warning', 'cancelled', 'timeout'].map((s) => <option key={s}>{s}</option>)}</select></>}>
      {data ? rows.length ? <><div className="scrollx"><table><thead><tr><th>Time</th><th /><th>What</th><th>By</th><th>Result</th><th className="right">Took</th></tr></thead><tbody>{rows.map((e) => <tr key={e.id} className="press" onClick={() => setOpen(e)}><td className="faint nowrap">{new Date(e.ts * 1000).toDateString() === new Date().toDateString() ? clockSeconds(e.ts) : when(e.ts)}</td><td>{e.level ? <Level level={e.level} /> : null}</td><td><span className="break">{cap(e.action)}</span>{e.target && <span className="mono small faint cut" style={{ display: 'block', maxWidth: 560 }}>{e.target}</span>}</td><td className="soft small">{String(e.actor ?? '').replace('agent:', '').replace('automation:', '')}</td><td><span className="row"><Dot tone={statusTone(e.status)} />{e.status}</span></td><td className="right faint nowrap">{took(e.duration_ms)}</td></tr>)}</tbody></table></div><div style={{ padding: 12 }}><Act small run={async () => setOlder([...older, ...(await api<M[]>(`${query}&before=${rows.at(-1)?.id}`))])}>Load older entries</Act></div></> : <Empty>Nothing fits.</Empty> : <Loading error={error} retry={reload} />}
      {open && <Modal broad title={cap(open.action)} onClose={() => setOpen(null)}><dl className="facts"><dt>Time</dt><dd>{new Date(open.ts * 1000).toLocaleString()}</dd><dt>By</dt><dd>{open.actor}</dd>{open.target && <><dt>Target</dt><dd className="mono small">{open.target}</dd></>}<dt>Result</dt><dd>{open.status}</dd>{Object.entries(open.detail ?? {}).filter(([, v]) => v !== '' && v !== null).map(([k, v]) => <div key={k} style={{ display: 'contents' }}><dt>{words(k)}</dt><dd className="break">{typeof v === 'object' ? JSON.stringify(v) : String(v)}</dd></div>)}<dt>Entry</dt><dd>{open.id}</dd></dl></Modal>}
    </Panel>
  );
}

function Requests() {
  const { data } = useData<M[]>('/runs?limit=150', ['run.finished']);
  if (!data) return <Loading />;
  return <Panel flush>{data.length ? <div className="scrollx"><table><thead><tr><th>When</th><th>Request</th><th>Agent</th><th>Model</th><th>Result</th><th className="right">Steps</th><th className="right">Took</th></tr></thead><tbody>{data.map((r) => <tr key={r.id} className="press" onClick={() => void openConversation(r.conversation_id).then(() => (location.hash = '#/command'), () => toast('This conversation was deleted.', 'warn'))}><td className="faint nowrap">{when(r.created_at)}</td><td className="break">{r.text}{r.source !== 'text' && <span className="small faint"> {r.source === 'voice' ? 'spoken' : r.source}</span>}</td><td className="soft">{words(r.agent ?? '')}</td><td className="soft small">{r.model ?? 'none needed'}</td><td><span className="row"><Dot tone={statusTone(r.status)} />{r.status}</span>{r.error && <span className="small soft break">{r.error}</span>}</td><td className="right faint">{r.steps || ''}</td><td className="right faint nowrap">{r.finished_at && r.started_at ? took((r.finished_at - r.created_at) * 1000) : ''}</td></tr>)}</tbody></table></div> : <Empty>No request yet.</Empty>}</Panel>;
}

function One({ m, hours }: { m: M; hours: number }) {
  const { data } = useData<M[]>(m.count ? `/metrics/${m.name}?hours=${hours}` : null);
  const slow = m.target && m.p95 > m.target;
  const show = (v: number) => (m.unit === 'ms' ? took(v) : `${Math.round(v * 10) / 10} ${m.unit}`);
  return <Panel className="w4" title={m.label} actions={m.count ? <span className="small faint">{count(m.count, m.unit === 'count' ? 'time' : 'measurement')}</span> : undefined}>{m.count ? m.unit === 'count' ? <div className="figure">{m.count}</div> : <><div className="row" style={{ alignItems: 'baseline', gap: 14 }}><span className="figure">{show(m.p50)}</span><span className={`small ${slow ? 'warn' : 'soft'}`}>95% below {show(m.p95)}{m.target ? `, goal ${show(m.target)}` : ''}</span></div><Spark values={(data ?? []).map((d) => d.value)} max={0} tone={slow ? 'var(--warn)' : 'var(--live)'} /></> : <p className="small faint">Not measured in this time.</p>}</Panel>;
}

function Speed() {
  const [hours, setHours] = useState(24);
  const { data } = useData<M>(`/metrics?hours=${hours}`, ['run.finished']);
  if (!data) return <Loading />;
  const rows = [...data.metrics].sort((a: M, b: M) => Number(b.count > 0) - Number(a.count > 0));
  return (
    <>
      <div className="row" style={{ marginBottom: 12 }}><p className="soft grow">The large number is the middle of all measurements. Everything here was really measured on this computer.</p><select value={hours} onChange={(e) => setHours(Number(e.target.value))} aria-label="Time" style={{ width: 'auto' }}><option value={1}>Last hour</option><option value={24}>Last day</option><option value={168}>Last week</option><option value={720}>Last month</option></select></div>
      <div className="grid">{rows.map((m: M) => <One key={m.name} m={m} hours={hours} />)}</div>
      {data.first_token_by_provider.length > 1 && <div style={{ marginTop: 14 }}><Panel title="First word, by provider" flush><table><tbody>{data.first_token_by_provider.map((p: M) => <tr key={p.provider}><td>{words(p.provider ?? 'unknown')}</td><td className="right">{took(p.average)} on average</td><td className="right faint">{count(p.n, 'request')}</td></tr>)}</tbody></table></Panel></div>}
    </>
  );
}

export function Logs() {
  const [tab, setTab] = useState<'activity' | 'requests' | 'speed'>('activity');
  const [state, setState] = useState<M | null>(null);
  return (
    <>
      <Head title="Activity Logs" text="Every request, action, permission and error. Entries are chained, so a later change to one of them shows.">
        {state && <Tag tone={state.ok ? 'good' : 'bad'}>{state.ok ? `${count(state.checked ?? state.entries ?? 0, 'entry', 'entries')} unchanged` : `Changed after entry ${state.broken_at ?? state.first_bad ?? ''}`}</Tag>}
        <Act small run={async () => setState(await api<M>('/audit/verify'))}><ShieldCheck size={14} />Check the log</Act>
        <Act small run={() => download('/diagnostics', 'jarvis-diagnostics.json')} title="Versions, settings and recent problems, without keys, names and folders"><FileDown size={14} />Diagnostics</Act>
      </Head>
      <Tabs value={tab} onChange={setTab} options={[['activity', 'Activity'], ['requests', 'Requests'], ['speed', 'Speed']]} />
      {tab === 'activity' && <Activity />}{tab === 'requests' && <Requests />}{tab === 'speed' && <Speed />}
    </>
  );
}

