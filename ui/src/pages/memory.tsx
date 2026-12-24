import { Archive, Download, FolderPlus, Lock, Pencil, Pin, PinOff, Plus, RefreshCw, RotateCcw, Trash2, Upload } from 'lucide-react';
import { useRef, useState } from 'react';
import { api, download } from '../lib/api';
import { bytes, count, when } from '../lib/format';
import { failed, saveSettings, toast, useData, useLive } from '../lib/live';
import { Act, Button, Check, Confirm, Edited, Empty, Field, Head, Loading, Modal, Panel, Tabs, Tag } from '../ui/kit';
import { Picker } from '../ui/picker';

type M = Record<string, any>;
const KINDS: [string, string][] = [['preference', 'Preferences'], ['instruction', 'Instructions'], ['fact', 'About you'], ['architecture', 'Projects'], ['knowledge', 'Project knowledge'], ['summary', 'Conversations'], ['working', 'Working memory']];

function Entry({ m, close, saved }: { m: M | null; close: () => void; saved: () => void }) {
  const [v, setV] = useState<M>(m ?? { kind: 'preference', content: '', tags: [], pinned: false, sensitive: false });
  const save = async () => { const body = { kind: v.kind, content: v.content, title: v.title ?? '', tags: v.tags, pinned: v.pinned, sensitive: v.sensitive }; await (m ? api(`/memories/${m.id}`, { method: 'PATCH', body }) : api('/memories', { body })); saved(); close(); };
  return (
    <Modal title={m ? 'Change what JARVIS remembers' : 'Remember something'} onClose={close} footer={<><Button onClick={close}>Cancel</Button><Act tone="main" disabled={!v.content.trim()} run={save}>Save</Act></>}>
      <div className="stack"><Field label="What" hint="One clear sentence works best. Passwords and keys are refused."><textarea rows={4} value={v.content} onChange={(e) => setV({ ...v, content: e.target.value })} autoFocus /></Field>
        <div className="pair"><Field label="Kind"><select value={v.kind} onChange={(e) => setV({ ...v, kind: e.target.value })}>{KINDS.map(([id, name]) => <option key={id} value={id}>{name}</option>)}</select></Field><Field label="Tags" hint="Separated by commas"><input value={v.tags.join(', ')} onChange={(e) => setV({ ...v, tags: e.target.value.split(',').map((t) => t.trimStart()) })} /></Field></div>
        <Check checked={Boolean(v.pinned)} onChange={(on) => setV({ ...v, pinned: on })} hint="JARVIS keeps it in mind for every request.">Always use it</Check>
        <Check checked={Boolean(v.sensitive)} onChange={(on) => setV({ ...v, sensitive: on })} hint="It is not sent to a cloud model without asking you.">Private</Check></div>
    </Modal>
  );
}

function Notes({ data, reload }: { data: M; reload: () => void }) {
  const [pick, setPick] = useState(false);
  return (
    <Panel title="Your notes and documents" flush actions={<Button small onClick={() => setPick(true)}><FolderPlus size={14} />Add a folder</Button>}>
      {data.folders.length ? <div className="list">{data.folders.map((f: M) => <div key={f.id} className="row"><span className="grow" style={{ minWidth: 0 }}><span className="strong">{f.label}</span><span className="mono small faint cut" style={{ display: 'block' }}>{f.path}</span><span className="small soft">{count(f.files, 'document')}, read {when(f.indexed_at)}</span></span><Act small run={() => api(`/documents/${f.id}/index`, { method: 'POST' }).then(reload)}><RefreshCw size={14} />Read again</Act><Act small icon tone="bare" aria-label="Remove from the index" run={() => api(`/documents/${f.id}`, { method: 'DELETE' }).then(reload)}><Trash2 size={14} /></Act></div>)}</div> : <Empty>Add a folder with notes, PDFs or Word files. JARVIS can then find what is in them. The text stays on this computer.</Empty>}
      {pick && <Picker close={() => setPick(false)} action="Read this folder" choose={async (path) => { const r = await api<M>('/documents', { body: { name: path } }); toast(`${count(r.files, 'document')} can be searched now`, 'good'); setPick(false); reload(); }} />}
    </Panel>
  );
}

function Safety({ data, reload }: { data: M; reload: () => void }) {
  const [restore, setRestore] = useState(''), [drop, setDrop] = useState('');
  const file = useRef<HTMLInputElement>(null);
  const keep = useLive((s) => s.settings.retention ?? {}), memory = useLive((s) => s.settings.memory ?? {});
  const change = (patch: M) => void saveSettings(patch).catch(failed);
  const load = async (list: FileList | null) => { if (!list?.[0]) return; try { const r = await api<{ added: number }>('/memories/import', { body: JSON.parse(await list[0].text()) }); toast(`${count(r.added, 'memory', 'memories')} added`, 'good'); reload(); } catch (problem) { failed(problem instanceof SyntaxError ? new Error('This file is not an export of JARVIS.') : problem); } };
  return (
    <div className="grid">
      <Panel className="w6" title="Backups" flush actions={<Act small run={() => api('/backups', { method: 'POST' }).then(reload)} done="Backup saved"><Archive size={14} />Back up now</Act>}>{data.backups.length ? <div className="list">{data.backups.map((b: M) => <div key={b.name} className="row"><span className="grow">{when(b.created_at)}<span className="small faint">, {bytes(b.size)}</span></span><Act small run={() => download(`/backups/${b.name}`, b.name)}><Download size={14} />Save as</Act><Button small onClick={() => setRestore(b.name)}><RotateCcw size={14} />Restore</Button><Button small icon tone="bare" aria-label="Delete this backup" onClick={() => setDrop(b.name)}><Trash2 size={14} /></Button></div>)}</div> : <Empty>No backup yet. One contains memory, conversations, settings and logs, but no API keys.</Empty>}</Panel>
      <Panel className="w6" title="Take it with you"><div className="stack"><p className="soft small">Everything JARVIS remembers, as a readable file.</p><div className="row"><Act run={() => download('/memories/export', 'jarvis-memory.json')}><Download size={15} />Export</Act><Button onClick={() => file.current?.click()}><Upload size={15} />Import</Button><input ref={file} type="file" accept="application/json" hidden onChange={(e) => (void load(e.target.files), (e.target.value = ''))} /></div></div></Panel>
      <Panel className="w12" title="How long things are kept"><div className="pair">
        <Field label="Conversations, in days" hint="0 keeps them forever."><Edited type="number" min={0} value={keep.conversations_days} onSave={(v) => change({ retention: { conversations_days: Number(v) } })} /></Field><Field label="Activity logs, in days" hint="0 keeps them forever."><Edited type="number" min={0} value={keep.audit_days} onSave={(v) => change({ retention: { audit_days: Number(v) } })} /></Field><Field label="Measurements, in days"><Edited type="number" min={1} value={keep.metrics_days} onSave={(v) => change({ retention: { metrics_days: Number(v) } })} /></Field><Field label="Working memory, in hours"><Edited type="number" min={1} value={memory.working_ttl_hours} onSave={(v) => change({ memory: { working_ttl_hours: Number(v) } })} /></Field>
        <div className="stack"><Check checked={memory.enabled} onChange={(on) => change({ memory: { enabled: on } })}>Use memory in requests</Check><Check checked={memory.auto_summarize} onChange={(on) => change({ memory: { auto_summarize: on } })}>Summarize long conversations</Check></div>
      </div></Panel>
      {restore && <Confirm title="Restore this backup?" text="Memory, conversations, settings and logs go back to that moment. The present state is backed up first, so this can be undone." action="Restore" onClose={() => setRestore('')} run={async () => { await api(`/backups/${restore}/restore`, { method: 'POST' }); location.reload(); }} />}
      {drop && <Confirm title="Delete this backup?" text={drop} action="Delete it" onClose={() => setDrop('')} run={() => api(`/backups/${drop}`, { method: 'DELETE' }).then(reload)} />}
    </div>
  );
}

export function Memory() {
  const [tab, setTab] = useState('memory'), [kind, setKind] = useState(''), [query, setQuery] = useState('');
  const { data, error, reload } = useData<M>(`/memories?kind=${kind}&query=${encodeURIComponent(query)}`, ['memory.', 'documents.']);
  const [edit, setEdit] = useState<M | null | undefined>(undefined), [clear, setClear] = useState('');
  if (!data) return error ? <Loading error={error} retry={reload} /> : <Loading />;
  const total = Object.values(data.counts as Record<string, number>).reduce((a, b) => a + b, 0);
  return (
    <>
      <Head title="Memory" text="What JARVIS knows about you and your work. Everything is on this computer, and you can change or delete all of it."><Button tone="main" onClick={() => setEdit(null)}><Plus size={15} />Remember something</Button></Head>
      <Tabs value={tab} onChange={setTab} options={[['memory', `Memories (${total})`], ['notes', 'Notes and documents'], ['safety', 'Backup and retention']]} />
      {tab === 'memory' && <>
        <div className="row wrap" style={{ marginBottom: 12 }}><input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search by words or meaning" aria-label="Search" style={{ maxWidth: 330 }} /><select value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Kind" style={{ width: 'auto' }}><option value="">All kinds</option>{KINDS.map(([id, name]) => <option key={id} value={id}>{name} ({data.counts[id] ?? 0})</option>)}</select>{kind && (data.counts[kind] ?? 0) > 0 && <Button small tone="bare" onClick={() => setClear(kind)}>Delete all {KINDS.find((k) => k[0] === kind)?.[1].toLowerCase()}</Button>}</div>
        <Panel flush>{data.memories.length ? <div className="list">{data.memories.map((m: M) => <div key={m.id} className="row top"><div className="grow break"><div>{m.content}</div><div className="row wrap small faint" style={{ marginTop: 3 }}><Tag>{KINDS.find((k) => k[0] === m.kind)?.[1]}</Tag>{m.pinned ? <Tag tone="live">always used</Tag> : null}{m.sensitive ? <Tag tone="warn"><Lock size={11} />private</Tag> : null}{m.tags.map((t: string) => <Tag key={t}>{t}</Tag>)}<span>{m.source === 'owner' ? 'from you' : `from ${m.source.replace('agent:', '')}`}, {when(m.updated_at)}</span>{m.use_count ? <span>used {count(m.use_count, 'time')}</span> : null}</div></div>
          <div className="row tight"><Act small icon tone="bare" aria-label={m.pinned ? 'Do not always use it' : 'Always use it'} title={m.pinned ? 'Do not always use it' : 'Always use it'} run={() => api(`/memories/${m.id}`, { method: 'PATCH', body: { pinned: !m.pinned } }).then(reload)}>{m.pinned ? <PinOff size={14} /> : <Pin size={14} />}</Act><Button small icon tone="bare" aria-label="Change" onClick={() => setEdit(m)}><Pencil size={14} /></Button><Act small icon tone="bare" aria-label="Forget" run={() => api(`/memories/${m.id}`, { method: 'DELETE' }).then(reload)} done="Forgotten"><Trash2 size={14} /></Act></div></div>)}</div> : <Empty>{query || kind ? 'Nothing fits.' : 'Nothing yet. Say "Remember that I like short answers".'}</Empty>}</Panel></>}
      {tab === 'notes' && <Notes data={data} reload={reload} />}{tab === 'safety' && <Safety data={data} reload={reload} />}
      {edit !== undefined && <Entry m={edit} close={() => setEdit(undefined)} saved={reload} />}
      {clear && <Confirm title={`Delete all ${KINDS.find((k) => k[0] === clear)?.[1].toLowerCase()}?`} text={`${count(data.counts[clear], 'memory', 'memories')} will be deleted. Make a backup first if you are not sure.`} action="Delete them" onClose={() => setClear('')} run={() => api(`/memories?kind=${clear}`, { method: 'DELETE' }).then(reload)} />}
    </>
  );
}
