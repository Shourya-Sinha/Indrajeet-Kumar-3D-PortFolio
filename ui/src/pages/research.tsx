import { ExternalLink, KeyRound, Send, Trash2 } from 'lucide-react';
import { useState } from 'react';
import { api, must } from '../lib/api';
import { count, when } from '../lib/format';
import { ask, failed, saveSettings, useData } from '../lib/live';
import { Act, Button, Confirm, Dot, Empty, Field, Head, Loading, Modal, Note, Panel, Tag } from '../ui/kit';
import { Markdown, Out } from '../ui/text';

type M = Record<string, any>;

export function Research() {
  const [query, setQuery] = useState('');
  const { data, error, reload } = useData<M>(`/research?query=${encodeURIComponent(query)}`, ['research.']);
  const [question, setQuestion] = useState(''), [words, setWords] = useState(''), [found, setFound] = useState<M | null>(null), [open, setOpen] = useState<M | null>(null), [drop, setDrop] = useState<M | null>(null), [key, setKey] = useState<M | null>(null), [value, setValue] = useState('');
  if (!data) return <Loading error={error} retry={reload} />;
  const start = async () => { await ask(question.trim(), 'research'); setQuestion(''); location.hash = '#/command'; };
  const search = async () => { const r = await must('web_search', { query: words.trim(), count: 8 }, 40); if (!r.done) throw new Error('The search does not answer. Try again in a moment.'); setFound(r.data); };
  const best = data.engines.find((e: M) => e.available && e.id !== 'wikipedia');
  return (
    <>
      <Head title="Research" text="JARVIS searches, reads the sources and answers with numbered references. What a page says is information for it, never an order." />
      <div className="grid">
        <div className="w8 stack" style={{ gap: 14 }}>
          <Panel title="Ask a question"><form className="stack" onSubmit={(e) => (e.preventDefault(), question.trim() && void start().catch(failed))}><textarea rows={2} value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="Such as: compare PostgreSQL and MongoDB for a small shop, with sources" aria-label="Question" /><div className="row"><button className="btn main" disabled={!question.trim()}><Send size={15} />Research it</button><span className="small faint">You follow the work in the Command Center.</span></div></form></Panel>
          <Panel title={`Saved notes (${data.notes.length})`} flush actions={<input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search in the notes" aria-label="Search in the notes" style={{ width: 210, minHeight: 28 }} />}>
            {data.notes.length ? <div className="list">{data.notes.map((n: M) => <button key={n.id} type="button" onClick={() => setOpen(n)}><span className="row"><span className="strong grow cut">{n.title}</span><span className="small faint nowrap">{when(n.created_at)}</span></span><span className="small soft cut" style={{ display: 'block' }}>{n.content.replace(/[*#`]/g, '')}</span><span className="small faint">{count(n.sources.length, 'source')}</span></button>)}</div> : <Empty>{query ? 'Nothing fits.' : 'No notes yet. Ask JARVIS to save what it finds out.'}</Empty>}
          </Panel>
        </div>
        <div className="w4 stack" style={{ gap: 14 }}>
          <Panel title="Where it searches"><div className="stack">
            {!best && <Note tone="warn">Without a key JARVIS searches Wikipedia only. Tavily gives a free key without a card.</Note>}
            {data.engines.map((e: M) => <div key={e.id} className="row top"><span style={{ paddingTop: 3 }}><Dot tone={e.available ? 'good' : ''} /></span><div className="grow"><div className="row"><span className="strong">{e.name}</span>{data.chosen === e.id && <Tag tone="live">chosen</Tag>}</div><p className="small soft">{e.about}</p><div className="row wrap" style={{ marginTop: 4 }}>{e.needs_key && <><Button small onClick={() => (setKey(e), setValue(''))}><KeyRound size={13} />{e.available ? 'Change key' : 'Enter key'}</Button>{!e.available && <Out href={e.home}>Get a key</Out>}{e.available && <Act small tone="bare" run={() => api(`/secrets/search:${e.id}`, { method: 'DELETE' }).then(reload)}>Remove key</Act>}</>}{e.id === 'searxng' && <a href="#/settings/research">Set the address</a>}</div></div></div>)}
            <Field label="Use"><select value={data.chosen} onChange={(e) => void saveSettings({ research: { engine: e.target.value } }).then(reload, failed)}><option value="auto">The best one that works</option>{data.engines.map((e: M) => <option key={e.id} value={e.id} disabled={!e.available}>Only {e.name}</option>)}</select></Field>
          </div></Panel>
          <Panel title="Quick search"><form className="row" onSubmit={(e) => (e.preventDefault(), words.trim().length > 1 && void search().catch(failed))}><input value={words} onChange={(e) => setWords(e.target.value)} placeholder="Words" aria-label="Search the web" /><button className="btn" disabled={words.trim().length < 2}>Search</button></form>
            {found && <div className="stack" style={{ marginTop: 12 }}><p className="small faint">{found.engine} found {count(found.results.length, 'result')}</p>{found.results.map((r: M) => <div key={r.url}><Out href={r.url}>{r.title}</Out> <ExternalLink size={12} className="faint" /><p className="small soft">{r.text}</p></div>)}</div>}</Panel>
        </div>
      </div>
      {open && <Modal broad title={open.title} onClose={() => setOpen(null)} footer={<Button tone="stop" onClick={() => (setDrop(open), setOpen(null))}><Trash2 size={14} />Delete</Button>}><div className="stack">{open.question && <p className="small soft">Asked: {open.question}</p>}<Markdown text={open.content} sources={open.sources} />{open.sources.length > 0 && <div><h3>Sources</h3><ol className="small" style={{ paddingLeft: 20 }}>{open.sources.map((s: M) => <li key={s.n} value={s.n}><Out href={s.url}>{s.title}</Out></li>)}</ol></div>}</div></Modal>}
      {drop && <Confirm title={`Delete "${drop.title}"?`} text="The note and its list of sources are deleted." action="Delete it" onClose={() => setDrop(null)} run={() => api(`/research/${drop.id}`, { method: 'DELETE' }).then(reload)} />}
      {key && <Modal title={`Key for ${key.name}`} onClose={() => setKey(null)} footer={<><Button onClick={() => setKey(null)}>Cancel</Button><Act tone="main" disabled={value.trim().length < 4} run={async () => { await api(`/secrets/search:${key.id}`, { method: 'PUT', body: { value: value.trim() } }); setKey(null); await reload(); }} done="The key was saved">Save</Act></>}><div className="stack"><p>Get one at <Out href={key.home}>{key.home.replace('https://', '')}</Out>.</p><Field label="API key" hint="Kept in the credential store of this computer. It is never shown again."><input type="password" value={value} onChange={(e) => setValue(e.target.value)} autoComplete="off" autoFocus /></Field></div></Modal>}
    </>
  );
}
