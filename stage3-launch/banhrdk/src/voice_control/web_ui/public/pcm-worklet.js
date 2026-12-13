// AudioWorklet: แปลงเสียงไมค์ (เช่น 48 kHz float) -> PCM int16 16 kHz mono
// ใช้ box-filter (เฉลี่ยตัวอย่างในช่วง) เป็น anti-alias แบบง่าย พอสำหรับเสียงพูด
// pre-roll: ตอนไม่ได้อัด เก็บเสียง ~0.35 s ล่าสุดไว้ แล้วส่งนำหน้าเมื่อเริ่มกด
//           (คนมักเริ่มพูดพร้อมกดปุ่ม พยางค์แรกจะไม่ขาด)
class PcmDownsampler extends AudioWorkletProcessor {
  constructor(options) {
    super();
    const opt = options.processorOptions || {};
    this.target = opt.targetRate || 16000;
    this.ratio = sampleRate / this.target;          // sampleRate = global ของ worklet
    this.acc = 0;        // ผลรวมของช่วงปัจจุบัน
    this.count = 0;      // จำนวนตัวอย่างในช่วงปัจจุบัน
    this.pos = 0;        // ตำแหน่ง (ทศนิยม) ภายในช่วง
    this.out = new Int16Array(640);                 // ส่งทุก 40 ms
    this.n = 0;
    this.enabled = false;
    this.ring = new Int16Array(Math.round(this.target * (opt.preRollSec ?? 0.35)));
    this.ringPos = 0;
    this.ringFull = false;
    this.port.onmessage = (e) => {
      if (e.data && typeof e.data.enabled === 'boolean') {
        if (e.data.enabled && !this.enabled) this.sendPreRoll();
        this.enabled = e.data.enabled;
        if (!this.enabled) {
          this.flush();
          this.port.postMessage({ done: true });   // บอก main thread ว่าส่งเสียงครบแล้ว
        }
      }
    };
  }

  sendPreRoll() {
    const len = this.ringFull ? this.ring.length : this.ringPos;
    if (len > 0) {
      const pre = new Int16Array(len);
      if (this.ringFull) {
        pre.set(this.ring.subarray(this.ringPos));
        pre.set(this.ring.subarray(0, this.ringPos), this.ring.length - this.ringPos);
      } else pre.set(this.ring.subarray(0, len));
      this.port.postMessage(pre.buffer);
    }
    this.ringPos = 0; this.ringFull = false;
  }

  flush() {
    if (this.n > 0) {
      this.port.postMessage(this.out.slice(0, this.n).buffer);
      this.n = 0;
    }
  }

  push(v) {
    if (this.enabled) {
      this.out[this.n++] = v;
      if (this.n === this.out.length) {
        this.port.postMessage(this.out.slice().buffer);
        this.n = 0;
      }
    } else if (this.ring.length) {
      this.ring[this.ringPos++] = v;
      if (this.ringPos === this.ring.length) { this.ringPos = 0; this.ringFull = true; }
    }
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || input.length === 0) return true;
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
        this.push(v < 0 ? v * 0x8000 : v * 0x7fff);
        this.acc = 0; this.count = 0;
      }
    }
    return true;
  }
}

registerProcessor('pcm-downsampler', PcmDownsampler);
