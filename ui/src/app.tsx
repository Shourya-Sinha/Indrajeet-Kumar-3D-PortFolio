import { Activity, Bot, BrainCircuit, Clapperboard, Code2, Maximize, Mic, MicOff, MonitorCog, OctagonX, PanelLeft, Search, Settings2, ShieldCheck, TerminalSquare, Volume2, X, type LucideIcon } from 'lucide-react';
import { Component, useEffect, useState, type ReactNode } from 'react';
import { api } from './lib/api';
import { begin, dismiss, failed, pair, saveSettings, useData, useLive, useMonitor } from './lib/live';
import { Command } from './pages/command';
import { Models, modelTone } from './pages/models';
import { Desktop } from './pages/desktop';
import { Coding } from './pages/coding';
import { Security } from './pages/security';
import { Research } from './pages/research';
import { Memory } from './pages/memory';
import { Automation } from './pages/automation';
import { Logs } from './pages/logs';
import { Settings } from './pages/settings';
import { Asks } from './ui/asks';
import { Act, Button, Dot, Note } from './ui/kit';

const PAGES: [string, string, LucideIcon, () => ReactNode][] = [
  ['command', 'Command Center', TerminalSquare, () => <Command />], ['models', 'AI Models', Bot, () => <Models />], ['desktop', 'Desktop Control', MonitorCog, () => <Desktop />], ['coding', 'Coding Lab', Code2, () => <Coding />],
  ['security', 'Cybersecurity Lab', ShieldCheck, () => <Security />], ['research', 'Research', Search, () => <Research />], ['memory', 'Memory', BrainCircuit, () => <Memory />], ['automation', 'Automation', Clapperboard, () => <Automation />],
  ['logs', 'Activity Logs', Activity, () => <Logs />], ['settings', 'Settings', Settings2, () => <Settings />],
];

export const go = (page: string) => (location.hash = `#/${page}`);
const here = () => location.hash.replace(/^#\//, '').split('/')[0] || 'command';

export function useRoute() {
  const [route, setRoute] = useState(location.hash);
  useEffect(() => {
    const change = () => setRoute(location.hash);
    addEventListener('hashchange', change);
    return () => removeEventListener('hashchange', change);
  }, []);
  return route.replace(/^#\//, '').split('/').slice(1);
}

const VOICE: Record<string, string> = { listening: 'Listening', transcribing: 'Understanding', thinking: 'Working', speaking: 'Speaking', off: 'Voice off' };

function StatusBar() {
  const voice = useLive((s) => s.voice), sample = useLive((s) => s.sample), estop = useLive((s) => s.estop), connected = useLive((s) => s.connected), waiting = useLive((s) => s.approvals.length);
  const active = useLive((s) => s.runs.filter((r) => r.status === 'running' || r.status === 'queued').length);
  useMonitor();
  const { data } = useData<any>('/models', ['model.health', 'model.switched', 'model.download']);
  const first = data?.roles.chat.effective.map((id: string) => data.models.find((m: any) => m.id === id)).find((m: any) => m?.usable);
  const idle = voice?.mode === 'wake_word' ? `Say "${voice.wake_phrases[0]}"` : voice?.mode === 'continuous' ? 'Open microphone' : 'Push to talk';
  return (
    <header className={`bar ${estop.active ? 'stopped' : ''}`}>
      <div className="mark"><img src="/icon.svg" width="22" height="22" alt="" /><span>JARVIS</span></div>
      {!connected && <div className="warn" role="status">Connection lost, trying again</div>}
      {estop.active ? (
        <div className="grow strong" role="alert"><OctagonX size={17} className="bad" /><span className="cut">Emergency stop is on ({estop.reason}). JARVIS can only read until you reset it.</span></div>
      ) : (
        <>
          <a className="soft" href="#/settings/voice" style={{ textDecoration: 'none' }} title={voice?.problem || (voice?.microphone ? 'The microphone is open right now' : 'The microphone is closed')}>
            {voice?.state === 'speaking' ? <Volume2 size={15} className="live" /> : voice?.microphone ? <Mic size={15} className="live" /> : <MicOff size={15} />}
            <span className="nowrap">{VOICE[voice?.state ?? 'off'] ?? idle}</span>{voice?.problem && <Dot tone="warn" />}
          </a>
          <a className="soft wide" href="#/models" style={{ textDecoration: 'none' }} title="The model that answers first"><Dot tone={first ? modelTone(first) : 'warn'} /><span className="cut">{first ? `${first.label || first.model}, ${first.locality === 'local' ? 'on this computer' : 'cloud'}` : data ? 'No model is ready' : 'Models'}</span></a>
          <div className="soft wide small nowrap"><span>CPU {Math.round(Number(sample.cpu ?? 0))}%</span><span>Memory {Math.round(Number(sample.ram ?? 0))}%</span>{sample.gpu !== undefined && <span>GPU {Math.round(Number(sample.gpu))}%</span>}{sample.battery !== undefined && <span>Battery {Number(sample.battery)}%</span>}</div>
          {(active > 0 || waiting > 0) && <div className="small nowrap">{active > 0 && <span className="live">{active} running</span>}{waiting > 0 && <span className="warn">{waiting} waiting for you</span>}</div>}
        </>
      )}
      <div className="last">
        {estop.active ? <Act run={() => api('/estop/reset', { method: 'POST' })}>Reset the stop</Act> : <Button tone="stop" onClick={() => void api('/estop', { body: { text: 'pressed in the control panel' } }).catch(failed)} title="Stops everything at once and blocks new actions"><OctagonX size={16} />Emergency stop</Button>}
      </div>
    </header>
  );
}

function Gate() {
  const [code, setCode] = useState('');
  const [problem, setProblem] = useState('');
  const send = async (value: string) => {
    setProblem('');
    try {
      await pair(value);
    } catch (error) {
      setProblem(error instanceof Error ? error.message : String(error));
    }
  };
  useEffect(() => {
    const given = /pair=([A-Za-z0-9-]+)/.exec(location.hash)?.[1];
    if (given) {
      history.replaceState(null, '', location.pathname);
      void send(given);
    }
  }, []);
  return (
    <main className="gate">
      <form onSubmit={(e) => (e.preventDefault(), void send(code))}>
        <img src="/icon.svg" width="44" height="44" alt="" />
        <h1>Pair this browser with JARVIS</h1>
        <p className="soft">JARVIS shows a pairing code in the window where it runs. For a new one, open a terminal and type <code>jarvis link</code>.</p>
        <label className="field"><span className="sr">Pairing code</span><input value={code} onChange={(e) => setCode(e.target.value)} placeholder="ABCD-EFGH" autoFocus autoComplete="off" spellCheck={false} maxLength={12} /></label>
        {problem && <Note tone="bad">{problem}</Note>}
        <button className="btn main" disabled={code.replace(/\W/g, '').length < 8}>Pair</button>
      </form>
    </main>
  );
}

class Guard extends Component<{ children: ReactNode; page: string }, { problem: string }> {
  state = { problem: '' };
  static getDerivedStateFromError = (error: Error) => ({ problem: error.message });
  componentDidUpdate(before: { page: string }) {
    if (before.page !== this.props.page && this.state.problem) this.setState({ problem: '' });
  }
  render() {
    return this.state.problem ? <div className="page"><Note tone="bad">This page ran into a problem: {this.state.problem}. The other pages still work.</Note></div> : this.props.children;
  }
}

function Toasts() {
  const toasts = useLive((s) => s.toasts);
  return <div className="toasts" role="status">{toasts.map((t) => <div key={t.id} className={`toast ${t.tone}`}><div className="grow break">{t.title && <b className="strong">{t.title}</b>}<div className={t.title ? 'soft' : ''}>{t.text}</div></div><Button tone="bare" small icon aria-label="Dismiss" onClick={() => dismiss(t.id)}><X size={14} /></Button></div>)}</div>;
}

export function App() {
  const phase = useLive((s) => s.phase), compact = useLive((s) => Boolean(s.settings.ui?.compact)), recovered = useLive((s) => s.boot?.recovered);
  const [page, setPage] = useState(here);
  useEffect(() => {
    void begin();
    const change = () => setPage(here());
    addEventListener('hashchange', change);
    return () => removeEventListener('hashchange', change);
  }, []);
  if (phase === 'pair') return <Gate />;
  if (phase === 'loading') return <main className="gate soft">Connecting to JARVIS…</main>;
  const show = PAGES.find(([id]) => id === page) ?? PAGES[0];
  return (
    <div className={`frame ${compact ? 'compact' : ''}`}>
      <StatusBar />
      <nav className="nav" aria-label="Pages">
        {PAGES.map(([id, name, Icon]) => <a key={id} href={`#/${id}`} aria-current={show[0] === id ? 'page' : undefined} title={name}><Icon size={18} aria-hidden /><span>{name}</span></a>)}
        <div className="end">
          <Button tone="bare" icon aria-label={compact ? 'Normal size' : 'Compact view'} title={compact ? 'Normal size' : 'Compact view'} onClick={() => void saveSettings({ ui: { compact: !compact } }).catch(failed)}><PanelLeft size={17} /></Button>
          <Button tone="bare" icon aria-label="Full screen" title="Full screen" onClick={() => void (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen()).catch(() => failed('This window does not allow full screen.'))}><Maximize size={16} /></Button>
        </div>
      </nav>
      <main className={`page ${show[0] === 'command' ? 'fill' : ''}`}>
        {recovered && <Note tone="warn">{recovered}</Note>}
        <Guard page={show[0]}>{show[3]()}</Guard>
      </main>
      <Asks />
      <Toasts />
    </div>
  );
}
