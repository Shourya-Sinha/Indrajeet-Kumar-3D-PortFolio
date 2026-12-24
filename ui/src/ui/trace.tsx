// One request and everything JARVIS did for it.
import { ChevronDown, Clock3, Keyboard, Mic, Square } from 'lucide-react';
import { useEffect, useState } from 'react';
import { api } from '../lib/api';
import { clock, took, words } from '../lib/format';
import type { Run, Step } from '../lib/live';
import { Act, Level } from './kit';
import { Markdown, Out } from './text';

const STATES: Record<string, string> = { approval: 'waits for you', waiting: 'preparing', running: 'running', failed: 'failed', timeout: 'took too long', denied: 'not allowed', cancelled: 'stopped', unavailable: 'not available' };

export function StepRow({ step }: { step: Step }) {
  const [open, setOpen] = useState(false);
  const [more, setMore] = useState<Record<string, any> | null>(null);
  const live = step.status === 'running' && Boolean(step.output);
  useEffect(() => {
    if (open && step.kind === 'tool' && !more && step.status !== 'running') api(`/calls/${step.id}`).then(setMore, () => undefined);
  }, [open, more, step.id, step.kind, step.status]);
  if (step.kind !== 'tool') {
    return (
      <li>
        <i className="node quiet" aria-hidden />
        <div className="step" style={{ cursor: 'default' }}><span className="what soft break">{step.kind === 'delegate' ? <><b className="strong">{words(step.actor ?? '')} agent:</b> {step.text}</> : step.text}{step.reason && <span className="faint"> ({step.reason})</span>}</span></div>
      </li>
    );
  }
  const state = STATES[step.status];
  return (
    <li>
      <i className={`node ${step.status}`} aria-hidden />
      <button type="button" className="step" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Level level={step.level ?? 0} />
        <span className="what cut">{step.text}</span>
        <span className="where cut">{step.target}</span>
        {state && <span className={`small nowrap ${['approval', 'waiting'].includes(step.status) ? 'warn' : step.status === 'running' ? 'live' : ['denied', 'cancelled'].includes(step.status) ? 'faint' : 'bad'}`}>{state}</span>}
        <span className="small faint nowrap">{took(step.ms)}</span>
      </button>
      {!open && step.status === 'failed' && step.result && <p className="small bad break" style={{ padding: '2px 0 0 26px' }}>{step.result}</p>}
      {live && !open && <pre className="out">{step.output!.slice(-2500)}</pre>}
      {open && (
        <div className="stack tight" style={{ padding: '4px 0 6px' }}>
          {more?.args && Object.keys(more.args).length > 0 && <pre className="out">{Object.entries(more.args).filter(([, v]) => v !== '' && v !== null).map(([k, v]) => `${k}: ${typeof v === 'string' ? v : JSON.stringify(v)}`).join('\n')}</pre>}
          <pre className="out">{more?.result || step.output || step.result || (step.status === 'running' ? 'Working…' : 'No output.')}</pre>
        </div>
      )}
    </li>
  );
}

export function Trace({ run, stop }: { run: Run; stop: (id: string) => Promise<unknown> }) {
  const [open, setOpen] = useState(false);
  const active = run.status === 'running' || run.status === 'queued' || run.status === 'cancelling';
  const Icon = run.source === 'voice' ? Mic : run.source === 'automation' ? Clock3 : Keyboard;
  const many = run.steps.length > 7 && !active && !open;
  const steps = many ? run.steps.slice(-4) : run.steps;
  const model = run.models.at(-1);
  return (
    <article className="trace" aria-busy={active}>
      <h2><Icon size={15} aria-label={run.source === 'voice' ? 'Spoken' : run.source === 'automation' ? 'Started by a workflow' : 'Typed'} /><span className="break">{run.text}</span><time>{clock(run.created)}</time></h2>
      {(run.steps.length > 0 || (active && !run.answer)) && (
        <ol className="rail">
          {many && <li><i className="node quiet" aria-hidden /><button type="button" className="step soft" onClick={() => setOpen(true)}><ChevronDown size={14} />Show {run.steps.length - 4} earlier steps</button></li>}
          {steps.map((s) => <StepRow key={s.id} step={s} />)}
          {active && !run.answer && !run.steps.some((s) => ['running', 'approval'].includes(s.status)) && <li><i className="node running" aria-hidden /><div className="step soft" style={{ cursor: 'default' }}>{run.status === 'queued' ? 'Waiting for its turn' : model ? `${model.label} is thinking` : 'Choosing a model'}</div></li>}
        </ol>
      )}
      {run.answer && <div className="answer" aria-live="polite"><Markdown text={run.answer} sources={run.sources} />{active && <span className="caret" aria-hidden />}</div>}
      {run.error && <div className={`answer ${run.status === 'cancelled' ? 'soft' : 'bad'}`}>{run.error}</div>}
      {run.sources.length > 0 && <div className="answer small stack tight">{run.sources.map((s) => <div key={s.n} className="cut"><span className="faint">[{s.n}]</span> <Out href={s.url}>{s.title}</Out></div>)}</div>}
      <footer>
        {run.agent && <span>{words(run.agent)} agent</span>}
        {model ? <span>{run.models.map((m) => m.label).join(', then ')} · {model.locality === 'local' ? 'on this computer' : `${model.provider_name ?? words(model.provider)}, cloud`}</span> : !active && run.status === 'done' ? <span>No model needed</span> : null}
        {!active && run.ms ? <span>{took(run.ms)}</span> : null}
        {active && <Act small tone="stop" run={() => stop(run.id)}><Square size={11} fill="currentColor" />Stop</Act>}
      </footer>
    </article>
  );
}
