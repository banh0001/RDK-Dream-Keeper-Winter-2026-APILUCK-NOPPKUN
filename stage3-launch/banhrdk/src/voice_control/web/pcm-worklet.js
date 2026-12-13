// AudioWorklet: แปลงเสียงไมค์ (เช่น 48 kHz float) -> PCM int16 16 kHz mono
// ใช้ box-filter (เฉลี่ยตัวอย่างในช่วง) เป็น anti-alias แบบง่าย พอสำหรับเสียงพูด
class PcmDownsampler extends AudioWorkletProcessor {
  constructor(options) {
    super();
    this.target = (options.processorOptions && options.processorOptions.targetRate) || 16000;
    this.ratio = sampleRate / this.target;          // sampleRate = global ของ worklet
    this.acc = 0;        // ผลรวมของช่วงปัจจุบัน
    this.count = 0;      // จำนวนตัวอย่างในช่วงปัจจุบัน
    this.pos = 0;        // ตำแหน่ง (ทศนิยม) ภายในช่วง
    this.out = new Int16Array(640);                 // ส่งทุก 40 ms
    this.n = 0;
    this.enabled = false;
    this.port.onmessage = (e) => {
      if (e.data && typeof e.data.enabled === 'boolean') {
        this.enabled = e.data.enabled;
        if (!this.enabled) {
          this.flush();
          this.port.postMessage({ done: true });   // บอก main thread ว่าส่งเสียงครบแล้ว
        }
        this.acc = 0; this.count = 0; this.pos = 0;
      }
    };
  }

  flush() {
    if (this.n > 0) {
      this.port.postMessage(this.out.slice(0, this.n).buffer);
      this.n = 0;
    }
  }

  process(inputs) {
    const input = inputs[0];
    if (!this.enabled || !input || input.length === 0) return true;
    const ch0 = input[0];
    const ch1 = input.length > 1 ? input[1] : null;
    for (let i = 0; i < ch0.length; i++) {
      const s = ch1 ? (ch0[i] + ch1[i]) * 0.5 : ch0[i];
      this.acc += s;
      this.count++;
      this.pos += 1;
      if (this.pos >= this.ratio) {
        this.pos -= this.ratio;
        let v = this.acc / this.count;
        v = Math.max(-1, Math.min(1, v));
        this.out[this.n++] = v < 0 ? v * 0x8000 : v * 0x7fff;
        this.acc = 0; this.count = 0;
        if (this.n === this.out.length) {
          this.port.postMessage(this.out.slice().buffer);
          this.n = 0;
        }
      }
    }
    return true;
  }
}

registerProcessor('pcm-downsampler', PcmDownsampler);
