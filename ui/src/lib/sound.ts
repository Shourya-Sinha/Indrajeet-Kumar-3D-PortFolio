// The microphone and speaker of this browser, for when the computer JARVIS runs on has none.
import { useEffect, useState } from 'react';
import { current, onSound, tell, toast, useEvents, useLive } from './live';

let context: AudioContext | null = null;
let stream: MediaStream | null = null;
let queue = 0;
let playing: AudioBufferSourceNode[] = [];
let next: { id: number; rate: number } | null = null;

function play(message: ArrayBuffer | Record<string, any>) {
  if (!context) return;
  if (!(message instanceof ArrayBuffer)) {
    if (message.type === 'play') next = { id: message.id, rate: message.rate };
    else {
      for (const node of playing) node.stop();
      playing = [];
      queue = 0;
      speechSynthesis?.cancel();
    }
    return;
  }
  if (!next) return;
  const { id, rate } = next;
  next = null;
  const samples = new Int16Array(message);
  if (!samples.length) return tell({ type: 'played', id });
  const buffer = context.createBuffer(1, samples.length, rate);
  const channel = buffer.getChannelData(0);
  for (let i = 0; i < samples.length; i++) channel[i] = samples[i] / 32768;
  const node = context.createBufferSource();
  node.buffer = buffer;
  node.connect(context.destination);
  queue = Math.max(queue, context.currentTime);
  node.start(queue);
  queue += buffer.duration;
  playing.push(node);
  node.onended = () => {
    playing = playing.filter((n) => n !== node);
    tell({ type: 'played', id });
  };
}

export async function lendSound(): Promise<void> {
  if (stream) return;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
  } catch {
    throw new Error('This browser did not allow the microphone. Allow it in the address bar and try again.');
  }
  context = new AudioContext();
  await context.audioWorklet.addModule('/mic.js');
  const mic = new AudioWorkletNode(context, 'mic');
  // Sound leaves this page only while JARVIS says that it is listening.
  mic.port.onmessage = ({ data }) => current().voice?.microphone && tell(data as ArrayBuffer);
  context.createMediaStreamSource(stream).connect(mic);
  onSound(play);
  tell({ type: 'audio', on: true });
}

export function returnSound() {
  tell({ type: 'audio', on: false });
  onSound(null);
  stream?.getTracks().forEach((t) => t.stop());
  void context?.close();
  stream = context = null;
}

/** Voices of the browser speak when the computer has none for the language. */
export function useBrowserSound() {
  const wanted = useLive((s) => s.voice?.audio === 'browser' && s.voice.mode !== 'off');
  const [on, setOn] = useState(Boolean(stream));
  useEvents(['voice.say', 'connected'], (event) => {
    if (event.type === 'connected') return stream ? tell({ type: 'audio', on: true }) : undefined;
    if (!stream || !('speechSynthesis' in window)) return;
    const line = new SpeechSynthesisUtterance(event.data.text);
    line.lang = event.data.language === 'hi' ? 'hi-IN' : 'en-IN';
    line.rate = event.data.rate ?? 1;
    speechSynthesis.speak(line);
  });
  useEffect(() => {
    if (!wanted && stream) {
      returnSound();
      setOn(false);
    }
  }, [wanted]);
  return {
    wanted, on,
    start: () => lendSound().then(() => setOn(true), (problem) => toast(problem.message, 'warn', 'Microphone')),
    stop: () => (returnSound(), setOn(false)),
  };
}
