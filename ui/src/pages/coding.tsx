import { ChevronDown, ChevronRight, File, Folder, FolderOpen, GitBranch, Lock, Play, RefreshCw, Send, Undo2 } from 'lucide-react';
import { useEffect, useState } from 'react';
import { api, tool } from '../lib/api';
import { bytes, count, took, when } from '../lib/format';
import { ask, failed, toast, useData, useEvents, useLive } from '../lib/live';
import { Act, Button, Confirm, Dot, Empty, Field, Head, Loading, Modal, Note, Panel, Tabs, Tag, statusTone } from '../ui/kit';
import { Picker } from '../ui/picker';
import { Code, Diff, Markdown } from '../ui/text';

type M = Record<string, any>;

function Tree({ open, chosen }: { open: (path: string) => void; chosen: string }) {
  const [folders, setFolders] = useState<Record<string, M[]>>({});
  const [shown, setShown] = useState<Set<string>>(new Set(['']));
  const load = (folder: string) => api<M>(`/projects/current/files?folder=${encodeURIComponent(folder)}`).then((r) => setFolders((f) => ({ ...f, [folder]: r.entries })), failed);
  useEffect(() => void load(''), []);
  useEvents(['change.updated', 'project.indexed'], () => shown.forEach((f) => void load(f)));
  const toggle = (path: string) => {
    const next = new Set(shown);
    if (next.has(path)) next.delete(path);
    else {
      next.add(path);
      if (!folders[path]) void load(path);
    }
    setShown(next);
  };
  const rows = (folder: string, depth: number): React.ReactNode => (folders[folder] ?? []).map((e) => (
    <div key={e.path}>
      <button type="button" style={{ paddingLeft: 10 + depth * 15 }} disabled={e.protected} aria-current={chosen === e.path} title={e.protected ? 'Protected: keys and passwords are never opened' : e.path} onClick={() => (e.folder ? toggle(e.path) : open(e.path))}>
        {e.folder ? shown.has(e.path) ? <ChevronDown size={13} /> : <ChevronRight size={13} /> : <span style={{ width: 13 }} />}{e.protected ? <Lock size={14} /> : e.folder ? <Folder size={14} /> : <File size={14} />}<span className="cut">{e.name}</span>
      </button>
      {e.folder && shown.has(e.path) && rows(e.path, depth + 1)}
    </div>
  ));
  return <div className="tree" role="group" aria-label="Files of the project">{rows('', 0)}</div>;
}

function FileView({ path, line, close }: { path: string; line?: number; close: () => void }) {
  const { data, error } = useData<M>(`/projects/current/file?path=${encodeURIComponent(path)}`, ['change.updated']);
  return (
    <Panel title={<span className="mono">{path}</span>} flush actions={<>{data && <span className="small faint">{data.language}, {bytes(data.size)}{data.cut ? ', shortened' : ''}</span>}<Button small tone="bare" onClick={close}>Close</Button></>}>
      {data ? /\.md$/i.test(path) ? <div style={{ padding: 16 }}><Markdown text={data.text} /></div> : <Code text={data.text} mark={line} /> : <Loading error={error} />}
    </Panel>
  );
}

function Changes({ list, reload }: { list: M[]; reload: () => void }) {
  const [open, setOpen] = useState('');
  const act = async (id: string, change: M) => { const r = await tool(id, { change_id: change.id }); if (r.done && !r.ok) throw new Error(r.summary); reload(); };
  if (!list.length) return <Empty>No change was prepared in this project yet. Ask the coding agent below, for example "fix the failing test".</Empty>;
  return (
    <div className="stack">{list.map((c) => { const added = c.files.reduce((n: number, f: M) => n + f.added, 0), removed = c.files.reduce((n: number, f: M) => n + f.removed, 0); const shown = open === c.id || (c.status === 'proposed' && open !== `-${c.id}`); return (
      <Panel key={c.id} flush title={<span className="row"><Dot tone={statusTone(c.status)} /><span className="cut">{c.title}</span></span>} actions={<><span className="small nowrap"><span className="good">+{added}</span> <span className="bad">-{removed}</span></span><Tag tone={c.status === 'applied' ? 'good' : c.status === 'proposed' ? 'warn' : ''}>{c.status}</Tag><Button small tone="bare" onClick={() => setOpen(shown ? `-${c.id}` : c.id)}>{shown ? 'Hide' : 'Show'}</Button></>}>
        {shown && <div className="stack" style={{ padding: 14 }}>
          <p className="soft">{c.explanation}</p>
          {c.files.map((f: M) => <div key={f.path}><Diff text={f.diff} height={360} /></div>)}
          <div className="row wrap">{(c.status === 'proposed' || c.status === 'reverted') && <Act tone="main" run={() => act('change_apply', c)}>Apply to the files</Act>}{c.status === 'proposed' && <Act run={async () => { await api(`/changes/${c.id}/reject`, { method: 'POST' }); reload(); }}>Reject</Act>}{c.status === 'applied' && <Act run={() => act('change_revert', c)}><Undo2 size={14} />Undo</Act>}<span className="small faint">{c.status === 'applied' ? (c.test_run_id ? 'Tests ran after this change.' : 'Not tested since it was applied.') : ''} {when(c.applied_at ?? c.created_at)}</span></div>
        </div>}
      </Panel>); })}</div>
  );
}

function Tests({ list, units, reload }: { list: M[]; units: M[]; reload: () => void }) {
  const [shown, setShown] = useState<M | null>(null);
  const running = useLive((s) => s.actions.findLast((a) => a.status === 'running' && a.output !== undefined && /tests|build|style/i.test(a.text)));
  const run = async (task: string, folder = '') => { const r = await tool('project_test', { task, folder }, 60); if (r.done && !r.ok && !r.data.status) throw new Error(r.summary); if (r.done) toast(r.summary, r.ok ? 'good' : 'warn'); else toast('Still running. The result appears here.', 'info'); reload(); };
  return (
    <div className="stack">
      <div className="row wrap">{units.filter((u) => u.test.length).map((u) => <Act key={u.folder} tone="main" run={() => run('test', u.folder)}><Play size={14} />Run tests{u.folder ? ` of ${u.folder}` : ''}</Act>)}{units.filter((u) => u.build.length).slice(0, 2).map((u) => <Act key={`b${u.folder}`} run={() => run('build', u.folder)}>Build{u.folder ? ` ${u.folder}` : ''}</Act>)}{units.filter((u) => u.lint.length).slice(0, 2).map((u) => <Act key={`l${u.folder}`} run={() => run('lint', u.folder)}>Check style</Act>)}{!units.some((u) => u.test.length) && <Note>No test command was found in this project. Ask the coding agent to add tests.</Note>}</div>
      {running && <pre className="out" style={{ maxHeight: 340 }}>{running.output!.slice(-6000)}</pre>}
      {list.length > 0 && <Panel flush><table><thead><tr><th>Result</th><th>Command</th><th className="right">Passed</th><th className="right">Failed</th><th className="right">Took</th><th className="right">When</th></tr></thead><tbody>{list.map((t) => <tr key={t.id} className="press" onClick={() => void api<M>(`/tests/${t.id}`).then(setShown, failed)}><td><span className="row"><Dot tone={statusTone(t.status)} />{t.status}</span></td><td className="mono small break">{t.command}</td><td className="right">{t.passed}</td><td className={`right ${t.failed ? 'bad' : 'faint'}`}>{t.failed}</td><td className="right faint">{took(t.duration_ms)}</td><td className="right faint nowrap">{when(t.started_at)}</td></tr>)}</tbody></table></Panel>}
      {shown && <Modal broad title={`Output, ${shown.status}`} onClose={() => setShown(null)}><pre className="out" style={{ maxHeight: '65vh' }}>{shown.output || 'The command printed nothing.'}</pre></Modal>}
    </div>
  );
}

function Git({ state, reload }: { state: M | null; reload: () => void }) {
  const [message, setMessage] = useState(''), [log, setLog] = useState(''), [review, setReview] = useState('');
  const { data } = useData<M>(state?.files.length ? '/projects/current/diff' : null, ['change.updated', 'tool.finished']);
  useEffect(() => { if (state) tool('git_info', { what: 'log', limit: 12 }).then((r) => setLog(r.ok ? r.content : ''), () => undefined); }, [state]);
  if (!state) return <Empty>This folder is not a Git repository, or Git is not installed.</Empty>;
  const commit = async () => { const r = await tool('git_commit', { message }, 60); if (r.done && !r.ok) throw new Error(r.summary); setMessage(''); toast(r.summary || 'Committing', 'good'); reload(); };
  return (
    <div className="grid">
      <Panel className="w4" title={<span className="row"><GitBranch size={15} />{state.branch}</span>} actions={<span className="small faint">{state.ahead ? `${state.ahead} ahead ` : ''}{state.behind ? `${state.behind} behind` : ''}</span>}>
        <div className="stack">{state.files.length ? <><ul className="small stack tight" style={{ paddingLeft: 0, listStyle: 'none' }}>{state.files.slice(0, 40).map((f: M) => <li key={f.path} className="row"><Tag tone={f.state === 'new' || f.state === 'added' ? 'good' : f.state === 'deleted' || f.state === 'conflict' ? 'bad' : 'warn'}>{f.state}</Tag><span className="mono cut">{f.path}</span></li>)}</ul><Field label="Message"><textarea rows={2} value={message} onChange={(e) => setMessage(e.target.value)} /></Field><div className="row wrap"><Act tone="main" disabled={message.trim().length < 3} run={commit}>Commit {count(state.files.length, 'file')}</Act><Act run={async () => { const r = await tool('code_review', { target: 'changes' }); setReview(r.content.split('\n\nDiff')[0]); }}>Find suspicious places</Act></div></> : <p className="soft">Everything is committed.</p>}{review && <pre className="out">{review}</pre>}</div>
      </Panel>
      <div className="w8 stack">{state.files.length > 0 && <Panel title="Changes since the last commit" flush>{data ? <Diff text={data.diff} /> : <Loading />}</Panel>}<Panel title="Last commits"><pre className="out" style={{ margin: 0 }}>{log || 'None.'}</pre></Panel></div>
    </div>
  );
}

function OpenProject({ close }: { close?: () => void }) {
  const { data, reload } = useData<M>('/projects', ['project.']);
  const [name, setName] = useState(''), [pick, setPick] = useState(false), [drop, setDrop] = useState<M | null>(null);
  const roots = useLive((s) => s.settings.files?.roots ?? []);
  const open = async (project: string) => { const r = await tool('project_open', { project }, 60); if (r.done && !r.ok) throw new Error(r.summary); close?.(); };
  return (
    <div className="stack">
      {!roots.length && <Note tone="warn">JARVIS may not read any folder yet. Allow the folder with your projects first. <a href="#/settings/files">Choose folders</a></Note>}
      <form className="row" onSubmit={(e) => (e.preventDefault(), name.trim() && void open(name.trim()).catch(failed))}><input value={name} onChange={(e) => setName(e.target.value)} placeholder="Name, path, or a language such as Java" aria-label="Project" /><button className="btn main" disabled={!name.trim()}>Open</button><Button onClick={() => setPick(true)}><FolderOpen size={15} />Browse</Button></form>
      {data?.projects.length ? <div className="list">{data.projects.map((p: M) => <div key={p.id} className="row"><Dot tone={p.active ? 'live' : ''} /><span className="grow" style={{ minWidth: 0 }}><span className="strong">{p.name}</span> <span className="small soft">{p.profile.stack?.slice(0, 5).join(', ')}</span><span className="mono small faint cut" style={{ display: 'block' }}>{p.available ? p.path : `${p.path} (not reachable or no longer allowed)`}</span></span><Act small disabled={!p.available} run={() => open(p.path)}>Open</Act><Button small tone="bare" onClick={() => setDrop(p)}>Forget</Button></div>)}</div> : null}
      {pick && <Picker close={() => setPick(false)} choose={async (path) => { await open(path); setPick(false); }} action="Open this folder" />}
      {drop && <Confirm title={`Forget ${drop.name}?`} text="JARVIS deletes its index, its prepared changes and its test records of this project. Your files stay as they are." action="Forget it" onClose={() => setDrop(null)} run={() => api(`/projects/${drop.id}`, { method: 'DELETE' }).then(reload)} />}
    </div>
  );
}

export function Coding() {
  const { data, error, reload } = useData<M>('/projects/current', ['project.', 'change.', 'tests.finished', 'tool.finished']);
  const [tab, setTab] = useState<'changes' | 'tests' | 'git' | 'about'>('changes');
  const [file, setFile] = useState(''), [other, setOther] = useState(false), [query, setQuery] = useState(''), [hits, setHits] = useState<M[] | null>(null), [line, setLine] = useState(0), [task, setTask] = useState('');
  if (!data) return error ? <><Head title="Coding Lab" text="Open a project. JARVIS reads it, prepares changes you approve, runs its tests and works with Git." /><Panel className="w8" title="Open a project"><OpenProject /></Panel></> : <Loading />;
  const search = async () => { const r = await tool('code_search', { query }); setHits([...r.data.symbols.map((s: M) => ({ path: s.path, line: s.line, text: `${s.kind} ${s.name}` })), ...r.data.hits]); };
  const send = async (words: string) => { await ask(words, 'coding'); setTask(''); location.hash = '#/command'; };
  return (
    <>
      <Head title={data.project.name} text={<span className="mono small">{data.project.path}</span>}>
        <span className="row wrap tight">{data.profile.stack.slice(0, 6).map((s: string) => <Tag key={s}>{s}</Tag>)}</span>
        <Act small tone="bare" run={async () => reload()}><RefreshCw size={14} />Refresh</Act><Button small onClick={() => setOther(true)}>Other project</Button>
      </Head>
      <div className="lab">
        <div className="stack">
          <Panel flush><form style={{ padding: 8, borderBottom: '1px solid var(--line)' }} onSubmit={(e) => (e.preventDefault(), query.trim().length > 1 && void search().catch(failed))}><input value={query} onChange={(e) => (setQuery(e.target.value), e.target.value || setHits(null))} placeholder="Search code, press Enter" aria-label="Search code" /></form>
            {hits ? <div className="tree">{hits.length ? hits.map((h, i) => <button key={i} type="button" onClick={() => (setLine(h.line), setFile(h.path))} title={h.text}><span style={{ minWidth: 0 }}><span className="cut" style={{ display: 'block' }}>{h.path.split('/').pop()}:{h.line}</span><span className="mono small faint cut" style={{ display: 'block' }}>{h.text}</span></span></button>) : <p className="soft small" style={{ padding: 12 }}>Nothing found.</p>}</div> : <Tree open={(p) => (setLine(0), setFile(p))} chosen={file} />}</Panel>
        </div>
        <div style={{ minWidth: 0 }}>
          <form className="row" style={{ marginBottom: 12 }} onSubmit={(e) => (e.preventDefault(), task.trim() && void send(task.trim()).catch(failed))}><input value={task} onChange={(e) => setTask(e.target.value)} placeholder="Ask the coding agent, such as: find out why the discount test fails and fix it" aria-label="Task for the coding agent" /><button className="btn main" disabled={!task.trim()}><Send size={15} />Ask</button></form>
          {file && <div style={{ marginBottom: 14 }}><FileView path={file} line={line || undefined} close={() => setFile('')} /></div>}
          <Tabs value={tab} onChange={setTab} options={[['changes', `Changes (${data.changes.length})`], ['tests', 'Tests'], ['git', `Git${data.git?.files.length ? ` (${data.git.files.length})` : ''}`], ['about', 'About']]} />
          {tab === 'changes' && <Changes list={data.changes} reload={reload} />}
          {tab === 'tests' && <Tests list={data.tests} units={data.profile.units} reload={reload} />}
          {tab === 'git' && <Git state={data.git} reload={reload} />}
          {tab === 'about' && <Panel><pre className="out" style={{ margin: 0, maxHeight: 560 }}>{data.text}</pre></Panel>}
        </div>
      </div>
      {other && <Modal title="Open a project" onClose={() => setOther(false)} broad><OpenProject close={() => (setOther(false), setFile(''), setHits(null))} /></Modal>}
    </>
  );
}
