// Turns the microphone into 16 kHz mono 16-bit samples, the format speech recognition expects.
class Mic extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / 16000;
    this.position = 0;
    this.last = 0;
    this.out = new Int16Array(1280);
    this.filled = 0;
  }
  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (!channel) return true;
    // Average over the samples that make up one output sample: simple, and enough against aliasing for speech.
    let sum = this.sum || 0, count = this.count || 0;
    for (let i = 0; i < channel.length; i++) {
      sum += channel[i]; count++; this.position++;
      if (this.position >= this.ratio) {
        this.position -= this.ratio;
        const value = Math.max(-1, Math.min(1, sum / count));
        this.out[this.filled++] = value < 0 ? value * 32768 : value * 32767;
        sum = 0; count = 0;
        if (this.filled === this.out.length) {
          this.port.postMessage(this.out.buffer.slice(0));
          this.filled = 0;
        }
      }
    }
    this.sum = sum; this.count = count;
    return true;
  }
}
registerProcessor('mic', Mic);
