import { AudioLines, Columns2, History, Mic, Paperclip, Plus, Send, SlidersHorizontal, Trash2 } from 'lucide-react';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { api } from '../lib/api';
import { bytes, clip, count, memory, took, when } from '../lib/format';
import { ask, failed, newConversation, openConversation, saveSettings, toast, useData, useLive, type Run } from '../lib/live';
import { useBrowserSound } from '../lib/sound';
import { Act, Button, Check, Confirm, Dot, Empty, Level, Meter, Modal, Note, Panel, Spark, Tag, severityTone, statusTone } from '../ui/kit';
import { Trace } from '../ui/trace';
import { modelTone } from './models';

const IDEAS: [string, string][] = [
  ['Open VS Code', 'Starts a program. No model is needed for this.'], ['What is using my memory right now?', 'Reads the processes of this computer.'], ['Remind me in 20 minutes to take a break', 'Shows a notice and says it aloud.'],
  ['Kal subah 9 baje yaad dilana ki meeting hai', 'Hindi and Hinglish work too, typed or spoken.'], ['Search my project for authentication bugs', 'The security agent runs real scanners and reads the code.'], ['Summarize what is on my screen', 'Needs a model that can see pictures.'],
];

// -- panels at the side, which the owner can arrange -----------------------------------------------------------

function Now() {
  const actions = useLive((s) => s.actions);
  const shown = actions.slice(-7).reverse();
  return (
    <Panel title="What JARVIS is doing" flush>
      {shown.length ? <div className="list">{shown.map((a) => <div key={a.id} className="small"><div className="row"><Dot tone={a.status === 'approval' ? 'warn' : statusTone(a.status)} /><span className="grow cut">{a.text}</span><span className="faint nowrap">{a.status === 'approval' ? 'waits for you' : a.status === 'running' ? 'running' : took(a.ms)}</span></div>{a.target && <div className="mono faint cut" style={{ paddingLeft: 16 }}>{a.target}</div>}</div>)}</div> : <Empty>Nothing yet. Every action appears here the moment it happens.</Empty>}
    </Panel>
  );
}

function System() {
  const s = useLive((x) => x.sample), all = useLive((x) => x.samples);
  if (!s.ts) return <Panel title="This computer"><p className="soft small">Measuring…</p></Panel>;
  const line = (name: string, value: number, text: string) => <div><div className="row small"><span className="grow soft">{name}</span><span>{text}</span></div><Meter value={value} tone={value > 92 ? 'bad' : value > 80 ? 'warn' : ''} /></div>;
  return (
    <Panel title="This computer">
      <div className="stack">
        <div><div className="row small"><span className="grow soft">Processor</span><span>{Math.round(Number(s.cpu))}%</span></div><Spark values={all.map((x) => Number(x.cpu))} /></div>
        {line('Memory', Number(s.ram), `${memory(Number(s.ram_used_mb))} of ${memory(Number(s.ram_total_mb))}`)}
        {s.gpu !== undefined && line('Graphics', Number(s.gpu), `${s.gpu}%, ${memory(Number(s.vram_used_mb))}`)}
        {line('Disk', Number(s.disk), `${s.disk_free_gb} GB free`)}
        <div className="row small soft"><span className="grow">Network</span><span>{bytes(Number(s.net_down ?? 0))}/s down, {bytes(Number(s.net_up ?? 0))}/s up</span></div>
        <div className="row small soft"><span className="grow">JARVIS itself</span><span>{Math.round(Number(s.jarvis_cpu))}% processor, {memory(Number(s.jarvis_ram_mb))}</span></div>
      </div>
    </Panel>
  );
}

function ModelList() {
  const { data } = useData<any>('/models', ['model.', 'run.finished']);
  return (
    <Panel title="Models" flush actions={<a className="btn bare little" href="#/models">Manage</a>}>
      <div className="list">
        {data?.models.filter((m: any) => m.enabled).slice(0, 6).map((m: any) => {
          const q = m.official_quota, limit = q?.limit ?? m.own_limit;
          return <div key={m.id} className="small"><div className="row"><Dot tone={modelTone(m)} /><span className="grow cut" title={m.id}>{m.label || m.model}</span><span className="faint">{m.locality === 'local' ? 'local' : 'cloud'}</span></div><div className="faint cut" style={{ paddingLeft: 16 }} title={m.why}>{m.usable ? `${count(m.used_today.requests ?? 0, 'request')} today${limit ? ` of ${limit}` : ''}` : m.why}</div></div>;
        })}
        {data && !data.models.length && <Empty>No model is set up yet.</Empty>}
      </div>
    </Panel>
  );
}

function Agenda() {
  const { data } = useData<any>('/workflows', ['workflow.']);
  const next = (data?.workflows ?? []).filter((w: any) => w.enabled && w.next_run_at).sort((a: any, b: any) => a.next_run_at - b.next_run_at).slice(0, 5);
  return <Panel title="Coming up" flush actions={<a className="btn bare little" href="#/automation">All</a>}>{next.length ? <div className="list">{next.map((w: any) => <div key={w.id} className="row small"><span className="grow cut">{w.name}</span><span className="faint nowrap">{when(w.next_run_at)}</span></div>)}</div> : <Empty>No reminders. Try "Remind me at 5 pm to call home".</Empty>}</Panel>;
}

function Findings() {
  const { data } = useData<any>('/security', ['scan.finished', 'finding.']);
  const counts = Object.entries((data?.counts ?? {}) as Record<string, number>).filter(([, n]) => n > 0);
  return <Panel title="Open security findings" actions={<a className="btn bare little" href="#/security">Open</a>}>{counts.length ? <div className="row wrap">{counts.map(([s, n]) => <Tag key={s} tone={severityTone(s)}>{n} {s}</Tag>)}</div> : <p className="small soft">{data?.scans.length ? 'None in the last scans.' : 'Nothing was scanned yet.'}</p>}</Panel>;
}

function Grants() {
  const grants = useLive((s) => s.grants);
  return <Panel title="Allowed without asking" actions={grants.length ? <Act small run={() => api('/grants', { method: 'DELETE' })} done="All permissions were withdrawn">Withdraw all</Act> : undefined}>{grants.length ? <ul className="small stack tight" style={{ paddingLeft: 16 }}>{grants.map((g, i) => <li key={i} className="break">{g.covers || g.tool.replace(/_/g, ' ')} <span className="faint">until {when(g.expires_at)}</span></li>)}</ul> : <p className="small soft">Nothing. JARVIS asks before every elevated action.</p>}</Panel>;
}

const PANELS: [string, string, () => ReactNode][] = [['now', 'What JARVIS is doing', Now], ['system', 'This computer', System], ['models', 'Models', ModelList], ['agenda', 'Coming up', Agenda], ['grants', 'Allowed without asking', Grants], ['findings', 'Open security findings', Findings]];
const DEFAULT = ['now', 'system', 'models', 'agenda'];

function Arrange({ order, close }: { order: string[]; close: () => void }) {
  const [list, setList] = useState([...order, ...PANELS.map(([id]) => id).filter((id) => !order.includes(id))]);
  const [on, setOn] = useState(new Set(order));
  const move = (at: number, by: number) => setList((l) => { const n = [...l]; [n[at], n[at + by]] = [n[at + by], n[at]]; return n; });
  const save = async () => { await saveSettings({ ui: { panels: { command: list.filter((id) => on.has(id)) } } }); close(); };
  return (
    <Modal title="Arrange the side panels" onClose={close} footer={<><Button onClick={() => (setList([...DEFAULT, ...PANELS.map(([id]) => id).filter((id) => !DEFAULT.includes(id))]), setOn(new Set(DEFAULT)))}>Start over</Button><Act tone="main" run={save}>Save</Act></>}>
      <div className="order">{list.map((id, i) => <div key={id}><Check checked={on.has(id)} onChange={(v) => setOn((s) => { const n = new Set(s); v ? n.add(id) : n.delete(id); return n; })}>{PANELS.find((p) => p[0] === id)?.[1]}</Check><span className="grow" /><Button small tone="bare" disabled={i === 0} onClick={() => move(i, -1)}>Up</Button><Button small tone="bare" disabled={i === list.length - 1} onClick={() => move(i, 1)}>Down</Button></div>)}</div>
    </Modal>
  );
}

// -- voice ----------------------------------------------------------------------------------------------------------

function Hearing() {
  const voice = useLive((s) => s.voice), level = useLive((s) => s.level), draft = useLive((s) => s.draft), saying = useLive((s) => s.saying), heard = useLive((s) => s.heard);
  const [bars, setBars] = useState<number[]>(Array(9).fill(0));
  useEffect(() => setBars((b) => [...b.slice(1), level]), [level]);
  if (!voice) return null;
  if (voice.state === 'listening') return <div className="hear" role="status"><span className="wave" aria-hidden>{bars.map((b, i) => <i key={i} style={{ height: 3 + b * 13 }} />)}</span><span className="live">Listening</span><span className="cut">{draft}</span></div>;
  if (voice.state === 'transcribing') return <div className="hear" role="status"><span className="live">Understanding what you said</span></div>;
  if (voice.state === 'speaking') return <div className="hear" role="status"><AudioLines size={15} className="live" /><span className="cut grow">{saying}</span><Button small onClick={() => void api('/voice/talk', { body: { action: 'quiet' } })}>Stop speaking</Button></div>;
  if (voice.problem) return <div className="hear warn"><span className="cut">{voice.problem}</span><a href="#/settings/voice">Voice settings</a></div>;
  const keys = Array.isArray(voice.hotkeys) ? voice.hotkeys : Object.keys(voice.hotkeys ?? {});
  return <div className="hear faint"><span className="cut">{heard ? `Heard: ${heard}` : voice.mode === 'wake_word' ? `Say "${voice.wake_phrases[0]}", or hold the microphone button` : voice.mode === 'off' ? 'Voice is off. Turn it on in Settings.' : `Hold the microphone button to talk${keys.length ? `, or ${keys[0]} anywhere in Windows` : ''}`}</span></div>;
}

function Input() {
  const [text, setText] = useState('');
  const [agent, setAgent] = useState('');
  const [busy, setBusy] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);
  const files = useRef<HTMLInputElement>(null);
  const agents = useLive((s) => s.boot?.agents ?? []), voice = useLive((s) => s.voice), estop = useLive((s) => s.estop.active);
  const sound = useBrowserSound();
  const send = async () => {
    const words = text.trim();
    if (!words || busy) return;
    setBusy(true);
    try {
      await ask(words, agent);
      setText('');
    } catch (problem) {
      failed(problem);
    } finally {
      setBusy(false);
      box.current?.focus();
    }
  };
  const talk = (action: 'down' | 'up') => {
    if (action === 'down' && sound.wanted && !sound.on) return void sound.start();
    void api('/voice/talk', { body: { action } }).catch(failed);
  };
  const add = async (list: FileList | null) => {
    for (const file of Array.from(list ?? [])) {
      const form = new FormData();
      form.append('file', file);
      try {
        const saved = await api<{ path: string; name: string }>('/upload', { body: form });
        setText((t) => `${t}${t ? '\n' : ''}File: ${saved.path}\n`);
        toast(`${saved.name} is in your default folder`, 'good');
      } catch (problem) {
        failed(problem);
      }
    }
    box.current?.focus();
  };
  const listening = voice?.state === 'listening';
  return (
    <div className="ask" onDragOver={(e) => e.preventDefault()} onDrop={(e) => (e.preventDefault(), void add(e.dataTransfer.files))}>
      <form onSubmit={(e) => (e.preventDefault(), void send())}>
        <button type="button" className={`btn talk ${listening ? 'on' : ''}`} disabled={voice?.mode === 'off'} aria-label="Hold to talk" title={sound.wanted && !sound.on ? 'Use the microphone of this browser' : 'Hold to talk'}
          onPointerDown={(e) => (e.currentTarget.setPointerCapture(e.pointerId), talk('down'))} onPointerUp={() => talk('up')} onPointerCancel={() => talk('up')}
          onKeyDown={(e) => !e.repeat && (e.key === ' ' || e.key === 'Enter') && (e.preventDefault(), talk('down'))} onKeyUp={(e) => (e.key === ' ' || e.key === 'Enter') && talk('up')}><Mic size={19} /></button>
        <textarea ref={box} rows={1} value={text} aria-label="Your request" placeholder={estop ? 'Emergency stop is on; JARVIS can only answer questions' : 'Ask for anything on this computer'} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing && (e.preventDefault(), void send())} autoFocus />
        <input ref={files} type="file" multiple hidden onChange={(e) => (void add(e.target.files), (e.target.value = ''))} />
        <Button icon aria-label="Add a file" title="Add a file" onClick={() => files.current?.click()} style={{ width: 42 }}><Paperclip size={17} /></Button>
        <button className="btn main" disabled={!text.trim() || busy}><Send size={16} />Send</button>
      </form>
      <div className="row"><div className="grow"><Hearing /></div>
        <label className="row small soft"><span className="nowrap">Answered by</span><select value={agent} onChange={(e) => setAgent(e.target.value)} style={{ width: 'auto', minHeight: 27, padding: '1px 4px' }}><option value="">the right agent</option>{agents.filter((a) => a.tools.length).map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</select></label>
      </div>
    </div>
  );
}

function Past({ close }: { close: () => void }) {
  const [query, setQuery] = useState('');
  const { data, reload } = useData<any[]>(`/conversations?query=${encodeURIComponent(query)}`, ['conversation.', 'run.finished']);
  const open = useLive((s) => s.conversation), [drop, setDrop] = useState<any>(null);
  return (
    <div className="drawer">
      <div className="row" style={{ padding: '9px 8px 9px 14px' }}><h2 className="grow">Earlier requests</h2><Button tone="bare" small onClick={close}>Close</Button></div>
      <div style={{ padding: '0 14px 10px' }}><input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search in all conversations" aria-label="Search" autoFocus /></div>
      <div className="list">{(data ?? []).map((c) => <div key={c.id} className="row" aria-selected={c.id === open} style={{ padding: '3px 6px 3px 0' }}><button type="button" className="step grow" style={{ padding: '6px 14px' }} onClick={() => void openConversation(c.id).then(close, failed)}><span className="grow"><span className="cut" style={{ display: 'block' }}>{c.title}</span><span className="small faint">{when(c.updated_at)}</span></span></button><Button small tone="bare" icon aria-label={`Delete ${c.title}`} onClick={() => setDrop(c)}><Trash2 size={14} /></Button></div>)}{data && !data.length && <Empty>Nothing fits.</Empty>}</div>
      {drop && <Confirm title={`Delete "${clip(drop.title, 60)}"?`} text="The conversation, its summary and what JARVIS read for it are deleted. The activity log still shows which actions ran and the first 300 characters of each request." action="Delete it" onClose={() => setDrop(null)} run={async () => { await api(`/conversations/${drop.id}`, { method: 'DELETE' }); if (drop.id === open) await newConversation(); await reload(); }} />}
    </div>
  );
}

export function Command() {
  const conversation = useLive((s) => s.conversation), all = useLive((s) => s.runs), order = useLive((s) => (s.settings.ui?.panels?.command as string[] | undefined) ?? DEFAULT), boot = useLive((s) => s.boot);
  const { data: models } = useData<any>('/models', ['model.']);
  const [past, setPast] = useState(false), [arrange, setArrange] = useState(false), [wide, setWide] = useState(false);
  const runs: Run[] = all.filter((r) => r.conversation === conversation);
  const elsewhere = all.filter((r) => r.conversation !== conversation && (r.status === 'running' || r.status === 'queued'));
  const end = useRef<HTMLDivElement>(null), area = useRef<HTMLDivElement>(null), stick = useRef(true);
  const last = runs.at(-1);
  useEffect(() => { if (stick.current) end.current?.scrollIntoView({ block: 'end' }); }, [runs.length, last?.answer, last?.steps]);
  useEffect(() => { stick.current = true; }, [conversation]);
  const stop = (id: string) => api(`/runs/${id}/cancel`, { method: 'POST' });
  const name = boot?.settings.owner?.name;
  return (
    <div className={`command ${wide ? 'wide' : ''}`}>
      <div className="stage">
        <div className="top">
          <Button tone="bare" small onClick={() => setPast(true)}><History size={15} />History</Button>
          <span className="grow cut soft small">{runs[0]?.text}</span>
          {conversation && <Act tone="bare" small run={newConversation}><Plus size={15} />New</Act>}
          <Button tone="bare" small onClick={() => setArrange(true)} title="Choose and order the side panels"><SlidersHorizontal size={15} />Panels</Button>
          <Button tone="bare" small icon aria-label={wide ? 'Show the side panels' : 'Hide the side panels'} title={wide ? 'Show the side panels' : 'Hide the side panels'} onClick={() => setWide(!wide)}><Columns2 size={15} /></Button>
        </div>
        <div className="traces" ref={area} onScroll={() => { const a = area.current; if (a) stick.current = a.scrollHeight - a.scrollTop - a.clientHeight < 80; }}>
          <div>
            {elsewhere.map((r) => <Note key={r.id} tone="live">Also running: {clip(r.text, 90)} <button className="btn bare little" type="button" onClick={() => void openConversation(r.conversation).catch(failed)}>Show</button></Note>)}
            {runs.length ? runs.map((r) => <Trace key={r.id} run={r} stop={stop} />) : (
              <div className="start">
                <div><h1>{name && name !== 'Owner' ? `What should I do, ${name}?` : 'What should I do?'}</h1><p className="soft">Type it, or hold the microphone button. You see every step, and I ask before anything risky.</p></div>
                {models && !models.models.some((m: any) => m.usable) && <Note tone="warn">No AI model is ready yet. Direct commands such as opening programs already work. <a href="#/models">Set up a model</a>.</Note>}
                {boot && !(boot.settings.files?.roots ?? []).length && <Note>JARVIS may not open any of your folders yet. <a href="#/settings/files">Choose the folders it may use</a>.</Note>}
                <ul>{IDEAS.map(([text, about]) => <li key={text}><button type="button" onClick={() => void ask(text).catch(failed)}>{text}<small>{about}</small></button></li>)}</ul>
              </div>
            )}
            <div ref={end} />
          </div>
        </div>
        <Input />
        {past && <Past close={() => setPast(false)} />}
      </div>
      {!wide && <aside className="side" aria-label="Status">{order.map((id) => { const Show = PANELS.find((p) => p[0] === id)?.[2]; return Show ? <Show key={id} /> : null; })}<Legend /></aside>}
      {arrange && <Arrange order={order} close={() => setArrange(false)} />}
    </div>
  );
}

const Legend = () => <div className="row wrap small faint" style={{ gap: '4px 14px' }}><span className="row"><Level level={1} />reads</span><span className="row"><Level level={2} />normal</span><span className="row"><Level level={3} />asks</span><span className="row"><Level level={4} />needs a typed word</span></div>;
