import { Bug, FileDown, Globe, HardDrive, Network, Play, Radar, ShieldPlus, Trash2 } from 'lucide-react';
import { useState } from 'react';
import { download, must, tool } from '../lib/api';
import { count, took, when, words } from '../lib/format';
import { ask, failed, saveSettings, toast, useData, useLive } from '../lib/live';
import { Act, Button, Check, Dot, Empty, Field, Head, Loading, Modal, Note, Panel, Tabs, Tag, severityTone, statusTone } from '../ui/kit';
import { Out } from '../ui/text';

type M = Record<string, any>;
const SEVERITIES = ['critical', 'high', 'medium', 'low', 'info'];
const KINDS: [string, string, string][] = [['code', 'Code', 'injection, unsafe functions, weak protection'], ['secrets', 'Keys and passwords', 'in files and in the Git history'], ['dependencies', 'Dependencies', 'known flaws in the packages you use'], ['config', 'Settings and containers', 'Dockerfiles, Kubernetes, pipelines']];

const ENGINES: Record<string, string> = { builtin: 'JARVIS rules', semgrep: 'Semgrep', osv: 'OSV database', 'osv-scanner': 'OSV-Scanner', gitleaks: 'Gitleaks', trivy: 'Trivy', yara: 'YARA', defender: 'Microsoft Defender', ports: 'Port check', nmap: 'Nmap', nuclei: 'Nuclei', zap: 'ZAP', events: 'Windows logs' };
const engine = (ids: string) => ids.split(', ').map((id) => ENGINES[id] ?? id).join(', ');

function Engines({ engines }: { engines: Record<string, M> }) {
  return <div className="stack tight">{Object.entries(engines).map(([id, e]) => <div key={id} className="row small top"><span style={{ paddingTop: 2 }}><Dot tone={statusTone(e.status)} /></span><span className="grow">{engine(id)}<span className="faint"> {e.status === 'ok' ? `found ${e.count}${e.ms ? ` in ${took(e.ms)}` : ''}` : e.status === 'running' ? 'running' : e.status}</span>{e.reason && <span className="soft break" style={{ display: 'block' }}>{e.reason}</span>}</span></div>)}</div>;
}

function Scan({ reload }: { reload: () => void }) {
  const [kinds, setKinds] = useState(new Set(KINDS.map((k) => k[0])));
  const project = useData<M>('/projects', ['project.']).data?.projects.find((p: M) => p.active);
  const scans = useLive((s) => s.scans);
  const running = Object.values(scans).find((s) => s.status === 'running');
  const [last, setLast] = useState<M | null>(null);
  const run = async () => { setLast(null); const r = await tool('code_scan', { kinds: [...kinds] }, 60); if (r.done) { if (!r.ok) throw new Error(r.summary); setLast(r.data); toast(r.summary, r.data.counts?.critical || r.data.counts?.high ? 'warn' : 'good'); } else toast('The scan goes on. Its result appears here.', 'info'); reload(); };
  const shown = running ?? (last ? { engines: last.engines } : null);
  return (
    <Panel title={project ? `Scan ${project.name}` : 'Scan a project'}>
      {project ? <div className="stack">
        {KINDS.map(([id, name, about]) => <Check key={id} checked={kinds.has(id)} onChange={(on) => setKinds((k) => { const n = new Set(k); on ? n.add(id) : n.delete(id); return n; })} hint={about}>{name}</Check>)}
        <Act tone="main" disabled={!kinds.size || Boolean(running)} run={run}><Radar size={15} />{running ? 'Scanning' : 'Start the scan'}</Act>
        {shown?.engines && <Engines engines={shown.engines} />}
      </div> : <p className="soft">Open a project in the <a href="#/coding">Coding Lab</a> first.</p>}
    </Panel>
  );
}

function Finding({ f, close, reload }: { f: M; close: () => void; reload: () => void }) {
  const [note, setNote] = useState(f.note ?? '');
  const judge = async (status: 'open' | 'confirmed' | 'accepted' | 'false_positive') => { await must('finding_update', { finding: f.id, status, note }); reload(); close(); };
  const fix = async () => { await ask(`Look at the security finding ${f.id} (${f.title}) in ${f.file}${f.line ? ` line ${f.line}` : ''}. Read the code, say whether it is real, and prepare a fix.`, 'security'); location.hash = '#/command'; };
  return (
    <Modal broad title={f.title} onClose={close} footer={<>{f.project_id && <><Act run={async () => { const r = await must('code_scan', { finding: f.id }, 60); toast(r.done ? r.summary : 'Checking again in the background', r.data?.status === 'fixed' ? 'good' : 'info'); reload(); close(); }}>Check again</Act><Act tone="main" run={fix}><Bug size={15} />Let JARVIS check and fix it</Act></>}</>}>
      <div className="stack">
        <div className="row wrap"><Tag tone={severityTone(f.severity)}>{f.severity}</Tag><Tag>{f.confidence} confidence</Tag><Tag>{engine(f.engine)}</Tag><Tag tone={f.status === 'fixed' ? 'good' : f.status === 'confirmed' ? 'bad' : ''}>{words(f.status)}</Tag></div>
        <dl className="facts"><dt>Where</dt><dd className="mono small">{f.file}{f.line ? `:${f.line}` : ''}</dd><dt>Seen</dt><dd>first {when(f.first_seen)}, last {when(f.last_seen)}</dd><dt>Rule</dt><dd className="mono small">{f.rule}</dd></dl>
        <pre className="out" style={{ margin: 0 }}>{f.evidence}</pre>
        {f.remediation && <Note tone="good">{f.remediation}</Note>}
        {f.reference && <p className="small"><Out href={f.reference}>{f.reference}</Out></p>}
        <Field label="Your note" hint="Needed for a false alarm or an accepted risk, so the decision can be understood later."><textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
        <div className="row wrap"><Act small run={() => judge('confirmed')}>It is real</Act><Act small disabled={note.trim().length < 5} run={() => judge('false_positive')}>False alarm</Act><Act small disabled={note.trim().length < 5} run={() => judge('accepted')}>Accept the risk</Act>{f.status !== 'open' && <Act small run={() => judge('open')}>Open again</Act>}<span className="small faint">It counts as fixed only when a new scan no longer finds it.</span></div>
      </div>
    </Modal>
  );
}

function Findings({ counts }: { counts: Record<string, number> }) {
  const [severity, setSeverity] = useState(''), [status, setStatus] = useState('active'), [open, setOpen] = useState<M | null>(null);
  const { data, error, reload } = useData<M[]>(`/security/findings?status=${status}`, ['scan.finished', 'finding.']);
  const rows = (data ?? []).filter((f) => !severity || f.severity === severity);
  return (
    <>
      <div className="severity">{SEVERITIES.map((s) => <button key={s} type="button" aria-pressed={severity === s} onClick={() => setSeverity(severity === s ? '' : s)}><div className={`figure ${counts[s] ? { critical: 'bad', high: 'bad', medium: 'warn' }[s] ?? '' : 'faint'}`}>{counts[s] ?? 0}</div><div className="small soft">{s}</div></button>)}</div>
      <Panel flush title={severity ? `${words(severity)} findings` : 'Findings'} actions={<><select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="State" style={{ width: 'auto', minHeight: 28 }}><option value="active">Open and confirmed</option><option value="confirmed">Confirmed</option><option value="accepted">Accepted risks</option><option value="false_positive">False alarms</option><option value="fixed">Fixed</option><option value="all">All</option></select><Act small run={() => download('/security/report', 'security-report.md')}><FileDown size={14} />Report</Act></>}>
        {data ? rows.length ? <div className="scrollx"><table><thead><tr><th>Severity</th><th>Problem</th><th>Where</th><th>Found by</th><th className="right">Last seen</th></tr></thead><tbody>{rows.map((f) => <tr key={f.id} className="press" onClick={() => setOpen(f)}><td><Tag tone={severityTone(f.severity)}>{f.severity}</Tag></td><td><button type="button" className="step" style={{ padding: 0 }}>{f.title}</button>{f.status !== 'open' && <span className="small faint">{words(f.status)}</span>}</td><td className="mono small break">{f.file}{f.line ? `:${f.line}` : ''}</td><td className="small soft">{engine(f.engine)}</td><td className="right faint nowrap">{when(f.last_seen)}</td></tr>)}</tbody></table></div> : <Empty>{status === 'active' ? 'No open findings. That only covers what was scanned.' : 'None.'}</Empty> : <Loading error={error} retry={reload} />}
      </Panel>
      {open && <Finding f={open} close={() => setOpen(null)} reload={reload} />}
    </>
  );
}

function Result({ r }: { r: M | null }) {
  return r ? <><Note tone={!r.done ? 'live' : r.ok ? '' : 'bad'}>{r.done ? r.summary : 'This takes longer. The result appears in the findings.'}</Note>{r.done && r.ok && r.content && r.content !== r.summary && <pre className="out" style={{ maxHeight: 320, margin: 0 }}>{r.content}</pre>}</> : null;
}

const useActive = () => useLive((s) => Boolean(s.settings.security_lab?.active_testing));

function Checks() {
  const active = useActive();
  const [site, setSite] = useState(''), [deep, setDeep] = useState(false), [host, setHost] = useState(''), [ports, setPorts] = useState(''), [path, setPath] = useState('');
  const [results, setResults] = useState<Record<string, M>>({});
  const show = (key: string, check: () => Promise<M>) => async () => { setResults((r) => ({ ...r, [key]: undefined as never })); const answer = await check(); setResults((r) => ({ ...r, [key]: answer })); };
  return (
    <div className="grid">
      <Panel className="w6" title={<span className="row"><HardDrive size={15} />This computer</span>}><div className="stack"><p className="soft small">Looks for signs of an attack: virus protection, firewall, failed sign-ins, new services, what starts by itself, and suspicious scripts. It only reads.</p><div className="row wrap"><Act run={show('events', () => tool('events_check', { hours: 72 }, 60))}>Check the last three days</Act><Act run={show('events', () => tool('port_scan', {}, 60))}>Which programs listen</Act></div><Result r={results.events ?? null} /></div></Panel>
      <Panel className="w6" title={<span className="row"><Bug size={15} />A file or folder</span>}><div className="stack"><p className="soft small">YARA and Microsoft Defender look at it. Nothing is started, moved or deleted.</p><form className="row" onSubmit={(e) => (e.preventDefault(), void show('malware', () => tool('malware_scan', { path }, 60))().catch(failed))}><input value={path} onChange={(e) => setPath(e.target.value)} placeholder="Path, such as ~/Downloads" aria-label="Path" /><button className="btn" disabled={!path.trim()}>Check</button></form><Result r={results.malware ?? null} /></div></Panel>
      <Panel className="w6" title={<span className="row"><Globe size={15} />A website</span>}><div className="stack"><p className="soft small">Encryption, headers, cookies and what the server reveals, with a handful of ordinary requests.</p><form className="stack" onSubmit={(e) => (e.preventDefault(), void show('web', () => tool('web_check', { url: site, deep }, 60))().catch(failed))}><div className="row"><input value={site} onChange={(e) => setSite(e.target.value)} placeholder="https://example.com" aria-label="Address" /><button className="btn" disabled={!site.trim()}>Check</button></div><Check checked={deep} onChange={setDeep} disabled={!active} hint={active ? 'Runs Nuclei and ZAP. Only inside a scope you created.' : 'Switch on active testing in the tab Scope first.'}>Also test it actively</Check></form><Result r={results.web ?? null} /></div></Panel>
      <Panel className="w6" title={<span className="row"><Network size={15} />Ports of another computer</span>}><div className="stack"><p className="soft small">Only for hosts inside a scope. This computer needs none.</p><form className="stack" onSubmit={(e) => (e.preventDefault(), void show('ports', () => tool('port_scan', { host, ports, versions: true }, 60))().catch(failed))}><div className="row"><input value={host} onChange={(e) => setHost(e.target.value)} placeholder="Host or address" aria-label="Host" /><input value={ports} onChange={(e) => setPorts(e.target.value)} placeholder="Common ports" aria-label="Ports" /><button className="btn" disabled={!host.trim()}>Check</button></div></form><Result r={results.ports ?? null} /></div></Panel>
    </div>
  );
}

function Scope({ data, reload }: { data: M; reload: () => void }) {
  const active = useActive();
  const [targets, setTargets] = useState(''), [statement, setStatement] = useState(''), [hours, setHours] = useState('24'), [name, setName] = useState('');
  const add = async () => { await must('scope_grant', { name, targets: targets.split(/[\s,]+/).filter(Boolean), statement, hours: Number(hours) }); setTargets(''); setStatement(''); setName(''); reload(); };
  return (
    <div className="grid">
      <Panel className="w6" title="Active testing"><div className="stack">
        <p className="soft">Active tests send unusual requests to a system. Doing that without permission is a crime in most countries, in India under the IT Act. JARVIS therefore tests only what you list here, and asks before each test.</p>
        <Check checked={active} onChange={(on) => void saveSettings({ security_lab: { active_testing: on } }).catch(failed)}>Allow active tests inside a scope</Check>
        {active && <><Field label="Hosts, addresses or networks" hint="Such as shop.example.com, *.example.com or 192.168.1.0/24, separated by spaces. A network may have at most 256 addresses."><input value={targets} onChange={(e) => setTargets(e.target.value)} /></Field><div className="pair"><Field label="Name"><input value={name} onChange={(e) => setName(e.target.value)} placeholder="My test server" /></Field><Field label="Valid for"><select value={hours} onChange={(e) => setHours(e.target.value)}><option value="4">4 hours</option><option value="24">1 day</option><option value="168">1 week</option><option value="720">30 days</option></select></Field></div><Field label={<>Type this sentence to confirm: <b className="strong">{data.statement}</b></>}><input value={statement} onChange={(e) => setStatement(e.target.value)} autoComplete="off" /></Field><Act tone="main" disabled={!targets.trim() || !statement.trim()} run={add}><ShieldPlus size={15} />Create the scope</Act></>}
      </div></Panel>
      <Panel className="w6" title="Scopes" flush>{data.scopes.length ? <div className="list">{data.scopes.map((s: M) => <div key={s.id} className="row"><Dot tone={s.active ? 'live' : ''} /><span className="grow break"><span className="strong">{s.name}</span><span className="small soft" style={{ display: 'block' }}>{s.targets.join(', ')}</span><span className="small faint">{s.active ? `until ${when(s.expires_at)}` : s.revoked_at ? 'ended by you' : 'over'}</span></span>{s.active && <Act small run={() => must('scope_revoke', { scope: s.id }).then(reload)}><Trash2 size={14} />End</Act>}</div>)}</div> : <Empty>No scope. JARVIS tests no other system.</Empty>}</Panel>
    </div>
  );
}

function Scanners() {
  const { data } = useData<M[]>('/security/scanners');
  const off = useLive((s) => (s.settings.security_lab?.engines_off ?? []) as string[]);
  if (!data) return <Loading />;
  return <Panel flush><div className="scrollx"><table><thead><tr><th>Scanner</th><th>Finds</th><th>State</th><th>Leaves this computer</th><th>Licence</th><th /></tr></thead><tbody>{data.map((s) => <tr key={s.id}><td className="strong nowrap">{s.home ? <Out href={s.home}>{s.name}</Out> : s.name}</td><td className="soft">{s.finds}</td><td>{s.available ? <span className="good">ready{s.version ? `, ${s.version}` : ''}</span> : <span className="soft break">{s.reason}</span>}</td><td className="small soft">{s.sends}</td><td className="small faint">{s.licence}</td><td><Check checked={!off.includes(s.id)} onChange={(on) => void saveSettings({ security_lab: { engines_off: on ? off.filter((x) => x !== s.id) : [...off, s.id] } }).catch(failed)}>Use</Check></td></tr>)}</tbody></table></div></Panel>;
}

export function Security() {
  const { data, error, reload } = useData<M>('/security', ['scan.finished', 'finding.', 'scope.']);
  const [tab, setTab] = useState<'findings' | 'checks' | 'scope' | 'scanners' | 'history'>('findings');
  if (!data) return <Loading error={error} retry={reload} />;
  return (
    <>
      <Head title="Cybersecurity Lab" text="Findings come from real scanners. A check that did not run is named, so nothing looks clean by accident." />
      <Tabs value={tab} onChange={setTab} options={[['findings', 'Findings'], ['checks', 'Single checks'], ['scope', `Scope${data.scopes.some((s: M) => s.active) ? ' (active)' : ''}`], ['scanners', 'Scanners'], ['history', 'Scans']]} />
      {tab === 'findings' && <div className="grid"><div className="w4"><Scan reload={reload} /></div><div className="w8"><Findings counts={data.counts} /></div></div>}
      {tab === 'checks' && <Checks />}{tab === 'scope' && <Scope data={data} reload={reload} />}{tab === 'scanners' && <Scanners />}
      {tab === 'history' && <Panel flush>{data.scans.length ? <div className="scrollx"><table><thead><tr><th>When</th><th>What</th><th>Result</th><th>Scanners</th><th className="right">Took</th></tr></thead><tbody>{data.scans.map((s: M) => <tr key={s.id}><td className="nowrap faint">{when(s.started_at)}</td><td>{words(s.kind)}<span className="mono small faint break" style={{ display: 'block' }}>{s.target}</span></td><td><span className="row"><Dot tone={statusTone(s.status)} />{s.status === 'done' ? count(Object.values((s.summary.counts ?? {}) as Record<string, number>).reduce((a, b) => a + b, 0), 'finding') : s.status}</span>{s.summary.fixed ? <span className="small good">{s.summary.fixed} fixed</span> : null}</td><td><Engines engines={s.engines} /></td><td className="right faint">{s.finished_at ? took((s.finished_at - s.started_at) * 1000) : ''}</td></tr>)}</tbody></table></div> : <Empty action={<Button onClick={() => setTab('findings')}><Play size={14} />Start one</Button>}>Nothing was scanned yet.</Empty>}</Panel>}
    </>
  );
}
