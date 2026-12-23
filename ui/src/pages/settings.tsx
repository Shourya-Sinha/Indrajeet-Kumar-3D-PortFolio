import { Download, FolderPlus, LogOut, Trash2, Volume2 } from 'lucide-react';
import { useEffect, useState, type ReactNode } from 'react';
import { api, session } from '../lib/api';
import { useRoute } from '../app';
import { bytes, count, when } from '../lib/format';
import { failed, saveSettings, useData, useLive } from '../lib/live';
import { useBrowserSound } from '../lib/sound';
import { Act, Button, Check, Confirm, Dot, Edited, Empty, Field, Head, Level, Loading, Modal, Note, Panel, Tag } from '../ui/kit';
import { Picker } from '../ui/picker';
import { Progress } from './models';

type M = Record<string, any>;
const useSection = (name: string) => {
  const values = useLive((s) => s.settings[name] ?? {}) as M;
  const change = (patch: M) => void saveSettings({ [name]: patch }).catch(failed);
  return [values, change] as const;
};
const Pick = ({ value, onChange, options }: { value: string; onChange: (v: string) => void; options: [string, string][] }) => <select value={value} onChange={(e) => onChange(e.target.value)}>{options.map(([id, name]) => <option key={id} value={id}>{name}</option>)}</select>;
const Num = ({ v, k, change, label, hint, min, max, step }: { v: M; k: string; change: (p: M) => void; label: string; hint?: string; min?: number; max?: number; step?: number }) => <Field label={label} hint={hint}><Edited type="number" min={min} max={max} step={step} value={v[k]} onSave={(x) => change({ [k]: Number(x) })} /></Field>;
const list = (text: string) => text.split(/[,\n]/).map((t) => t.trim()).filter(Boolean);

function You() {
  const [v, change] = useSection('owner');
  const [text, setText] = useState(v.instructions ?? '');
  useEffect(() => setText(v.instructions ?? ''), [v.instructions]);
  return <Panel title="You"><div className="stack"><div className="pair"><Field label="Your name"><Edited value={v.name} onSave={(x) => change({ name: x })} /></Field><Field label="Language of the answers"><Pick value={v.language} onChange={(x) => change({ language: x })} options={[['auto', 'The language I used'], ['en', 'Always English'], ['hi', 'Always Hindi']]} /></Field><Field label="Your town" hint="For the weather."><Edited value={v.city} onSave={(x) => change({ city: x })} placeholder="Patna" /></Field></div><Field label="Standing instructions" hint="JARVIS follows these in every request. Passwords do not belong here."><textarea rows={6} value={text} maxLength={8000} onChange={(e) => setText(e.target.value)} placeholder="Answer briefly. Use metric units. Ask before you change more than three files." /></Field><div><Act disabled={text === (v.instructions ?? '')} run={async () => saveSettings({ owner: { instructions: text } })} done="Saved">Save the instructions</Act></div></div></Panel>;
}

function VoiceSettings() {
  const [v, change] = useSection('voice');
  const { data, reload } = useData<M>('/voice', ['voice.download']);
  const jobs = useLive((s) => s.downloads), status = useLive((s) => s.voice);
  const sound = useBrowserSound();
  const stt = v.stt ?? {}, tts = v.tts ?? {};
  if (!data || !v.mode) return <Loading />;
  const models = data.models;
  const get = (kind: string, item: string) => api('/voice/download', { body: { kind, item } });
  const active = Object.values(jobs).filter((j) => j.kind && j.item);
  const voices = (language: string) => data.voices.filter((x: M) => x.language.toLowerCase().startsWith(language));
  const wake = models.wake.models.find((m: M) => m.id === v.wake_model), size = models.stt.sizes.find((s: M) => s.id === stt.model);
  const modelRow = (kind: string, item: M, name: string, size_: string, note = '') => <div key={item.id} className="row"><span className="grow">{name}<span className="small faint" style={{ display: 'block' }}>{size_}{note ? `. ${note}` : ''}</span></span>{item.installed ? <><Tag tone="good">installed</Tag><Act small icon tone="bare" aria-label={`Delete ${name}`} run={() => api('/voice/remove', { body: { kind, item: item.id } }).then(reload)}><Trash2 size={14} /></Act></> : <Act small run={() => get(kind, item.id)}><Download size={14} />Get</Act>}</div>;
  return (
    <>
      <Panel title="How you talk to JARVIS"><div className="stack">
        {status?.problem && <Note tone="warn">{status.problem}</Note>}
        <div className="pair"><Field label="Listening" hint={v.mode === 'push_to_talk' ? 'The microphone is open only while you hold the key or the button.' : v.mode === 'wake_word' ? 'The microphone stays open. Sound is checked for the wake word on this computer and then thrown away.' : v.mode === 'continuous' ? 'JARVIS reacts to everything it hears that sounds like a request.' : ''}><Pick value={v.mode} onChange={(x) => change({ mode: x })} options={[['push_to_talk', 'While I hold a key'], ['wake_word', 'After the wake word'], ['continuous', 'Always'], ['off', 'Off']]} /></Field>
          <Field label="Answers are spoken"><Pick value={v.speak_replies} onChange={(x) => change({ speak_replies: x })} options={[['voice', 'When I spoke'], ['always', 'Always'], ['never', 'Never']]} /></Field>
          <Field label="Microphone and speaker of" hint={status?.audio === 'browser' ? 'This browser is used now.' : 'This computer is used now.'}><Pick value={v.audio} onChange={(x) => change({ audio: x })} options={[['auto', 'Whatever works'], ['host', 'This computer'], ['browser', 'This browser']]} /></Field>
          {data.devices.inputs.length > 0 && <Field label="Microphone"><Pick value={v.input_device} onChange={(x) => change({ input_device: x })} options={[['', 'As in Windows'], ...data.devices.inputs.map((d: string) => [d, d] as [string, string])]} /></Field>}
          {data.devices.outputs.length > 0 && <Field label="Speaker"><Pick value={v.output_device} onChange={(x) => change({ output_device: x })} options={[['', 'As in Windows'], ...data.devices.outputs.map((d: string) => [d, d] as [string, string])]} /></Field>}</div>
        {sound.wanted && <div className="row"><Act run={async () => (sound.on ? sound.stop() : sound.start())}>{sound.on ? 'Stop using the microphone of this browser' : 'Use the microphone of this browser'}</Act><span className="small soft">{data.devices.error || 'No microphone was found on the computer itself.'}</span></div>}
        <Check checked={v.barge_in} onChange={(on) => change({ barge_in: on })} hint="JARVIS stops speaking when you start.">You may interrupt</Check>
        {active.map((j) => <Progress key={j.id} job={j} cancel={() => api(`/voice/download/${j.id}/cancel`, { method: 'POST' })} />)}
      </div></Panel>
      <Panel title="Wake word"><div className="stack">
        <div className="pair"><Field label="Word"><Pick value={v.wake_engine === 'transcript' ? 'own' : v.wake_model} onChange={(x) => change(x === 'own' ? { wake_engine: 'transcript' } : { wake_engine: 'openwakeword', wake_model: x })} options={[...models.wake.models.map((m: M) => [m.id, `"${m.phrase}"`] as [string, string]), ['own', 'My own words']]} /></Field>
          {v.wake_engine === 'transcript' ? <Field label="Your words" hint="Separated by commas. Needs more processor time, because everything that is said has to be transcribed."><Edited value={v.wake_phrases.join(', ')} onSave={(x) => change({ wake_phrases: list(x) })} /></Field> : <Field label={`Sensitivity: ${Math.round((1 - v.wake_threshold) * 100)}%`} hint="Higher reacts sooner, but also to similar words."><input type="range" min={5} max={95} value={Math.round((1 - v.wake_threshold) * 100)} onChange={(e) => change({ wake_threshold: Math.round(100 - Number(e.target.value)) / 100 })} /></Field>}</div>
        {!models.wake.runtime && <Note tone="warn">The voice packages are not installed. {models.how.voice}</Note>}
        {v.wake_engine !== 'transcript' && !wake?.installed && <div className="row"><Act run={() => get('wake', v.wake_model)}><Download size={14} />Get the wake word models ({bytes(models.wake.size)})</Act></div>}
        <p className="small faint">{models.wake.license}</p>
      </div></Panel>
      <Panel title="Understanding speech"><div className="stack">
        <div className="pair"><Field label="Where"><Pick value={stt.engine} onChange={(x) => change({ stt: { engine: x, ...(x === 'faster-whisper' ? { model: 'small' } : {}) } })} options={[['faster-whisper', 'On this computer (Whisper)'], ['openai', 'A provider in the cloud']]} /></Field>
          {stt.engine === 'openai' ? <><Provider value={stt.provider} onChange={(x) => change({ stt: { provider: x } })} /><Field label="Model" hint="Your voice is sent to this provider."><Edited value={stt.model} onSave={(x) => change({ stt: { model: x } })} /></Field></> : <Field label="Model" hint={size && !size.installed ? 'Download it below first.' : ''}><Pick value={stt.model} onChange={(x) => change({ stt: { model: x } })} options={models.stt.sizes.map((s: M) => [s.id, `${s.id}${s.installed ? '' : ' (not downloaded)'}`] as [string, string])} /></Field>}
          <Field label="Language"><Pick value={stt.language} onChange={(x) => change({ stt: { language: x } })} options={[['auto', 'English, Hindi and Hinglish'], ['en', 'Only English'], ['hi', 'Only Hindi']]} /></Field>
          {stt.engine !== 'openai' && <Field label="Runs on"><Pick value={stt.device} onChange={(x) => change({ stt: { device: x } })} options={[['auto', 'Graphics card if possible'], ['cpu', 'Processor'], ['cuda', 'Graphics card']]} /></Field>}
          <Num v={v} k="silence_ms" change={change} label="Pause that ends a sentence, in ms" min={200} max={3000} step={50} /><Num v={v} k="follow_up_s" change={change} label="Seconds to answer without the wake word" min={0} max={60} /></div>
        {stt.engine !== 'openai' && <div className="list">{models.stt.sizes.map((s: M) => modelRow('stt', s, `Whisper ${s.id}`, `${s.download_mb} MB`, s.note))}</div>}
      </div></Panel>
      <Panel title="Voice of JARVIS" actions={<Act small run={() => api('/voice/say', { body: { text: 'Hello, I am JARVIS. नमस्ते, मैं जार्विस हूँ।' } })}><Volume2 size={14} />Try it</Act>}><div className="stack">
        <div className="pair"><Field label="Engine"><Pick value={tts.engine} onChange={(x) => change({ tts: { engine: x } })} options={[['auto', 'The best one that works'], ['sapi', 'Windows voices'], ['piper', 'Piper, natural voices'], ['espeak', 'eSpeak, simple'], ['browser', 'Voices of the browser'], ['off', 'No voice']]} /></Field>
          <Field label="English voice"><Pick value={tts.voice_en} onChange={(x) => change({ tts: { voice_en: x } })} options={[['', 'Automatic'], ...voices('en').map((x: M) => [x.id, `${x.name} (${x.engine})`] as [string, string])]} /></Field>
          <Field label="Hindi voice" hint={voices('hi').length ? '' : 'None is installed. Get one below, or add Hindi in Windows Settings > Time & language > Speech.'}><Pick value={tts.voice_hi} onChange={(x) => change({ tts: { voice_hi: x } })} options={[['', 'Automatic'], ...voices('hi').map((x: M) => [x.id, `${x.name} (${x.engine})`] as [string, string])]} /></Field>
          <Field label={`Speed: ${tts.rate}`}><input type="range" min={0.5} max={2} step={0.05} value={tts.rate ?? 1} onChange={(e) => change({ tts: { rate: Number(e.target.value) } })} /></Field><Field label={`Loudness: ${Math.round((tts.volume ?? 1) * 100)}%`}><input type="range" min={0} max={1} step={0.05} value={tts.volume ?? 1} onChange={(e) => change({ tts: { volume: Number(e.target.value) } })} /></Field></div>
        {models.tts.runtime ? <div className="list">{models.tts.voices.map((x: M) => modelRow('tts', x, x.label, bytes(x.size), x.license))}</div> : <Note>Natural voices need Piper, a program with the licence GPL-3.0. {models.how.piper}</Note>}
      </div></Panel>
    </>
  );
}

function Provider({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const { data } = useData<M>('/models');
  return <Field label="Provider"><Pick value={value} onChange={onChange} options={[['', 'Choose one'], ...(data?.providers ?? []).filter((p: M) => p.kind === 'openai').map((p: M) => [p.id, p.name] as [string, string])]} /></Field>;
}

function FilesSettings() {
  const [v, change] = useSection('files');
  const [pick, setPick] = useState(false), [terminal, setTerminal] = [useSection('terminal')[0], useSection('terminal')[1]];
  const roots: M[] = v.roots ?? [];
  return (
    <>
      <Panel title="Folders JARVIS may use" flush actions={<Button small onClick={() => setPick(true)}><FolderPlus size={14} />Add a folder</Button>}>
        {roots.length ? <div className="list">{roots.map((r, i) => <div key={r.path} className="row wrap"><span className="mono small grow break">{r.path}</span><select value={r.access} aria-label="Rights" style={{ width: 'auto', minHeight: 28 }} onChange={(e) => change({ roots: roots.map((x, n) => (n === i ? { ...x, access: e.target.value } : x)) })}><option value="read">only read</option><option value="write">read and change</option></select><Button small icon tone="bare" aria-label={`Remove ${r.path}`} onClick={() => change({ roots: roots.filter((_, n) => n !== i) })}><Trash2 size={14} /></Button></div>)}</div> : <Empty>None. JARVIS cannot open a single file until you add a folder.</Empty>}
        {pick && <Picker close={() => setPick(false)} action="Allow this folder" choose={async (path) => { await saveSettings({ files: { roots: [...roots.filter((r) => r.path !== path), { path, access: 'read' }] } }); setPick(false); }} />}
      </Panel>
      <Panel title="Files that stay closed"><Field label="Patterns" hint="Even inside allowed folders, JARVIS never opens these, and never commits them to Git. A name after ! is an exception, such as !.env.example."><textarea rows={4} defaultValue={(v.deny_patterns ?? []).join(', ')} key={(v.deny_patterns ?? []).join()} onBlur={(e) => change({ deny_patterns: list(e.target.value) })} /></Field></Panel>
      <Panel title="Commands"><div className="stack"><Check checked={terminal.enabled} onChange={(on) => setTerminal({ enabled: on })} hint="Commands that only read run at once. All others ask first, and some are never run.">JARVIS may run commands</Check><div className="pair"><Field label="Shell"><Pick value={terminal.shell} onChange={(x) => setTerminal({ shell: x })} options={[['auto', 'Automatic'], ['powershell', 'Windows PowerShell'], ['pwsh', 'PowerShell 7'], ['cmd', 'Command Prompt'], ['bash', 'Bash']]} /></Field><Num v={terminal} k="default_timeout_s" change={setTerminal} label="Time limit in seconds" min={1} max={3600} /></div></div></Panel>
    </>
  );
}

function PermissionSettings() {
  const [v, change] = useSection('permissions');
  const { data, reload } = useData<M[]>('/tools');
  const [query, setQuery] = useState('');
  const rule: [string, string][] = [['allow', 'Do it'], ['ask', 'Ask me'], ['deny', 'Never']];
  const shown = (data ?? []).filter((t) => !t.owner_only && `${t.name} ${t.id} ${t.category}`.toLowerCase().includes(query.toLowerCase()));
  return (
    <>
      <Panel title="What JARVIS may do by itself"><div className="stack">
        <div className="pair"><Field label={<span className="row"><Level level={1} />Reading and looking</span>}><Pick value={v.read_only} onChange={(x) => change({ read_only: x })} options={rule} /></Field><Field label={<span className="row"><Level level={2} />Opening programs, clicking, typing</span>}><Pick value={v.normal} onChange={(x) => change({ normal: x })} options={rule} /></Field><Field label={<span className="row"><Level level={3} />Changing files, running programs</span>} hint={v.elevated === 'allow' ? 'JARVIS will change files without asking you.' : ''}><Pick value={v.elevated} onChange={(x) => change({ elevated: x })} options={rule} /></Field><Field label={<span className="row"><Level level={4} />Deleting, shutting down</span>} hint="Always needs a typed word. That cannot be switched off."><Pick value={v.critical} onChange={(x) => change({ critical: x })} options={rule.slice(1)} /></Field></div>
        <Field label="After JARVIS has read a website, a mail or a file" hint="Such content can hold hidden orders. With the first choice every action asks from then on."><Pick value={v.untrusted_escalation} onChange={(x) => change({ untrusted_escalation: x })} options={[['strict', 'Ask before everything'], ['balanced', 'Ask before new addresses, input, programs and changes'], ['off', 'Do not ask more than usual']]} /></Field>
        <div className="pair"><Num v={v} k="approval_timeout_s" change={change} label="Seconds to answer a question" hint="No answer counts as no." min={5} max={3600} /><Num v={v} k="grant_minutes" change={change} label="Minutes an allowance lasts" min={1} max={480} /></div>
        <Check checked={v.lockdown} onChange={(on) => change({ lockdown: on })} hint="JARVIS can only read, whatever else is set.">Lockdown</Check>
        <div><Act tone="stop" run={() => api('/grants', { method: 'DELETE' })} done="Everything was withdrawn">Withdraw all permissions now</Act></div>
      </div></Panel>
      <Panel title="Rules for single tools" flush actions={<input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search" aria-label="Search tools" style={{ width: 170, minHeight: 28 }} />}><div className="scrollx" style={{ maxHeight: 460, overflowY: 'auto' }}><table><tbody>{shown.map((t) => <tr key={t.id}><td><Level level={t.level} /></td><td><span className="strong">{t.name}</span><span className="small faint" style={{ display: 'block' }}>{t.available ? t.description : t.unavailable_reason}</span></td><td style={{ width: 150 }}><select value={t.policy ?? 'default'} aria-label={`Rule for ${t.name}`} onChange={(e) => void api(`/tools/${t.id}/policy`, { method: 'PUT', body: { policy: e.target.value } }).then(reload, failed)}><option value="default">As above</option>{rule.map(([id, name]) => <option key={id} value={id}>{name}</option>)}</select></td></tr>)}</tbody></table></div></Panel>
    </>
  );
}

function DesktopSettings() {
  const [v, change] = useSection('desktop'), [b, setB] = useSection('browser'), [r, setR] = useSection('retention');
  return (
    <>
      <Panel title="Mouse, keyboard and windows"><div className="stack"><Check checked={v.enabled} onChange={(on) => change({ enabled: on })}>JARVIS may control the desktop</Check><Check checked={v.corner_failsafe} onChange={(on) => change({ corner_failsafe: on })}>Moving the mouse into the top left corner is the emergency stop</Check><Check checked={v.battery_alerts} onChange={(on) => change({ battery_alerts: on })}>Tell me when the battery is low or full</Check><Check checked={v.camera} onChange={(on) => change({ camera: on })} hint="One picture at a time, and only after you agreed to it.">JARVIS may use the camera</Check>
        <div className="pair"><Field label="Key for the emergency stop"><Edited value={v.stop_hotkey} onSave={(x) => change({ stop_hotkey: x })} /></Field><Field label="Key to talk" hint="Hold it, or tap it once."><Edited value={v.talk_hotkey} onSave={(x) => change({ talk_hotkey: x })} /></Field><Num v={v} k="move_duration_s" change={change} label="Seconds for a mouse movement" min={0} max={3} step={0.05} /><Num v={r} k="captures_minutes" change={setR} label="Minutes until screenshots are deleted" min={1} /></div>
        <Field label="Programs JARVIS never reads or touches" hint="Names of the program files without .exe."><textarea rows={3} defaultValue={(v.hands_off ?? []).join(', ')} key={(v.hands_off ?? []).join()} onBlur={(e) => change({ hands_off: list(e.target.value) })} /></Field></div></Panel>
      <Panel title="JARVIS's own browser"><div className="stack"><Check checked={b.enabled} onChange={(on) => setB({ enabled: on })}>JARVIS may use a browser window of its own</Check><div className="pair"><Field label="Browser"><Pick value={b.channel} onChange={(x) => setB({ channel: x })} options={[['auto', 'Edge or Chrome'], ['msedge', 'Edge'], ['chrome', 'Chrome'], ['chromium', 'Chromium']]} /></Field><Field label="Window"><Pick value={b.headless} onChange={(x) => setB({ headless: x })} options={[['auto', 'Visible'], ['yes', 'Hidden'], ['no', 'Always visible']]} /></Field><Field label="Path of the program" hint="Only if it is not found."><Edited value={b.executable} onSave={(x) => setB({ executable: x })} /></Field></div><Check checked={b.allow_private_hosts} onChange={(on) => setB({ allow_private_hosts: on })} hint="Needed to test a site on your own computer. JARVIS itself stays out of reach.">Pages may reach this computer and the home network</Check></div></Panel>
    </>
  );
}

function ResearchSettings() {
  const [v, change] = useSection('research'), [lab, setLab] = useSection('security_lab');
  return (
    <>
      <Panel title="Web search"><div className="pair"><Field label="Address of your SearXNG server" hint="Its settings must allow JSON answers."><Edited value={v.searxng_url} onSave={(x) => change({ searxng_url: x })} placeholder="http://localhost:8080" /></Field><Num v={v} k="max_sources" change={change} label="Sources for one answer" min={1} max={12} /></div><p className="small soft" style={{ marginTop: 10 }}>Keys for search services are entered on the <a href="#/research">Research page</a>.</p></Panel>
      <Panel title="Security scans"><div className="stack"><Check checked={lab.use_osv} onChange={(on) => setLab({ use_osv: on })} hint="Names and versions of your packages are sent to osv.dev.">Look up dependencies online</Check><Check checked={lab.online_rules} onChange={(on) => setLab({ online_rules: on })} hint="Downloads the public rules of semgrep.dev for each scan.">Use the large public rule set of Semgrep too</Check><Num v={lab} k="scan_timeout_s" change={setLab} label="Time limit for one scanner, in seconds" min={10} max={7200} /></div></Panel>
    </>
  );
}

function SpeedSettings() {
  const [v, change] = useSection('performance');
  return <Panel title="Speed and limits"><div className="stack"><div className="pair"><Num v={v} k="max_concurrent_runs" change={change} label="Requests at the same time" min={1} max={10} /><Num v={v} k="run_deadline_s" change={change} label="Longest time for one request, in seconds" min={30} max={7200} /><Num v={v} k="max_steps" change={change} label="Model steps for one request" min={1} max={200} /><Num v={v} k="max_tool_calls" change={change} label="Actions for one request" min={1} max={400} /><Num v={v} k="min_free_ram_mb" change={change} label="Memory to keep free, in MB" hint="A local model is not loaded when less would be left." min={0} /><Field label="Local model stays loaded for" hint="Such as 10m or 1h. 0 frees the memory at once."><Edited value={v.ollama_keep_alive} onSave={(x) => change({ ollama_keep_alive: x })} /></Field></div><Check checked={v.warm_up_local} onChange={(on) => change({ warm_up_local: on })} hint="The first answer comes sooner, but the memory is used all the time.">Load the local model when JARVIS starts</Check></div></Panel>;
}

function PanelSettings() {
  const [v, change] = useSection('ui');
  const { data, reload } = useData<M[]>('/sessions');
  const { data: about } = useData<M>('/settings');
  const [code, setCode] = useState(''), [leave, setLeave] = useState(false);
  const version = useLive((s) => s.boot?.version);
  return (
    <>
      <Panel title="Control panel"><div className="stack"><Check checked={v.compact} onChange={(on) => change({ compact: on })}>Compact view</Check><Check checked={v.desktop_notices} onChange={(on) => change({ desktop_notices: on })}>Reminders as Windows notifications</Check><dl className="facts small"><dt>Version</dt><dd>{version}</dd><dt>Data folder</dt><dd className="mono">{about?.home}</dd><dt>Keys are kept in</dt><dd>{about?.store}</dd></dl></div></Panel>
      <Panel title="Paired browsers" flush actions={<Act small run={async () => setCode((await api<{ code: string }>('/link', { method: 'POST' })).code)}>Pair another</Act>}><div className="list">{(data ?? []).map((s, i) => <div key={i} className="row"><Dot tone={s.this ? 'live' : ''} /><span className="grow">{s.label || 'Browser'}{s.this && <span className="small live"> this one</span>}<span className="small faint" style={{ display: 'block' }}>paired {when(s.created_at)}, last seen {when(s.last_seen)}</span></span></div>)}</div><div className="row" style={{ padding: 14 }}>{(data?.length ?? 0) > 1 && <Act small run={() => api('/sessions', { method: 'DELETE' }).then(reload)} done="Only this browser is paired now">Sign out {count((data?.length ?? 1) - 1, 'other')}</Act>}<Button small onClick={() => setLeave(true)}><LogOut size={14} />Unpair this browser</Button></div></Panel>
      {code && <Modal title="Pair another browser" onClose={() => (setCode(''), reload())}><div className="stack"><p className="soft">Enter this code there. It works once, for ten minutes.</p><p className="mono" style={{ fontSize: 30, letterSpacing: '.1em' }}>{code}</p></div></Modal>}
      {leave && <Confirm title="Unpair this browser?" text="You need a new code to come back: jarvis link" action="Unpair" onClose={() => setLeave(false)} run={async () => { await api('/session', { method: 'DELETE' }); session.set(''); location.reload(); }} />}
    </>
  );
}

const SECTIONS: [string, string, () => ReactNode][] = [['you', 'You', You], ['voice', 'Voice', VoiceSettings], ['files', 'Files and commands', FilesSettings], ['permissions', 'Permissions', PermissionSettings], ['desktop', 'Desktop and browser', DesktopSettings], ['research', 'Research and scans', ResearchSettings], ['speed', 'Speed and limits', SpeedSettings], ['panel', 'This panel', PanelSettings]];

export function Settings() {
  const [section = 'you'] = useRoute();
  const Show = (SECTIONS.find((s) => s[0] === section) ?? SECTIONS[0])[2];
  return (
    <>
      <Head title="Settings" text="Changes count at once. Models and keys are on their own pages." />
      <div className="settings"><nav aria-label="Settings">{SECTIONS.map(([id, name]) => <button key={id} type="button" aria-current={section === id} onClick={() => (location.hash = `#/settings/${id}`)}>{name}</button>)}</nav><div className="stack" style={{ gap: 14 }}><Show key={section} /></div></div>
    </>
  );
}
