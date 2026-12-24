import { ArrowDown, ArrowUp, CheckCircle2, Download, ExternalLink, FlaskConical, KeyRound, Pencil, Plus, RefreshCw, Replace, Trash2, X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { api } from '../lib/api';
import { bytes, count, took, when, words } from '../lib/format';
import { failed, saveSettings, toast, useData, useLive } from '../lib/live';
import { Act, Button, Check, Choice, Confirm, Dot, Edited, Empty, Field, Head, Loading, Meter, Modal, Note, Panel, Tabs, Tag } from '../ui/kit';
import { Out } from '../ui/text';

type M = Record<string, any>;
const ROLES: [string, string][] = [['chat', 'Conversation'], ['router', 'Fast routing'], ['coding', 'Coding'], ['security', 'Security'], ['reasoning', 'Reasoning'], ['vision', 'Vision'], ['embedding', 'Memory search']];
const roleName = (id: string) => ROLES.find((r) => r[0] === id)?.[1] ?? words(id);
const TIERS: Record<string, string> = { free: 'free allowance', trial: 'trial credit', paid: 'paid', local: 'this computer' };

export const modelTone = (m: M) => (m.state === 'ready' ? 'good' : m.state === 'unavailable' ? 'warn' : '');

function State({ m }: { m: M }) {
  return <span className="row"><Dot tone={modelTone(m)} /><span className={m.state === 'ready' ? '' : 'soft'}>{m.state === 'ready' ? 'Ready' : m.why}</span></span>;
}

function Used({ m }: { m: M }) {
  const quota = m.official_quota, used = quota?.used ?? m.used_today.requests ?? 0, limit = quota?.limit ?? m.own_limit;
  return (
    <div style={{ minWidth: 130 }}>
      <div className="small">{limit ? `${used} of ${limit} requests` : count(m.used_today.requests ?? 0, 'request')}</div>
      {limit ? <Meter value={(used / limit) * 100} tone={used / limit > 0.9 ? 'bad' : used / limit > 0.7 ? 'warn' : ''} /> : null}
      <div className="small faint">{quota ? `reported by ${quota.source ?? 'the provider'}` : limit ? 'your own limit, counted here' : 'today'}{limit && m.resets_at ? `, resets ${when(m.resets_at)}` : ''}</div>
    </div>
  );
}

function EditModel({ m, close, saved }: { m: M; close: () => void; saved: () => void }) {
  const [v, setV] = useState<M>({ ...m });
  const set = (k: string, value: unknown) => setV((x) => ({ ...x, [k]: value }));
  const number = (k: string, label: string, hint: string, empty = false) => <Field label={label} hint={hint}><input type="number" value={v[k] ?? ''} step="any" onChange={(e) => set(k, e.target.value === '' ? (empty ? null : v[k]) : Number(e.target.value))} /></Field>;
  const save = async () => {
    const keys = ['label', 'enabled', 'roles', 'priority', 'context_budget', 'max_output', 'temperature', 'timeout_s', 'tools', 'vision', 'streaming', 'thinking', 'daily_request_limit', 'daily_token_limit'];
    const patch = Object.fromEntries(keys.filter((k) => JSON.stringify(v[k]) !== JSON.stringify(m[k])).map((k) => [k, v[k]]));
    if (Object.keys(patch).length) await api('/models/update', { body: { id: m.id, patch } });
    saved();
    close();
  };
  return (
    <Modal title={m.label || m.model} onClose={close} broad footer={<><Button onClick={close}>Cancel</Button><Act tone="main" run={save}>Save</Act></>}>
      <div className="stack">
        <p className="soft small mono">{m.id}</p>
        <div className="pair">
          <Field label="Name shown in the panel"><input value={v.label} onChange={(e) => set('label', e.target.value)} /></Field>
          {number('priority', 'Priority', 'Lower numbers are tried first.')}
          {number('timeout_s', 'Time limit in seconds', 'After this the next model takes over.')}
          {number('context_budget', 'Context budget in tokens', 'How much JARVIS sends at most. Local models get slower and need more memory with more.')}
          {number('max_output', 'Longest answer in tokens', '')}
          {number('temperature', 'Temperature', 'Empty uses the default of the model.', true)}
          {number('daily_request_limit', 'Your limit of requests per day', 'JARVIS stops before it, so a free allowance is not exceeded. Empty means no limit.', true)}
          {number('daily_token_limit', 'Your limit of tokens per day', 'Empty means no limit.', true)}
          <Field label="Tools" hint="JSON works with models that have no tool calls of their own."><select value={v.tools} onChange={(e) => set('tools', e.target.value)}><option value="native">Built into the model</option><option value="json">Through JSON text</option><option value="none">None, answers only</option></select></Field>
          <Field label="Thinking before the answer" hint="Better on hard questions, slower on easy ones."><select value={v.thinking} onChange={(e) => set('thinking', e.target.value)}><option value="auto">Model decides</option><option value="on">On</option><option value="off">Off</option></select></Field>
        </div>
        <Field label="Used for"><span className="row wrap" style={{ gap: '8px 18px' }}>{ROLES.map(([id, name]) => <Check key={id} checked={v.roles.includes(id)} onChange={(on) => set('roles', on ? [...v.roles, id] : v.roles.filter((r: string) => r !== id))}>{name}</Check>)}</span></Field>
        <span className="row wrap" style={{ gap: '8px 18px' }}><Check checked={v.enabled} onChange={(on) => set('enabled', on)}>Switched on</Check><Check checked={v.vision} onChange={(on) => set('vision', on)}>Can see pictures</Check><Check checked={v.streaming} onChange={(on) => set('streaming', on)}>Shows the answer while writing</Check></span>
      </div>
    </Modal>
  );
}

function ReplaceModel({ m, close, saved }: { m: M; close: () => void; saved: () => void }) {
  const [name, setName] = useState('');
  const { data, error } = useData<M[]>(`/providers/${m.provider}/models`);
  const shown = (data ?? []).filter((x) => x.id.toLowerCase().includes(name.toLowerCase())).slice(0, 40);
  const run = async (model: string) => { await api('/models/replace', { body: { id: m.id, model } }); toast(`${model} took the place of ${m.model}`, 'good'); saved(); close(); };
  return (
    <Modal title={`Replace ${m.label || m.model}`} onClose={close}>
      <div className="stack"><p className="soft">The new model keeps the place, the roles and the limits of the old one.</p>
        <form className="row" onSubmit={(e) => (e.preventDefault(), name.trim() && void run(name.trim()).catch(failed))}><input value={name} onChange={(e) => setName(e.target.value)} placeholder="Model name" aria-label="Model name" autoFocus /><button className="btn main" disabled={!name.trim()}>Use it</button></form>
        {error && <Note tone="warn">The list of the provider could not be loaded: {error} You can type the name.</Note>}
        <div className="list" style={{ maxHeight: 300, overflowY: 'auto' }}>{shown.map((x) => <button key={x.id} type="button" onClick={() => void run(x.id).catch(failed)}><span className="row"><span className="grow mono small cut">{x.id}</span>{x.free && <Tag tone="good">free</Tag>}{x.context ? <span className="small faint">{Math.round(x.context / 1000)}K context</span> : null}</span></button>)}</div>
      </div>
    </Modal>
  );
}

function ModelsTab({ data, reload }: { data: M; reload: () => void }) {
  const [edit, setEdit] = useState<M | null>(null), [swap, setSwap] = useState<M | null>(null), [drop, setDrop] = useState<M | null>(null);
  const [tests, setTests] = useState<Record<string, M>>({});
  const test = async (m: M) => { setTests((t) => ({ ...t, [m.id]: { busy: true } })); const r = await api<M>('/models/test', { body: { id: m.id } }); setTests((t) => ({ ...t, [m.id]: r })); reload(); };
  if (!data.models.length) return <Empty>No model is set up. Add a provider, or download a local model with Ollama.</Empty>;
  return (
    <Panel flush>
      <div className="scrollx"><table>
        <thead><tr><th>Model</th><th>State</th><th>Used for</th><th>Used today</th><th className="right">Priority</th><th /></tr></thead>
        <tbody>{[...data.models].sort((a, b) => a.priority - b.priority).map((m: M) => { const t = tests[m.id]; return (
          <tr key={m.id}>
            <td><div className="strong">{m.label || m.model}</div><div className="small faint">{m.provider_name}, {m.locality === 'local' ? 'runs on this computer' : `cloud, ${TIERS[m.tier]}`}</div></td>
            <td style={{ maxWidth: 260 }}><State m={m} />{!m.usable && m.enabled && <Act small tone="bare" run={async () => { await api('/models/reset', { body: { id: m.id } }); reload(); }}>Try again now</Act>}{t && !t.busy && <div className={`small ${t.ok ? 'good' : 'bad'}`}>{t.ok ? `Works: first word after ${took(t.ttft_ms)}${t.tokens_per_s ? `, ${Math.round(t.tokens_per_s)} tokens/s` : ''}${t.tools === false ? ', but it did not use the tool. Set tools to JSON.' : t.tools ? ', tools work' : ''}` : t.error}</div>}</td>
            <td><span className="row wrap tight">{m.roles.map((r: string) => <Tag key={r}>{roleName(r)}</Tag>)}</span></td>
            <td><Used m={m} /></td>
            <td className="right">{m.priority}</td>
            <td><div className="row tight" style={{ justifyContent: 'flex-end' }}><Act small run={() => test(m)} title="Sends one small real request"><FlaskConical size={14} />Test</Act><Button small icon aria-label={`Edit ${m.label}`} title="Edit" onClick={() => setEdit(m)}><Pencil size={14} /></Button><Button small icon aria-label={`Replace ${m.label}`} title="Replace with another model" onClick={() => setSwap(m)}><Replace size={14} /></Button><Button small icon aria-label={`Remove ${m.label}`} title="Remove" onClick={() => setDrop(m)}><Trash2 size={14} /></Button></div></td>
          </tr>); })}</tbody>
      </table></div>
      {edit && <EditModel m={edit} close={() => setEdit(null)} saved={reload} />}{swap && <ReplaceModel m={swap} close={() => setSwap(null)} saved={reload} />}
      {drop && <Confirm title={`Remove ${drop.label || drop.model}?`} text="It is taken out of JARVIS. A downloaded local model stays in Ollama." action="Remove it" onClose={() => setDrop(null)} run={async () => { await api('/models/remove', { body: { id: drop.id } }); reload(); }} />}
    </Panel>
  );
}

function AddProvider({ close, saved }: { close: () => void; saved: () => void }) {
  const { data } = useData<M>('/models/catalog');
  const [preset, setPreset] = useState<M | null>(null);
  const [key, setKey] = useState(''), [name, setName] = useState(''), [url, setUrl] = useState('');
  const add = async () => { await api('/providers', { body: { preset: preset!.preset, key, name, base_url: url } }); toast(`${name || preset!.name} was added`, 'good'); saved(); close(); };
  if (!preset) return (
    <Modal title="Add a provider" onClose={close} broad>
      <div className="stack"><p className="soft">{data?.notice}</p><div className="list">{data?.presets.map((p: M) => <button key={p.preset} type="button" onClick={() => setPreset(p)}><span className="row"><span className="strong grow">{p.name}</span><Tag tone={p.tier === 'free' || p.tier === 'local' ? 'good' : ''}>{TIERS[p.tier]}</Tag></span>{p.free_note && <span className="small soft" style={{ display: 'block' }}>{p.free_note}</span>}</button>)}</div>{data && <p className="small faint">These notes were checked on {data.checked}.</p>}</div>
    </Modal>
  );
  return (
    <Modal title={`Add ${preset.name}`} onClose={close} footer={<><Button onClick={() => setPreset(null)}>Back</Button><Act tone="main" run={add} disabled={(preset.needs_key !== false && !key.trim()) || (preset.custom && !url.trim())}>Add</Act></>}>
      <div className="stack">
        {preset.free_note && <Note>{preset.free_note}</Note>}
        {preset.key_url && <p>Get a key at <Out href={preset.key_url}>{preset.key_url.replace('https://', '')}</Out> <ExternalLink size={13} style={{ verticalAlign: -2 }} /></p>}
        {preset.needs_key !== false && <Field label="API key" hint={<>It goes into the credential store of this computer. It is never shown again, written to a log or put into a backup.</>}><input type="password" value={key} onChange={(e) => setKey(e.target.value)} autoComplete="off" autoFocus /></Field>}
        {(preset.custom || preset.tier === 'local') && <Field label="Address of the API" hint={preset.base_url ? `Empty uses ${preset.base_url}` : 'Such as https://api.example.com/v1'}><input value={url} onChange={(e) => setUrl(e.target.value)} /></Field>}
        <Field label="Name" hint="Only if you want another one."><input value={name} onChange={(e) => setName(e.target.value)} placeholder={preset.name} /></Field>
        {preset.suggested?.length > 0 && <p className="small soft">Starts with: {preset.suggested.map((s: M) => s.label || s.model).join(', ')}. You can change them at any time.</p>}
      </div>
    </Modal>
  );
}

function AddModel({ provider, close, saved }: { provider: M; close: () => void; saved: () => void }) {
  const { data, error } = useData<M[]>(`/providers/${provider.id}/models`);
  const [query, setQuery] = useState('');
  const add = async (model: string, x: M = {}) => { await api('/models', { body: { provider: provider.id, model, fields: { label: x.label || model, roles: ['chat', 'coding', 'reasoning', ...(x.vision ? ['vision'] : [])], vision: Boolean(x.vision), ...(x.context ? { context_budget: Math.min(x.context, 60000) } : {}) } } }); toast(`${model} was added`, 'good'); saved(); close(); };
  return (
    <Modal title={`Add a model of ${provider.name}`} onClose={close}>
      <div className="stack"><form className="row" onSubmit={(e) => (e.preventDefault(), query.trim() && void add(query.trim()).catch(failed))}><input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search, or type the exact name" aria-label="Model name" autoFocus /><button className="btn" disabled={!query.trim()}>Add by name</button></form>
        {error && <Note tone="warn">{error}</Note>}{!data && !error && <p className="soft">Asking the provider for its list…</p>}
        <div className="list" style={{ maxHeight: 340, overflowY: 'auto' }}>{(data ?? []).filter((x) => `${x.id} ${x.label}`.toLowerCase().includes(query.toLowerCase())).slice(0, 80).map((x) => <button key={x.id} type="button" disabled={x.added} onClick={() => void add(x.id, x).catch(failed)}><span className="row"><span className="grow cut">{x.label || x.id}<span className="small faint mono"> {x.label && x.label !== x.id ? x.id : ''}</span></span>{x.added && <Tag>set up</Tag>}{x.free && <Tag tone="good">free</Tag>}{x.vision && <Tag>sees</Tag>}{x.context ? <span className="small faint">{Math.round(x.context / 1000)}K</span> : null}</span></button>)}</div></div>
    </Modal>
  );
}

function ProvidersTab({ data, reload }: { data: M; reload: () => void }) {
  const [add, setAdd] = useState(false), [key, setKey] = useState<M | null>(null), [value, setValue] = useState(''), [drop, setDrop] = useState<M | null>(null), [more, setMore] = useState<M | null>(null);
  const [checks, setChecks] = useState<Record<string, M>>({});
  const patch = (p: M, change: M) => api(`/providers/${p.id}`, { method: 'PATCH', body: change }).then(reload, failed);
  return (
    <>
      <div className="row" style={{ marginBottom: 12 }}><p className="soft grow">The provider with the lowest priority number is asked first. When its allowance is used up, the next one takes over.</p><Button tone="main" onClick={() => setAdd(true)}><Plus size={15} />Add a provider</Button></div>
      <div className="grid">{[...data.providers].sort((a, b) => a.priority - b.priority).map((p: M) => { const c = checks[p.id]; return (
        <Panel key={p.id} className="w6" title={p.name} actions={<Tag tone={p.tier === 'free' || p.tier === 'local' ? 'good' : ''}>{TIERS[p.tier]}</Tag>}>
          <div className="stack">
            <dl className="facts small"><dt>Address</dt><dd className="mono">{p.base_url}</dd><dt>Key</dt><dd>{!p.needs_key ? 'not needed' : p.has_key ? <span className="good">stored</span> : <span className="warn">missing</span>}</dd><dt>State</dt><dd>{p.health_message || (p.health === 'ok' ? 'worked last time' : 'not used yet')}</dd><dt>Models</dt><dd>{p.models}</dd></dl>
            {p.free_note && <p className="small soft">{p.free_note} {p.limits_url && <Out href={p.limits_url}>Current limits</Out>}</p>}
            {c && <Note tone={c.ok ? 'good' : 'bad'}>{c.ok ? `Reached in ${took(c.latency_ms)}, ${count(c.models, 'model')} offered${c.quota?.remaining !== undefined && c.quota?.remaining !== null ? `, ${c.quota.remaining} requests left today` : ''}` : c.error}</Note>}
            <div className="row wrap"><Act small run={async () => { const r = await api<M>(`/providers/${p.id}/check`, { method: 'POST' }); setChecks((x) => ({ ...x, [p.id]: r })); reload(); }}><CheckCircle2 size={14} />Check</Act><Button small onClick={() => setMore(p)}><Plus size={14} />Add a model</Button>{p.needs_key && <Button small onClick={() => (setKey(p), setValue(''))}><KeyRound size={14} />{p.has_key ? 'Change key' : 'Enter key'}</Button>}
              <label className="row small soft" style={{ marginLeft: 'auto' }}>Priority<span style={{ width: 66 }}><Edited type="number" min={0} max={1000} value={p.priority} aria-label={`Priority of ${p.name}`} onSave={(v) => void patch(p, { priority: Number(v) })} /></span></label><Check checked={p.enabled} onChange={(on) => void patch(p, { enabled: on })}>On</Check><Button small icon tone="bare" aria-label={`Remove ${p.name}`} onClick={() => setDrop(p)}><Trash2 size={14} /></Button></div>
          </div>
        </Panel>); })}</div>
      {add && <AddProvider close={() => setAdd(false)} saved={reload} />}{more && <AddModel provider={more} close={() => setMore(null)} saved={reload} />}
      {key && <Modal title={`Key for ${key.name}`} onClose={() => setKey(null)} footer={<><Button onClick={() => setKey(null)}>Cancel</Button><Act tone="main" disabled={value.trim().length < 4} run={async () => { await api(`/providers/${key.id}`, { method: 'PATCH', body: { key: value.trim() } }); reload(); setKey(null); }} done="The key was saved">Save</Act></>}><Field label="API key" hint="It replaces the old one and is never shown again."><input type="password" value={value} onChange={(e) => setValue(e.target.value)} autoComplete="off" autoFocus /></Field></Modal>}
      {drop && <Confirm title={`Remove ${drop.name}?`} text={`Its key and its ${count(drop.models, 'model')} are removed from JARVIS.`} action="Remove it" onClose={() => setDrop(null)} run={async () => { await api(`/providers/${drop.id}`, { method: 'DELETE' }); reload(); }} />}
    </>
  );
}

export function Progress({ job, cancel }: { job: M; cancel: () => Promise<unknown> }) {
  const done = job.completed ?? job.done ?? 0, total = job.total ?? 0;
  if (job.status !== 'running') return <Note tone={job.status === 'done' ? 'good' : 'warn'}>{job.name ?? job.item}: {job.status === 'done' ? 'ready' : job.message || job.error || job.status}</Note>;
  return <div className="stack tight"><div className="row small"><span className="grow cut">{job.name ?? job.item}</span><span className="faint">{total ? `${bytes(done)} of ${bytes(total)}` : job.message || 'starting'}</span><Act small tone="bare" icon aria-label="Stop the download" run={cancel}><X size={14} /></Act></div><Meter value={total ? (done / total) * 100 : 2} /></div>;
}

function LocalTab({ reload }: { reload: () => void }) {
  const { data, reload: again } = useData<M>('/ollama', ['model.']);
  const { data: catalog } = useData<M>('/models/catalog');
  const jobs = useLive((s) => s.downloads);
  const hardware = useLive((s) => s.boot?.hardware ?? {});
  const [name, setName] = useState(''), [drop, setDrop] = useState('');
  const all = () => (void again(), reload());
  if (!data) return <Loading />;
  const pull = async (model: string) => { await api('/ollama/pull', { body: { name: model } }); setName(''); };
  const running = Object.values({ ...Object.fromEntries((data.jobs ?? []).map((j: M) => [j.id, j])), ...jobs }).filter((j: M) => j.name && (j.status === 'running' || Date.now() / 1000 - (j.started_at ?? Date.now() / 1000) < 120));
  return (
    <div className="grid">
      <Panel className="w8" title={data.running ? `Ollama ${data.version} is running` : 'Ollama is not running'} flush actions={<Act small tone="bare" run={async () => all()}><RefreshCw size={14} />Refresh</Act>}>
        {!data.running ? <Empty>{data.error ?? 'Install Ollama from ollama.com and start it. JARVIS finds it by itself.'} <Out href="https://ollama.com/download">Get Ollama</Out></Empty> : data.models.length ? (
          <div className="scrollx"><table><thead><tr><th>Installed model</th><th>Size</th><th>In memory</th><th /></tr></thead><tbody>{data.models.map((m: M) => { const loaded = data.loaded.find((l: M) => (l.name ?? l) === m.name); return (
            <tr key={m.name}><td className="mono small">{m.name}{m.cloud && <div className="warn">runs on Ollama's servers, not here</div>}</td><td>{bytes(m.size)}</td><td>{loaded ? <span className="live">loaded{loaded.size ? `, ${bytes(loaded.size)}` : ''}{loaded.size_vram ? ` (${Math.round((loaded.size_vram / loaded.size) * 100)}% on the GPU)` : ''}</span> : <span className="faint">no</span>}</td>
              <td><div className="row tight" style={{ justifyContent: 'flex-end' }}>{!m.added && <Act small run={async () => { await api('/models', { body: { provider: data.provider, model: m.name } }); all(); }}>Use in JARVIS</Act>}{loaded ? <Act small run={async () => { await api('/ollama/unload', { body: { name: m.name } }); all(); }}>Unload</Act> : m.added && !m.cloud && <Act small run={async () => { await api('/ollama/load', { body: { name: `${data.provider}/${m.name}` } }); all(); }} title="Load it now, so the first answer comes faster">Load</Act>}<Act small title="Get the newest version" run={() => pull(m.name)}>Update</Act><Button small icon tone="bare" aria-label={`Delete ${m.name}`} onClick={() => setDrop(m.name)}><Trash2 size={14} /></Button></div></td></tr>); })}</tbody></table></div>
        ) : <Empty>No model is installed yet. Download one on the right.</Empty>}
      </Panel>
      <div className="w4 stack">
        <Panel title="Download a model"><div className="stack">
          <form className="row" onSubmit={(e) => (e.preventDefault(), name.trim() && void pull(name.trim()).catch(failed))}><input value={name} onChange={(e) => setName(e.target.value)} placeholder="Name from ollama.com/library" aria-label="Model name" /><button className="btn main" disabled={!name.trim() || !data.running}><Download size={15} />Get</button></form>
          {running.map((j: M) => <Progress key={j.id} job={j} cancel={() => api(`/ollama/pull/${j.id}/cancel`, { method: 'POST' })} />)}
          <p className="small soft">This computer has {Math.round((hardware.ram_mb ?? 0) / 1024)} GB of memory{hardware.gpus?.length ? ` and ${hardware.gpus[0].name} with ${Math.round(hardware.gpus[0].vram_total_mb / 1024)} GB` : ''}. While it answers, a model needs at least its own size in free memory, and more for a long conversation.</p>
          <div className="list">{(catalog?.local_suggestions ?? []).map((s: M) => { const here = data.models.some((m: M) => m.name.replace(':latest', '') === s.model); return <div key={s.model} style={{ paddingInline: 0 }}><div className="row"><span className="mono small grow">{s.model}</span>{here ? <Tag tone="good">installed</Tag> : <Act small disabled={!data.running} run={() => pull(s.model)}>{s.size}</Act>}</div><div className="small faint">{s.note}</div></div>; })}</div>
        </div></Panel>
      </div>
      {drop && <Confirm title={`Delete ${drop}?`} text="The file is deleted from Ollama. You can download it again." action="Delete it" onClose={() => setDrop('')} run={async () => { await api('/ollama/delete', { body: { name: drop } }); all(); }} />}
    </div>
  );
}

function OrderTab({ data, reload }: { data: M; reload: () => void }) {
  const save = (role: string, chain: string[]) => api('/models/roles', { method: 'PUT', body: { role, chain } }).then(reload, failed);
  const label = (id: string) => data.models.find((m: M) => m.id === id)?.label || id;
  return (
    <div className="grid">{ROLES.map(([role, name]) => { const r = data.roles[role], own = r.chain.length > 0, list: string[] = own ? r.chain : r.effective, rest = data.models.filter((m: M) => !list.includes(m.id) && m.enabled); return (
      <Panel key={role} className="w4" title={name} actions={own ? <Button small tone="bare" onClick={() => void save(role, [])}>Back to automatic</Button> : <Tag>automatic</Tag>}>
        <div className="stack">{list.length ? <div className="order">{list.map((id, i) => <div key={id}><span className="faint small">{i + 1}</span><span className="grow cut" title={id}>{label(id)}</span><Button small icon tone="bare" aria-label="Earlier" disabled={i === 0} onClick={() => { const n = [...list]; [n[i - 1], n[i]] = [n[i], n[i - 1]]; void save(role, n); }}><ArrowUp size={14} /></Button><Button small icon tone="bare" aria-label="Later" disabled={i === list.length - 1} onClick={() => { const n = [...list]; [n[i + 1], n[i]] = [n[i], n[i + 1]]; void save(role, n); }}><ArrowDown size={14} /></Button>{list.length > 1 && <Button small icon tone="bare" aria-label="Leave out" onClick={() => void save(role, list.filter((x) => x !== id))}><X size={14} /></Button>}</div>)}</div> : <p className="small soft">{role === 'embedding' ? 'Without one, memory search works by words only.' : role === 'vision' ? 'JARVIS cannot answer questions about pictures yet.' : 'No model has this role.'}</p>}
          {rest.length > 0 && <select value="" aria-label={`Add a model for ${name}`} onChange={(e) => e.target.value && void save(role, [...list, e.target.value])}><option value="">Add a model…</option>{rest.map((m: M) => <option key={m.id} value={m.id}>{m.label || m.id}</option>)}</select>}</div>
      </Panel>); })}</div>
  );
}

function UsageTab() {
  const { data } = useData<M[]>('/usage?days=30', ['run.finished']);
  if (!data) return <Loading />;
  if (!data.length) return <Empty>No model has been asked yet.</Empty>;
  return <Panel flush><div className="scrollx"><table><thead><tr><th>Day</th><th>Provider</th><th>Model</th><th className="right">Requests</th><th className="right">Failed</th><th className="right">Tokens in</th><th className="right">Tokens out</th></tr></thead><tbody>{data.map((u) => <tr key={`${u.day}${u.provider}${u.model}`}><td className="nowrap">{u.day}</td><td>{u.provider}</td><td className="mono small">{u.model}</td><td className="right">{u.requests}</td><td className={`right ${u.errors ? 'warn' : 'faint'}`}>{u.errors}</td><td className="right">{u.tokens_in.toLocaleString()}</td><td className="right">{u.tokens_out.toLocaleString()}</td></tr>)}</tbody></table></div></Panel>;
}

export function Models() {
  const { data, error, reload } = useData<M>('/models', ['model.', 'run.finished']);
  const [tab, setTab] = useState<'models' | 'providers' | 'local' | 'order' | 'usage'>('models');
  const routing = useLive((s) => s.settings.routing ?? {});
  useEffect(() => void reload(), [routing, reload]);
  if (!data) return <Loading error={error} retry={reload} />;
  const change = (patch: M) => void saveSettings({ routing: patch }).catch(failed);
  return (
    <>
      <Head title="AI Models" text="Which models answer, in which order, and what happens when one of them cannot.">
        <Choice label="Choice of the model" value={routing.mode} options={[['auto', 'Choose automatically'], ['manual', 'Always one model']] as const} onChange={(mode) => change({ mode, ...(mode === 'manual' && !routing.manual_model ? { manual_model: data.models[0]?.id ?? null } : {}) })} />
      </Head>
      <Panel className="w12"><div className="row wrap" style={{ gap: '10px 26px' }}>
        {routing.mode === 'manual' && <label className="row soft">Use only<select style={{ width: 'auto' }} value={routing.manual_model ?? ''} onChange={(e) => change({ manual_model: e.target.value })}>{data.models.map((m: M) => <option key={m.id} value={m.id}>{m.label || m.id}</option>)}</select></label>}
        <Check checked={routing.local_only} onChange={(on) => change({ local_only: on })} hint="Nothing is sent to a cloud model, whatever happens.">Only models on this computer</Check>
        <Check checked={routing.auto_recover} onChange={(on) => change({ auto_recover: on })} hint="A model comes back when its allowance is reset.">Return to better models by itself</Check>
        <label className="field"><span>Your files and private memories in cloud models</span><select value={routing.private_data_to_cloud} onChange={(e) => change({ private_data_to_cloud: e.target.value })}><option value="ask">Ask me each time</option><option value="deny">Never, use a local model</option><option value="allow">Allowed</option></select></label>
      </div></Panel>
      <div style={{ height: 14 }} />
      <Tabs value={tab} onChange={setTab} options={[['models', `Models (${data.models.length})`], ['providers', `Providers (${data.providers.length})`], ['local', 'On this computer'], ['order', 'Order per task'], ['usage', 'Usage']]} />
      {tab === 'models' && <ModelsTab data={data} reload={reload} />}{tab === 'providers' && <ProvidersTab data={data} reload={reload} />}{tab === 'local' && <LocalTab reload={reload} />}{tab === 'order' && <OrderTab data={data} reload={reload} />}{tab === 'usage' && <UsageTab />}
    </>
  );
}
