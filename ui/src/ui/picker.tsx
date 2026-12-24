import { CornerLeftUp, Folder, House } from 'lucide-react';
import { useState } from 'react';
import { useData } from '../lib/live';
import { Act, Button, Empty, Loading, Modal } from './kit';

type Look = { path: string; parent: string | null; home: string; folders: { name: string; path: string }[] };

/** Chooses a folder of the computer JARVIS runs on. */
export function Picker({ close, choose, action = 'Choose this folder' }: { close: () => void; choose: (path: string) => Promise<unknown>; action?: string }) {
  const [path, setPath] = useState('');
  const { data, error } = useData<Look>(`/folders?path=${encodeURIComponent(path)}`);
  return (
    <Modal title="Choose a folder" onClose={close} footer={<><Button onClick={close}>Cancel</Button><Act tone="main" disabled={!data?.path} run={() => choose(data!.path)}>{action}</Act></>}>
      <div className="stack">
        <div className="row"><Button small disabled={data?.parent === null || data?.parent === undefined} onClick={() => setPath(data!.parent ?? '')}><CornerLeftUp size={14} />Up</Button><Button small onClick={() => setPath(data?.home ?? '')}><House size={14} />Home</Button><span className="mono small cut grow" title={data?.path}>{data?.path || 'This computer'}</span></div>
        {data ? <div className="list" style={{ maxHeight: 340, overflowY: 'auto', border: '1px solid var(--line)', borderRadius: 5 }}>{data.folders.map((f) => <button key={f.path} type="button" onClick={() => setPath(f.path)}><span className="row"><Folder size={15} className="faint" /><span className="cut">{f.name}</span></span></button>)}{!data.folders.length && <Empty>No folders in here.</Empty>}</div> : <Loading error={error} retry={() => setPath('')} />}
      </div>
    </Modal>
  );
}
