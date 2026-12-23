// What is going on right now, kept in step with JARVIS over one WebSocket.
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { api, session, ApiError } from './api';

export type Step = {
  id: string; kind: 'tool' | 'note' | 'delegate' | 'switch'; text: string; tool?: string; level?: number; target?: string; status: string; actor?: string; reason?: string;
  started: number; ms?: number | null; output?: string; result?: string;
};
export type Answered = { provider: string; provider_name?: string; model: string; id: string; label: string; locality: string };
export type Source = { n: number; url: string; title: string };
export type Run = {
  id: string; conversation: string; text: string; source: string; agent: string; status: string; steps: Step[]; answer: string; error: string; models: Answered[]; sources: Source[];
  created: number; ms?: number; thinking: boolean; tokens?: number;
};
export type Approval = {
  id: string; run_id: string | null; call_id: string; tool: string; level: number; level_name: string; summary: string; target: string; reason: string; detail: Record<string, any>;
  can_grant: boolean; covers: string; confirm_phrase: string; source: string; requested_at: number; expires_at: number; status: string;
};
export type Voice = { state: string; mode: string; muted: boolean; microphone: boolean; audio: string; browser_connected: boolean; problem: string; wake_phrases: string[]; hotkeys: Record<string, string> | string[]; hotkey_problems: string[] };
export type Sample = Record<string, number | boolean>;
export type Toast = { id: number; title: string; text: string; tone: 'info' | 'good' | 'warn' | 'bad' };
export type Boot = {
  version: string; seq: number; platform: string; settings: Record<string, any>; hardware: Record<string, any>; agents: { id: string; name: string; description: string; tools: string[] }[];
  models_ready: number; models: number; recovered: string; store: string;
};
export type Event = { seq: number; ts: number; type: string; data: Record<string, any> };

type State = {
  phase: 'loading' | 'pair' | 'ready'; connected: boolean; boot: Boot | null; settings: Record<string, any>; estop: { active: boolean; reason: string; since: number | null }; approvals: Approval[]; grants: { tool: string; covers: string; expires_at: number }[];
  voice: Voice | null; level: number; draft: string; heard: string; saying: string; sample: Sample; samples: Sample[]; runs: Run[]; conversation: string | null; actions: Step[]; toasts: Toast[];
  downloads: Record<string, Record<string, any>>; scans: Record<string, Record<string, any>>;
};

let state: State = {
  phase: 'loading', connected: false, boot: null, settings: {}, estop: { active: false, reason: '', since: null }, approvals: [], grants: [], voice: null, level: 0, draft: '', heard: '', saying: '', sample: {}, samples: [], runs: [],
  conversation: null, actions: [], toasts: [], downloads: {}, scans: {},
};
const watchers = new Set<() => void>();
const listeners = new Set<(event: Event) => void>();

function set(patch: Partial<State>) {
  state = { ...state, ...patch };
  for (const call of watchers) call();
}

export const current = () => state;
export const useLive = <T,>(pick: (s: State) => T): T => useSyncExternalStore((call) => (watchers.add(call), () => watchers.delete(call)), () => pick(state));

let toastId = 0;
export function toast(text: string, tone: Toast['tone'] = 'info', title = '') {
  const id = ++toastId;
  set({ toasts: [...state.toasts.slice(-3), { id, title, text, tone }] });
  setTimeout(() => dismiss(id), tone === 'bad' ? 9000 : 5500);
}
export const dismiss = (id: number) => set({ toasts: state.toasts.filter((t) => t.id !== id) });
export const failed = (problem: unknown) => toast(problem instanceof Error ? problem.message : String(problem), 'bad');

// -- runs -------------------------------------------------------------------------------------------

function edit(id: string, change: (run: Run) => Run) {
  const at = state.runs.findIndex((r) => r.id === id);
  if (at < 0) return;
  const runs = [...state.runs];
  runs[at] = change(runs[at]);
  set({ runs });
}

const editStep = (steps: Step[], id: string, patch: Partial<Step> | ((s: Step) => Partial<Step>)) => steps.map((s) => (s.id === id ? { ...s, ...(typeof patch === 'function' ? patch(s) : patch) } : s));

function apply({ type, data: d, ts }: Event) {
  const note = (kind: Step['kind'], text: string, extra: Partial<Step> = {}): Step => ({ id: `${type}-${ts}-${Math.random()}`, kind, text, status: 'ok', started: ts, ...extra });
  switch (type) {
    case 'run.created':
      if (state.runs.some((r) => r.id === d.id)) return;
      set({
        runs: [...state.runs.slice(-80), { id: d.id, conversation: d.conversation_id, text: d.text, source: d.source, agent: d.agent, status: 'queued', steps: [], answer: '', error: '', models: [], sources: [], created: d.created_at, thinking: false }],
        ...(d.source === 'voice' || !state.conversation ? { conversation: d.source === 'automation' ? state.conversation : d.conversation_id } : {}), ...(d.source === 'voice' ? { draft: '' } : {}),
      });
      return;
    case 'run.started': return edit(d.run_id, (r) => ({ ...r, status: 'running', agent: d.agent }));
    case 'run.agent': return edit(d.run_id, (r) => ({ ...r, agent: d.agent }));
    case 'run.thinking': return edit(d.run_id, (r) => ({ ...r, thinking: true }));
    case 'run.delta': return edit(d.run_id, (r) => ({ ...r, answer: r.answer + d.text, thinking: false }));
    case 'run.reset': return edit(d.run_id, (r) => ({ ...r, answer: '' }));
    case 'run.note': return edit(d.run_id, (r) => ({ ...r, answer: '', steps: [...r.steps, note('note', d.text)] }));
    case 'run.delegated': return edit(d.run_id, (r) => ({ ...r, steps: [...r.steps, note('delegate', d.task, { actor: d.agent })] }));
    case 'run.model':
      return edit(d.run_id, (r) => ({
        ...r, thinking: true, models: [...r.models.filter((m) => m.id !== d.id), { provider: d.provider, provider_name: d.provider_name, model: d.model, id: d.id, label: d.label, locality: d.locality }],
        steps: d.switched_from ? [...r.steps, note('switch', `Switched to ${d.label}`, { reason: d.reason })] : r.steps,
      }));
    case 'model.retry': return d.run_id ? edit(d.run_id, (r) => ({ ...r, steps: [...r.steps, note('switch', `Trying ${d.label} again in ${d.wait_s} s`, { reason: d.reason })] })) : undefined;
    case 'run.finished':
      return edit(d.run_id, (r) => ({ ...r, status: d.status, answer: d.status === 'done' ? d.text : r.answer, error: d.error, models: d.models, sources: d.sources ?? [], ms: d.duration_ms, thinking: false, agent: d.agent, tokens: (d.tokens_in ?? 0) + (d.tokens_out ?? 0) }));
    case 'tool.started': {
      const step: Step = { id: d.id, kind: 'tool', text: d.summary, tool: d.name, level: d.level, target: d.target, status: d.status, actor: d.actor, started: d.started_at };
      set({ actions: [...state.actions.slice(-60), step] });
      return d.run_id ? edit(d.run_id, (r) => ({ ...r, answer: '', thinking: false, steps: r.steps.some((s) => s.id === d.id) ? r.steps : [...r.steps, step] })) : undefined;
    }
    case 'tool.waiting': case 'tool.running': case 'tool.output': case 'tool.finished': {
      const patch = type === 'tool.output' ? (s: Step) => ({ output: ((s.output ?? '') + d.text).slice(-12_000) }) : type === 'tool.finished' ? { status: d.status, ms: d.duration_ms, result: d.summary } : { status: type === 'tool.waiting' ? 'approval' : 'running', reason: d.reason };
      set({ actions: editStep(state.actions, d.call_id, patch) });
      return d.run_id ? edit(d.run_id, (r) => ({ ...r, steps: editStep(r.steps, d.call_id, patch) })) : undefined;
    }
    case 'approval.requested': return set({ approvals: [...state.approvals.filter((a) => a.id !== d.id), d as Approval] });
    case 'approval.resolved': return set({ approvals: state.approvals.filter((a) => a.id !== d.id) });
    case 'grants': return set({ grants: d.grants });
    case 'estop': return set({ estop: d as State['estop'] });
    case 'voice.state': return set({ voice: d as Voice, ...(d.state === 'listening' ? {} : { level: 0 }), ...(d.state === 'speaking' ? {} : { saying: '' }) });
    case 'voice.level': return set({ level: d.level });
    case 'voice.partial': return set({ draft: d.text });
    case 'voice.final': return set({ draft: '', heard: d.text });
    case 'voice.nothing': return set({ draft: '' });
    case 'voice.speaking': return set({ saying: d.text });
    case 'voice.error': return toast(d.message, 'warn', 'Voice');
    case 'metrics.sample': return set({ sample: d, samples: [...state.samples.slice(-59), d] });
    case 'notification': return toast(d.text, 'info', d.title);
    case 'security.warning': return toast(`${d.source}: ${d.signs.join(', ')}. JARVIS treats this content as information only.`, 'warn', 'Suspicious content');
    case 'model.download': case 'voice.download': return set({ downloads: { ...state.downloads, [d.id]: d } });
    case 'scan.started': return set({ scans: { ...state.scans, [d.id]: { ...d, status: 'running' } } });
    case 'scan.progress': return set({ scans: { ...state.scans, [d.id]: { ...state.scans[d.id], engines: { ...state.scans[d.id]?.engines, [d.engine]: { ...d } } } } });
    case 'scan.finished': return set({ scans: { ...state.scans, [d.id]: { ...state.scans[d.id], ...d } } });
  }
}

// -- connection ----------------------------------------------------------------------------------------

let socket: WebSocket | null = null;
let seen = 0;
let wait = 500;
let sounds: ((data: ArrayBuffer | Record<string, any>) => void) | null = null;
let watching = 0;

export const tell = (message: Record<string, unknown> | ArrayBuffer) => {
  if (socket?.readyState === WebSocket.OPEN) socket.send(message instanceof ArrayBuffer ? message : JSON.stringify(message));
};
export const onSound = (call: typeof sounds) => (sounds = call);

function connect() {
  const link = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/api/ws`);
  link.binaryType = 'arraybuffer';
  socket = link;
  link.onopen = () => link.send(JSON.stringify({ type: 'auth', token: session.token, since: seen }));
  link.onmessage = ({ data }) => {
    if (data instanceof ArrayBuffer) return sounds?.(data);
    const event = JSON.parse(data);
    if (event.type === 'ready') {
      wait = 500;
      set({ connected: true });
      if (!event.complete) void refresh();
      if (watching) tell({ type: 'watch', on: true });
      for (const call of listeners) call({ seq: event.seq, ts: event.ts, type: 'connected', data: {} });
      return;
    }
    if (event.type === 'play' || event.type === 'flush') return sounds?.(event);
    if (!event.seq) return;
    seen = Math.max(seen, event.seq);
    apply(event);
    for (const call of listeners) call(event);
  };
  link.onclose = ({ code }) => {
    if (socket !== link) return;
    socket = null;
    set({ connected: false });
    if (code === 4401) return set({ phase: 'pair' });
    setTimeout(() => session.token && connect(), wait);
    wait = Math.min(wait * 1.7, 8000);
  };
}

/** Load the whole picture; used at the start and after a gap that is too long to fill. */
export async function refresh(): Promise<void> {
  const boot = await api<any>('/boot');
  seen = Math.max(seen, boot.seq);
  const known = new Set(state.runs.map((r) => r.id));
  const active: Run[] = boot.runs.filter((r: any) => !known.has(r.id)).map((r: any) => ({ id: r.id, conversation: r.conversation_id, text: r.text, source: r.source, agent: r.agent, status: r.status, steps: [], answer: '', error: '', models: [], sources: [], created: r.created_at, thinking: true }));
  const actions: Step[] = boot.actions.reverse().map((a: any) => ({ id: a.id, kind: 'tool', text: a.summary, tool: a.tool, level: a.level, target: a.target, status: a.status === 'waiting' ? 'approval' : a.status, actor: a.actor, started: a.started_at, ms: a.duration_ms }));
  set({ actions, boot, settings: boot.settings, estop: boot.estop, approvals: boot.approvals, grants: boot.grants, voice: boot.voice, phase: 'ready', runs: [...state.runs, ...active] });
  if (boot.conversation && !state.conversation) await openConversation(boot.conversation).catch(() => undefined);
}

export async function begin(): Promise<void> {
  session.whenLost(() => set({ phase: 'pair', connected: false }));
  if (!session.token) return set({ phase: 'pair' });
  try {
    await refresh();
    if (!socket) connect();
  } catch (problem) {
    if (problem instanceof ApiError && problem.status === 401) return set({ phase: 'pair' });
    setTimeout(() => void begin(), 1500);
  }
}

export async function pair(code: string): Promise<void> {
  const label = `${/Edg\//.test(navigator.userAgent) ? 'Edge' : /Chrome\//.test(navigator.userAgent) ? 'Chrome' : /Firefox\//.test(navigator.userAgent) ? 'Firefox' : 'Browser'} on ${navigator.platform || 'this computer'}`;
  session.set((await api<{ token: string }>('/session', { body: { code, label } })).token);
  await begin();
}

export async function openConversation(id: string): Promise<void> {
  const c = await api<any>(`/conversations/${id}`);
  const steps = new Map<string, Step[]>();
  for (const call of c.calls) steps.set(call.run_id, [...(steps.get(call.run_id) ?? []), { id: call.id, kind: 'tool', text: call.summary, tool: call.tool, level: call.level, target: call.target, status: call.status, started: call.started_at, ms: call.duration_ms }]);
  const loaded = new Map<string, Run>();
  for (const m of c.messages) {
    const key = m.run_id ?? m.id;
    if (m.role === 'user') loaded.set(key, { id: key, conversation: id, text: m.content, source: m.meta.source ?? 'text', agent: '', status: 'running', steps: steps.get(key) ?? [], answer: '', error: '', models: [], sources: [], created: m.created_at, thinking: false });
    else {
      const run = loaded.get(key);
      if (run) Object.assign(run, { answer: m.meta.status === 'done' ? m.content : '', error: m.meta.status === 'done' ? '' : m.content, status: m.meta.status ?? 'done', agent: m.meta.agent, models: m.meta.models ?? [], sources: m.meta.sources ?? [], ms: (m.created_at - run.created) * 1000 });
    }
  }
  const live = state.runs.filter((r) => r.conversation === id && (r.status === 'running' || r.status === 'queued' || !loaded.has(r.id)));
  // A request that was already running when this page opened gets the steps it has made so far.
  const asked = new Set(state.approvals.map((a) => a.call_id));
  for (const run of live) loaded.set(run.id, run.steps.length ? run : { ...run, steps: (steps.get(run.id) ?? []).map((s) => (asked.has(s.id) ? { ...s, status: 'approval' } : s)) });
  set({ conversation: id, runs: [...state.runs.filter((r) => r.conversation !== id), ...[...loaded.values()].sort((a, b) => a.created - b.created)] });
}

export async function newConversation(): Promise<void> {
  await api('/conversations/new', { method: 'POST' });
  set({ conversation: null });
}

export async function ask(text: string, agent = ''): Promise<void> {
  const answer = await api<{ run_id: string; conversation_id: string }>('/ask', { body: { text, agent, conversation_id: state.conversation } });
  set({ conversation: answer.conversation_id });
}

const merged = (base: any, patch: any): any => (patch && typeof patch === 'object' && !Array.isArray(patch) && base && typeof base === 'object' ? { ...base, ...Object.fromEntries(Object.entries(patch).map(([k, v]) => [k, merged(base[k], v)])) } : patch);

/** Shows the change at once, and takes it back if JARVIS does not accept it. */
export async function saveSettings(patch: Record<string, any>): Promise<void> {
  const before = state.settings;
  set({ settings: merged(before, patch) });
  try {
    set({ settings: await api('/settings', { method: 'PATCH', body: patch }) });
  } catch (problem) {
    set({ settings: before });
    throw problem;
  }
}

// -- hooks for pages ---------------------------------------------------------------------------------------

export function useEvents(prefixes: string[], call: (event: Event) => void) {
  const latest = useRef(call);
  latest.current = call;
  const key = prefixes.join('|');
  useEffect(() => {
    const listen = (event: Event) => {
      if (key.split('|').some((p) => event.type.startsWith(p))) latest.current(event);
    };
    listeners.add(listen);
    return () => void listeners.delete(listen);
  }, [key]);
}

/** Data of a page. Loads again when one of the named events arrives, at most a few times a second. */
export function useData<T>(path: string | null, on: string[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState('');
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const load = useCallback(async () => {
    if (!path) return;
    try {
      setData(await api<T>(path));
      setError('');
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : String(problem));
    }
  }, [path]);
  useEffect(() => {
    setData(null);
    void load();
  }, [load]);
  useEvents(on.length ? [...on, 'connected'] : ['connected'], () => {
    if (timer.current) return;
    timer.current = setTimeout(() => {
      timer.current = null;
      void load();
    }, 250);
  });
  return { data, error, reload: load, setData };
}

/** The system monitor measures only while a page that shows it is open. */
export function useMonitor() {
  useEffect(() => {
    if (++watching === 1) tell({ type: 'watch', on: true });
    return () => {
      if (--watching === 0) tell({ type: 'watch', on: false });
    };
  }, []);
}
