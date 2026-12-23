import { AppWindow, Camera, ExternalLink, Eye, Lock, Moon, Play, Power, RefreshCw, SkipBack, SkipForward, Sun, Volume1, Volume2, VolumeX } from 'lucide-react';
import { useEffect, useState } from 'react';
import { picture, tool } from '../lib/api';
import { clockSeconds, count, memory, took, when } from '../lib/format';
import { failed, toast, useData, useLive } from '../lib/live';
import { Act, Dot, Empty, Head, Level, Loading, Note, Panel, Tag, statusTone } from '../ui/kit';

type M = Record<string, any>;

/** Press a control and say what happened, in the words of the tool. */
export async function press(id: string, args: M = {}, quiet = false) {
  const r = await tool(id, args);
  if (!r.done) return toast('It takes a moment. The result appears in the activity.', 'info'), r;
  if (!r.ok) throw new Error(r.summary);
  if (!quiet) toast(r.summary, 'good');
  return r;
}

function Shot({ name }: { name: string }) {
  const [src, setSrc] = useState('');
  useEffect(() => {
    let url = '';
    picture(`/captures/${name}`).then((u) => ((url = u), setSrc(u)), () => undefined);
    return () => URL.revokeObjectURL(url);
  }, [name]);
  return src ? <a href={src} target="_blank" rel="noreferrer"><img src={src} alt={`Screenshot ${name}`} style={{ width: '100%', borderRadius: 4, border: '1px solid var(--line)', display: 'block' }} /></a> : null;
}

function Feed() {
  const live = useLive((s) => s.actions);
  const { data } = useData<M[]>('/actions?limit=40', ['tool.finished']);
  const known = new Set((data ?? []).map((a) => a.id));
  const rows: M[] = [...live.filter((a) => !known.has(a.id)).reverse(), ...(data ?? [])].slice(0, 40).map((a: M) => ({ ...a, text: a.text ?? a.summary, at: a.started ?? a.started_at, ms: a.ms ?? a.duration_ms }));
  const running = live.filter((a) => a.status === 'running' && a.output);
  return (
    <Panel title="Live execution" flush className="w7">
      {running.map((a) => <div key={a.id} style={{ padding: '10px 14px 0' }}><div className="small live">{a.text}</div><pre className="out">{a.output!.slice(-3000)}</pre></div>)}
      {rows.length ? <div className="scrollx" style={{ maxHeight: 520, overflowY: 'auto' }}><table><thead><tr><th>Time</th><th /><th>Action</th><th>By</th><th className="right">Took</th></tr></thead><tbody>{rows.map((a) => <tr key={a.id}><td className="faint nowrap">{clockSeconds(a.at)}</td><td><Level level={a.level} /></td><td><span className="row top"><span style={{ paddingTop: 6 }}><Dot tone={a.status === 'approval' ? 'warn' : statusTone(a.status)} /></span><span className="break">{a.text}{a.target && <span className="mono faint small" style={{ display: 'block' }}>{a.target}</span>}</span></span></td><td className="soft small nowrap">{String(a.actor ?? '').replace('agent:', '').replace('automation:', '')}</td><td className="right faint nowrap">{took(a.ms)}</td></tr>)}</tbody></table></div> : <Empty>No action yet.</Empty>}
    </Panel>
  );
}

export function Desktop() {
  const { data, error, reload } = useData<M>('/desktop', ['tool.finished']);
  const { data: machine } = useData<M>('/system');
  const [app, setApp] = useState(''), [question, setQuestion] = useState(''), [seen, setSeen] = useState(''), [url, setUrl] = useState('');
  const windows = useLive((s) => s.boot?.platform === 'win32'), keep = useLive((s) => s.settings.retention?.captures_minutes);
  if (!data) return <Loading error={error} retry={reload} />;
  const off = !data.available;
  return (
    <>
      <Head title="Desktop Control" text="What JARVIS can do with your programs, mouse, keyboard and browser, and what it is doing now. Move the mouse into the top left corner to stop it at once.">
        <Act small run={async () => reload()}><RefreshCw size={14} />Refresh</Act>
      </Head>
      {off && <div style={{ marginBottom: 14 }}><Note tone="warn">{data.reason} The controls for mouse, keyboard and windows are switched off here.</Note></div>}
      <div className="grid">
        <Panel title="Quick controls" className="w5"><div className="stack">
          <form className="row" onSubmit={(e) => (e.preventDefault(), app.trim() && void press('app_open', { name: app.trim() }).then(() => setApp(''), failed))}><input value={app} onChange={(e) => setApp(e.target.value)} placeholder="Program, such as VS Code" aria-label="Program to open" disabled={off} /><button className="btn" disabled={off || !app.trim()}><AppWindow size={15} />Open</button></form>
          <div className="row wrap"><Act small disabled={!windows} run={() => press('volume', { action: 'down' })}><Volume1 size={15} />Quieter</Act><Act small disabled={!windows} run={() => press('volume', { action: 'up' })}><Volume2 size={15} />Louder</Act><Act small disabled={!windows} run={() => press('volume', { action: 'mute' })}><VolumeX size={15} />Mute</Act><Act small disabled={!windows} run={() => press('brightness', { level: 40 })}><Moon size={15} />Dim</Act><Act small disabled={!windows} run={() => press('brightness', { level: 90 })}><Sun size={15} />Bright</Act></div>
          <div className="row wrap"><Act small disabled={off} run={() => press('media_control', { action: 'previous' }, true)}><SkipBack size={14} />Previous</Act><Act small disabled={off} run={() => press('media_control', { action: 'play_pause' }, true)}><Play size={14} />Play or pause</Act><Act small disabled={off} run={() => press('media_control', { action: 'next' }, true)}><SkipForward size={14} />Next</Act><Act small run={() => press('internet_speed')}>Internet speed</Act></div>
          <div className="row wrap"><Act small disabled={off} run={() => press('screen_capture', { whole_screen: true })}><Camera size={15} />Screenshot</Act><Act small disabled={!windows} run={() => press('screen_lock')}><Lock size={15} />Lock</Act><Act small tone="stop" disabled={!windows} run={() => press('power', { action: 'restart' })}><RefreshCw size={14} />Restart</Act><Act small tone="stop" disabled={!windows} run={() => press('power', { action: 'shutdown' })}><Power size={14} />Shut down</Act><Act small disabled={!windows} run={() => press('power', { action: 'cancel' })}>Cancel shutdown</Act></div>
          {!windows && <p className="small faint">Volume, brightness, lock and power work on Windows.</p>}
          <form className="stack" onSubmit={(e) => { e.preventDefault(); setSeen('Looking…'); tool('screen_look', { question: question.trim() || 'Summarize what is on the screen.' }, 60).then((r) => setSeen(r.done ? (r.ok ? r.content : r.summary) : 'Still looking. The answer appears in the activity.'), (p) => (setSeen(''), failed(p))); }}><div className="row"><input value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="What is on my screen?" aria-label="Question about the screen" disabled={off} /><button className="btn" disabled={off}><Eye size={15} />Look</button></div>{seen && <Note>{seen}</Note>}</form>
        </div></Panel>
        <Feed />
        <Panel title={`Open windows (${data.windows.length})`} flush scroll className="w6">{data.windows.length ? <div className="list">{data.windows.map((w: M, i: number) => <div key={i} className="row"><Dot tone={w.active ? 'live' : ''} /><span className="grow" style={{ minWidth: 0 }}><span className="cut" style={{ display: 'block' }}>{w.title}</span><span className="small faint">{w.app}{w.elevated ? ', runs as administrator, so Windows blocks input to it' : ''}</span></span><Act small run={() => press('window_control', { action: 'focus', window: w.title }, true)}>Show</Act><Act small run={() => press('window_control', { action: w.state === 'minimized' ? 'restore' : 'minimize', window: w.title }, true)}>{w.state === 'minimized' ? 'Restore' : 'Minimize'}</Act><Act small tone="bare" run={() => press('window_control', { action: 'close', window: w.title }, true)}>Close</Act></div>)}</div> : <Empty>{off ? 'Not available here.' : 'No open window.'}</Empty>}</Panel>
        <Panel title="JARVIS's own browser" className="w6"><div className="stack">
          <p className="soft small">{data.browser.available ? 'A separate Edge or Chrome window with a profile of its own. Sign in there yourself if JARVIS should work on a site.' : data.browser.reason}</p>
          <form className="row" onSubmit={(e) => (e.preventDefault(), url.trim() && void press('browser_open', { url: url.trim() }).then(() => reload(), failed))}><input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="Web address" aria-label="Web address" disabled={!data.browser.available} /><button className="btn" disabled={!data.browser.available || !url.trim()}><ExternalLink size={15} />Open</button></form>
          {data.tabs.length > 0 && <div className="list">{data.tabs.map((t: M) => <div key={t.n} className="row" style={{ paddingInline: 0 }}><Dot tone={t.active ? 'live' : ''} /><span className="grow cut">{t.title || t.url}</span><Act small run={() => press('browser_tabs', { action: 'switch', tab: t.n }, true)}>Show</Act><Act small tone="bare" run={() => press('browser_tabs', { action: 'close', tab: t.n }, true)}>Close</Act></div>)}</div>}
        </div></Panel>
        <Panel title="Screenshots" className="w6" actions={keep === undefined ? undefined : <span className="small faint">deleted after {count(keep, 'minute')}</span>}>{data.captures.length ? <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(150px, 1fr))', gap: 10 }}>{data.captures.slice(0, 6).map((c: M) => <figure key={c.name}><Shot name={c.name} /><figcaption className="small faint">{when(c.at)}</figcaption></figure>)}</div> : <p className="soft small">None right now.</p>}</Panel>
        <Panel title="What it never touches" className="w6" actions={<a className="btn bare little" href="#/settings/desktop">Change</a>}><div className="stack"><p className="small soft">These programs are neither read nor clicked, and nothing is ever typed into a password field:</p><div className="row wrap tight">{data.hands_off.map((h: string) => <Tag key={h}>{h}</Tag>)}</div></div></Panel>
        <Panel title="Busiest programs" flush scroll className="w12">{machine ? <table><thead><tr><th>Program</th><th className="right">Process</th><th className="right">Processor</th><th className="right">Memory</th><th /></tr></thead><tbody>{machine.processes.slice(0, 14).map((p: M) => <tr key={p.pid}><td>{p.name}</td><td className="right faint">{p.pid}</td><td className="right">{Math.round(p.cpu)}%</td><td className="right">{memory(p.ram_mb)}</td><td className="right"><Act small tone="bare" run={() => press('process_stop', { pid: p.pid })}>End</Act></td></tr>)}</tbody></table> : <Empty>Reading…</Empty>}</Panel>
      </div>
    </>
  );
}

