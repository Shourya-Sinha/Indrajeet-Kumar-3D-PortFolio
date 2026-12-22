import { AlarmClock, Pencil, Play, Plus, Square, Trash2, X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { api, tool } from '../lib/api';
import { count, took, when, words } from '../lib/format';
import { failed, toast, useData } from '../lib/live';
import { Act, Button, Check, Confirm, Dot, Empty, Field, Head, Level, Loading, Modal, Note, Panel, Tabs, Tag, statusTone } from '../ui/kit';

type M = Record<string, any>;
type Draft = { kind: 'tool' | 'ask' | 'wait_s'; tool: string; args: M; ask: string; wait_s: number; keep_going: boolean };
const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const toDraft = (s: M): Draft => ({ kind: s.tool ? 'tool' : s.ask ? 'ask' : 'wait_s', tool: s.tool ?? '', args: s.args ?? {}, ask: s.ask ?? '', wait_s: s.wait_s ?? 5, keep_going: Boolean(s.keep_going) });
const toStep = (d: Draft) => ({ ...(d.kind === 'tool' ? { tool: d.tool, args: Object.fromEntries(Object.entries(d.args).filter(([, v]) => v !== '' && v !== undefined)) } : d.kind === 'ask' ? { ask: d.ask } : { wait_s: d.wait_s }), ...(d.keep_going ? { keep_going: true } : {}) });

function Args({ schema, args, change }: { schema: M; args: M; change: (a: M) => void }) {
  const set = (k: string, v: unknown) => change({ ...args, [k]: v });
  return <>{Object.entries((schema.properties ?? {}) as Record<string, M>).map(([key, p]) => {
    const label = `${words(key)}${(schema.required ?? []).includes(key) ? '' : ' (optional)'}`, value = args[key];
    if (p.type === 'boolean') return <Check key={key} checked={Boolean(value ?? p.default)} onChange={(on) => set(key, on)} hint={p.description}>{words(key)}</Check>;
    if (p.enum) return <Field key={key} label={label} hint={p.description}><select value={value ?? p.default ?? ''} onChange={(e) => set(key, e.target.value)}><option value="" />{p.enum.map((o: string) => <option key={o}>{o}</option>)}</select></Field>;
    if (p.type === 'object' || p.type === 'array') return <Field key={key} label={label} hint="As JSON"><input defaultValue={value ? JSON.stringify(value) : ''} onBlur={(e) => { try { set(key, e.target.value ? JSON.parse(e.target.value) : undefined); } catch { failed(new Error(`${words(key)} is not valid JSON.`)); } }} /></Field>;
    return <Field key={key} label={label} hint={p.description}><input type={p.type === 'integer' || p.type === 'number' ? 'number' : 'text'} step="any" value={value ?? ''} placeholder={p.default !== undefined ? String(p.default) : ''} onChange={(e) => set(key, e.target.value === '' ? undefined : p.type === 'integer' || p.type === 'number' ? Number(e.target.value) : e.target.value)} /></Field>;
  })}</>;
}

function Editor({ workflow, close, saved }: { workflow: M | null; close: () => void; saved: () => void }) {
  const { data: tools } = useData<M[]>('/tools');
  const [name, setName] = useState(workflow?.name ?? ''), [trigger, setTrigger] = useState<M>(workflow?.trigger ?? { kind: 'manual' }), [steps, setSteps] = useState<Draft[]>((workflow?.steps ?? [{ tool: 'app_open', args: {} }]).map(toDraft));
  const [meaning, setMeaning] = useState<M[]>([]), [problem, setProblem] = useState(''), [approve, setApprove] = useState(Boolean(workflow ? workflow.preapproved.length : true));
  const usable = (tools ?? []).filter((t) => !t.owner_only && !/^(workflow_|delegate)/.test(t.id)).sort((a, b) => a.name.localeCompare(b.name));
  const key = JSON.stringify(steps.map(toStep));
  useEffect(() => { const timer = setTimeout(() => void api<M[]>('/workflows/check', { body: { steps: JSON.parse(key) } }).then((m) => (setMeaning(m), setProblem('')), (e) => setProblem(e.message)), 500); return () => clearTimeout(timer); }, [key]);
  const change = (at: number, patch: Partial<Draft>) => setSteps((s) => s.map((x, i) => (i === at ? { ...x, ...patch } : x)));
  const kind = (k: string) => setTrigger((t) => ({ ...(t.phrase ? { phrase: t.phrase } : {}), kind: k, ...(k === 'daily' ? { time: '09:00', days: [0, 1, 2, 3, 4] } : k === 'interval' ? { minutes: 60 } : k === 'once' ? { at: new Date(Date.now() + 3_600_000 - new Date().getTimezoneOffset() * 60_000).toISOString().slice(0, 16) } : k === 'file' ? { folder: '', pattern: '*' } : {}) }));
  const save = async () => { const r = await tool('workflow_save', { id: workflow?.id ?? '', name, steps: steps.map(toStep), trigger, approve, enabled: workflow?.enabled ?? true }); if (!r.ok) throw new Error(r.summary); saved(); close(); };
  const approvable = meaning.filter((m) => m.approvable), always = meaning.filter((m) => m.asks && !m.approvable);
  return (
    <Modal broad title={workflow ? `Change ${workflow.name}` : 'New workflow'} onClose={close} footer={<><Button onClick={close}>Cancel</Button><Act tone="main" disabled={!name.trim() || !steps.length} run={save}>Save</Act></>}>
      <div className="stack" style={{ gap: 16 }}>
        <div className="pair"><Field label="Name"><input value={name} onChange={(e) => setName(e.target.value)} placeholder="Start work" autoFocus={!workflow} /></Field><Field label="Words that start it (optional)" hint="Say or type exactly this."><input value={trigger.phrase ?? ''} onChange={(e) => setTrigger({ ...trigger, phrase: e.target.value })} placeholder="work mode" /></Field></div>
        <div className="pair"><Field label="It runs"><select value={trigger.kind} onChange={(e) => kind(e.target.value)}><option value="manual">when I ask for it</option><option value="daily">on certain days</option><option value="interval">again and again</option><option value="once">once</option><option value="file">when a new file arrives</option><option value="start">when JARVIS starts</option></select></Field>
          {trigger.kind === 'daily' && <><Field label="Time"><input type="time" value={trigger.time} onChange={(e) => setTrigger({ ...trigger, time: e.target.value })} /></Field><Field label="Days"><span className="row wrap" style={{ gap: '4px 12px' }}>{DAYS.map((d, i) => <Check key={d} checked={(trigger.days ?? [0, 1, 2, 3, 4, 5, 6]).includes(i)} onChange={(on) => setTrigger({ ...trigger, days: on ? [...trigger.days, i].sort() : trigger.days.filter((x: number) => x !== i) })}>{d}</Check>)}</span></Field></>}
          {trigger.kind === 'interval' && <Field label="Every how many minutes"><input type="number" min={1} value={trigger.minutes} onChange={(e) => setTrigger({ ...trigger, minutes: Number(e.target.value) })} /></Field>}
          {trigger.kind === 'once' && <Field label="Date and time"><input type="datetime-local" value={trigger.at.slice(0, 16)} onChange={(e) => setTrigger({ ...trigger, at: e.target.value })} /></Field>}
          {trigger.kind === 'file' && <><Field label="Folder" hint="Steps can use {file} and {name}."><input value={trigger.folder} onChange={(e) => setTrigger({ ...trigger, folder: e.target.value })} placeholder="~/Downloads" /></Field><Field label="File names"><input value={trigger.pattern} onChange={(e) => setTrigger({ ...trigger, pattern: e.target.value })} /></Field></>}</div>
        <div className="stack"><h3>Steps</h3>{steps.map((s, i) => { const t = usable.find((x) => x.id === s.tool), m = meaning.find((x) => x.step === i + 1); return (
          <div key={i} className="panel" style={{ background: 'var(--ground)' }}><div className="body stack">
            <div className="row"><span className="faint">{i + 1}</span><select value={s.kind} aria-label="Kind of step" onChange={(e) => change(i, { kind: e.target.value as Draft['kind'] })} style={{ width: 'auto' }}><option value="tool">Do this</option><option value="ask">Ask JARVIS</option><option value="wait_s">Wait</option></select>
              {s.kind === 'tool' && <select value={s.tool} aria-label="Action" onChange={(e) => change(i, { tool: e.target.value, args: {} })}><option value="">Choose an action</option>{usable.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select>}
              {s.kind === 'wait_s' && <><input type="number" min={1} max={3600} value={s.wait_s} aria-label="Seconds" onChange={(e) => change(i, { wait_s: Number(e.target.value) })} style={{ width: 90 }} /><span className="soft">seconds</span></>}<span className="grow" />{m && <Level level={m.level} />}<Button small icon tone="bare" aria-label="Remove this step" onClick={() => setSteps((x) => x.filter((_, n) => n !== i))}><X size={14} /></Button></div>
            {s.kind === 'ask' && <textarea rows={2} value={s.ask} aria-label="Request" onChange={(e) => change(i, { ask: e.target.value })} placeholder="Summarize the news about AI in five lines" />}
            {s.kind === 'tool' && t && <div className="pair"><Args schema={t.input_schema} args={s.args} change={(args) => change(i, { args })} /></div>}
            <Check checked={s.keep_going} onChange={(on) => change(i, { keep_going: on })}>Go on even if this step fails</Check>
          </div></div>); })}<div><Button onClick={() => setSteps((s) => [...s, toDraft({ tool: '', args: {} })])}><Plus size={14} />Add a step</Button></div></div>
        {problem && <Note tone="warn">{problem}</Note>}
        {approvable.length > 0 && <Check checked={approve} onChange={setApprove} hint={approvable.map((m) => m.text).join('; ')}>Run {approvable.length === 1 ? 'this step' : 'these steps'} without asking me again. It counts only for exactly these actions.</Check>}
        {always.length > 0 && <Note>These always ask, because they cannot be approved in advance: {always.map((m) => m.text).join('; ')}</Note>}
      </div>
    </Modal>
  );
}

export function Automation() {
  const { data, error, reload } = useData<M>('/workflows', ['workflow.']);
  const [tab, setTab] = useState<'workflows' | 'reminders' | 'runs'>('workflows'), [edit, setEdit] = useState<M | null | undefined>(undefined), [drop, setDrop] = useState<M | null>(null), [text, setText] = useState(''), [at, setAt] = useState('');
  if (!data) return <Loading error={error} retry={reload} />;
  const flows = data.workflows.filter((w: M) => !w.reminder), reminders = data.workflows.filter((w: M) => w.reminder);
  const remind = async () => { const r = await tool('reminder_set', { text, when: at }); if (!r.ok) throw new Error(r.summary); toast(r.summary, 'good'); setText(''); setAt(''); reload(); };
  const flip = (w: M) => tool('workflow_update', { workflow: w.id, enabled: !w.enabled }).then((r) => { if (!r.ok) throw new Error(r.summary); return reload(); }).catch(failed);
  return (
    <>
      <Head title="Automation" text="Steps that run at a time, when a file arrives, or when you say the words. They have no more rights than anything else JARVIS does."><Button tone="main" onClick={() => setEdit(null)}><Plus size={15} />New workflow</Button></Head>
      <Tabs value={tab} onChange={setTab} options={[['workflows', `Workflows (${flows.length})`], ['reminders', `Reminders (${reminders.filter((r: M) => r.enabled).length})`], ['runs', 'What ran']]} />
      {tab === 'workflows' && <Panel flush>{flows.length ? <div className="list">{flows.map((w: M) => <div key={w.id} className="row wrap"><Dot tone={w.running ? 'live' : w.enabled ? 'good' : ''} /><span className="grow" style={{ minWidth: 200 }}><span className="strong">{w.name}</span> {w.trigger.phrase && <span className="small soft">"{w.trigger.phrase}"</span>}<span className="small faint" style={{ display: 'block' }}>{count(w.steps.length, 'step')}, runs {w.when}{w.enabled && w.next_run_at ? `, next ${when(w.next_run_at)}` : ''}{w.preapproved.length ? `, ${count(w.preapproved.length, 'step')} approved in advance` : ''}</span></span>
        {w.running ? <Act small tone="stop" run={async () => { const run = data.runs.find((r: M) => r.workflow_id === w.id && r.status === 'running'); await api(`/workflows/runs/${run.id}/cancel`, { method: 'POST' }); reload(); }}><Square size={11} fill="currentColor" />Stop</Act> : <Act small run={async () => { const r = await tool('workflow_run', { workflow: w.id }, 5); if (r.done && !r.ok) throw new Error(r.summary); reload(); }}><Play size={13} />Run now</Act>}<Check checked={w.enabled} onChange={() => void flip(w)}>On</Check><Button small icon tone="bare" aria-label={`Change ${w.name}`} onClick={() => setEdit(w)}><Pencil size={14} /></Button><Button small icon tone="bare" aria-label={`Delete ${w.name}`} onClick={() => setDrop(w)}><Trash2 size={14} /></Button></div>)}</div> : <Empty action={<Button onClick={() => setEdit(null)}>Create one</Button>}>No workflow yet. You can also just say it: "Every weekday at 9 open VS Code and my mail".</Empty>}</Panel>}
      {tab === 'reminders' && <div className="grid"><Panel className="w5" title="New reminder"><form className="stack" onSubmit={(e) => (e.preventDefault(), void remind().catch(failed))}><Field label="What"><input value={text} onChange={(e) => setText(e.target.value)} placeholder="Call home" /></Field><Field label="When" hint="In your words: in 20 minutes, tomorrow 9:00, every day at 8, kal subah 9 baje"><input value={at} onChange={(e) => setAt(e.target.value)} placeholder="tomorrow 9:00" /></Field><div><button className="btn main" disabled={!text.trim() || !at.trim()}><AlarmClock size={15} />Remind me</button></div></form></Panel>
        <Panel className="w7" title="Reminders" flush>{reminders.length ? <div className="list">{reminders.map((w: M) => <div key={w.id} className="row"><Dot tone={w.enabled ? 'good' : ''} /><span className={`grow break ${w.enabled ? '' : 'faint'}`}>{w.name}<span className="small faint" style={{ display: 'block' }}>{w.enabled ? w.when : 'done'}</span></span><Act small icon tone="bare" aria-label="Delete" run={() => tool('workflow_delete', { workflow: w.id }).then(reload)}><Trash2 size={14} /></Act></div>)}</div> : <Empty>None.</Empty>}</Panel></div>}
      {tab === 'runs' && <Panel flush>{data.runs.length ? <div className="scrollx"><table><thead><tr><th>When</th><th>Workflow</th><th>Started by</th><th>Result</th><th className="right">Took</th></tr></thead><tbody>{data.runs.map((r: M) => <tr key={r.id}><td className="faint nowrap">{when(r.started_at)}</td><td>{r.name ?? 'deleted'}</td><td className="soft">{r.trigger}</td><td><span className="row"><Dot tone={statusTone(r.status)} />{r.status}</span>{r.log.filter((n: M) => !n.ok).map((n: M) => <div key={n.step} className="small bad break">{n.step ? `Step ${n.step}: ` : ''}{n.text}</div>)}</td><td className="right faint">{r.finished_at ? took((r.finished_at - r.started_at) * 1000) : <Tag tone="live">running</Tag>}</td></tr>)}</tbody></table></div> : <Empty>Nothing ran yet.</Empty>}</Panel>}
      {edit !== undefined && <Editor workflow={edit} close={() => setEdit(undefined)} saved={reload} />}
      {drop && <Confirm title={`Delete ${drop.name}?`} text="Its steps and its schedule are deleted. The records of what it did stay in the logs." action="Delete it" onClose={() => setDrop(null)} run={() => tool('workflow_delete', { workflow: drop.id }).then((r) => { if (!r.ok) throw new Error(r.summary); return reload(); })} />}
    </>
  );
}
