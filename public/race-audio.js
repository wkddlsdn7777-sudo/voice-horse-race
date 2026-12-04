/* 연말 음성 경마 - 효과음 (웹오디오로 코드에서 합성, 외부 음원 파일 없음)
 *
 *  - 카운트다운 3·2·1 비프, 출발 신호
 *  - 레이스 중 말발굽 소리(팀마다 조금씩 다르게, 낮은 음량)
 *  - 우승 팡파레
 *
 * 브라우저 자동재생 정책 때문에 AudioContext는 사용자가 화면을 처음 누를 때 만든다(unlock).
 */

export class RaceAudio {
  constructor() {
    this.ctx = null;
    this.muted = false;
    this.running = false;
    this.teams = 0;
    this.speeds = [];
    this.nextHit = [];
    this.pan = [];
    this.nodes = [];
    this.timer = null;
    this.count = { beeps: 0, gos: 0, hoofs: 0, fanfares: 0, unlocks: 0 };
    try {
      this.muted = localStorage.getItem('vhr:muted') === '1';
    } catch (e) { }
  }

  get state() { return this.ctx ? this.ctx.state : 'none'; }

  /* 사용자 클릭(제스처) 안에서 호출 */
  unlock() {
    if (this.ctx) {
      if (this.ctx.state === 'suspended') { try { this.ctx.resume(); } catch (e) { } }
      return true;
    }
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return false;
    try {
      const ctx = new AC();
      this.ctx = ctx;
      this.count.unlocks++;

      const master = ctx.createGain();
      master.gain.value = this.muted ? 0 : 0.9;
      const comp = ctx.createDynamicsCompressor();
      comp.threshold.value = -20;
      comp.knee.value = 18;
      comp.ratio.value = 5;
      comp.attack.value = 0.004;
      comp.release.value = 0.25;
      master.connect(comp);
      comp.connect(ctx.destination);
      this.master = master;

      const sfx = ctx.createGain();
      sfx.gain.value = 0.85;
      sfx.connect(master);
      this.sfx = sfx;

      const hoof = ctx.createGain();
      hoof.gain.value = 0;
      hoof.connect(master);
      this.hoof = hoof;

      // 말발굽용 짧은 노이즈 버퍼
      const n = Math.floor(ctx.sampleRate * 0.5);
      const buf = ctx.createBuffer(1, n, ctx.sampleRate);
      const d = buf.getChannelData(0);
      for (let i = 0; i < n; i++) d[i] = (Math.random() * 2 - 1) * (1 - i / n);
      this.noise = buf;

      if (ctx.state === 'suspended') ctx.resume();
      this.timer = setInterval(() => this._schedule(), 60);
      if (this.teams) this.setTeams(this.teams);   // 클릭 전에 만들어진 팀 구성 반영
      if (this.running) this._setHoofGain(0.5);
      return true;
    } catch (e) {
      this.ctx = null;
      return false;
    }
  }

  setMuted(m) {
    this.muted = !!m;
    try { localStorage.setItem('vhr:muted', this.muted ? '1' : '0'); } catch (e) { }
    if (this.ctx) {
      const now = this.ctx.currentTime;
      this.master.gain.cancelScheduledValues(now);
      this.master.gain.setTargetAtTime(this.muted ? 0 : 0.9, now, 0.03);
    }
    if (this.muted) this._setHoofGain(0);
    return this.muted;
  }

  toggle() { return this.setMuted(!this.muted); }

  /* 팀 구성 (레이스 시작/팀 수 변경 시) */
  setTeams(n) {
    this.teams = n;
    this.speeds = new Array(n).fill(0);
    this.nextHit = new Array(n).fill(0);
    const old = this.nodes || [];
    for (const node of old) { try { node.disconnect(); } catch (e) { } }
    this.nodes = [];
    this.voices = [];
    if (!this.ctx) return;
    for (let i = 0; i < n; i++) {
      const g = this.ctx.createGain();
      g.gain.value = 1;
      let out = g;
      if (this.ctx.createStereoPanner) {
        const p = this.ctx.createStereoPanner();
        const spread = n > 1 ? (i / (n - 1) - 0.5) * 0.8 : 0;
        p.pan.value = spread;
        g.connect(p);
        p.connect(this.hoof);
        this.nodes.push(p, g);
        out = g;
      } else {
        g.connect(this.hoof);
        this.nodes.push(g);
      }
      this.voices.push({ g: out });
    }
  }

  setRunning(on) {
    this.running = !!on;
    this._setHoofGain(on ? 0.5 : 0);
    if (on && this.ctx) {
      const t = this.ctx.currentTime;
      for (let i = 0; i < this.nextHit.length; i++) this.nextHit[i] = t + Math.random() * 0.2;
    }
  }

  _setHoofGain(v) {
    if (!this.ctx) return;
    const t = this.ctx.currentTime;
    this.hoof.gain.cancelScheduledValues(t);
    this.hoof.gain.setTargetAtTime(v, t, 0.12);
  }

  /* 서버 상태에서 팀별 속도(초당 m)를 받아 말발굽 간격을 맞춘다 */
  update(speeds) {
    if (!speeds) return;
    if (speeds.length !== this.speeds.length) this.setTeams(speeds.length);
    for (let i = 0; i < speeds.length; i++) {
      const s = Math.max(0, Math.min(10, Number(speeds[i]) || 0));
      this.speeds[i] = this.speeds[i] * 0.6 + s * 0.4;
    }
  }

  _schedule() {
    if (!this.ctx || !this.running || this.muted) return;
    const ctx = this.ctx;
    if (ctx.state !== 'running') return;
    const now = ctx.currentTime;
    const ahead = now + 0.14;
    const n = Math.min(this.teams, this.voices ? this.voices.length : 0);
    for (let i = 0; i < n; i++) {
      const sp = this.speeds[i] || 0;
      if (sp < 0.6) { if (this.nextHit[i] < now) this.nextHit[i] = now; continue; }
      const hz = 1.35 + Math.min(sp, 9) * 0.30;        // 갤럽 주기(Hz)
      const interval = Math.max(0.085, 0.5 / hz);      // 한 주기에 발굽 2번
      if (!this.nextHit[i] || this.nextHit[i] < now) this.nextHit[i] = now + Math.random() * interval;
      while (this.nextHit[i] < ahead) {
        this._clop(i, this.nextHit[i], sp);
        this.nextHit[i] += interval;
      }
    }
  }

  _clop(team, when, speed) {
    const ctx = this.ctx;
    const voice = this.voices && this.voices[team];
    if (!voice) return;
    const out = voice.g;
    const vol = 0.30 * (0.35 + Math.min(1, speed / 7) * 0.75);
    const jitter = 0.9 + Math.random() * 0.25;

    const src = ctx.createBufferSource();
    src.buffer = this.noise;
    src.playbackRate.value = jitter;
    const bp = ctx.createBiquadFilter();
    bp.type = 'bandpass';
    bp.frequency.value = 1500 * jitter;
    bp.Q.value = 1.2;
    const g = ctx.createGain();
    g.gain.setValueAtTime(0.0001, when);
    g.gain.linearRampToValueAtTime(vol, when + 0.004);
    g.gain.exponentialRampToValueAtTime(0.0005, when + 0.085);
    src.connect(bp); bp.connect(g); g.connect(out);
    src.start(when);
    src.stop(when + 0.12);

    const osc = ctx.createOscillator();
    osc.type = 'sine';
    osc.frequency.setValueAtTime(150 * jitter, when);
    osc.frequency.exponentialRampToValueAtTime(58, when + 0.075);
    const og = ctx.createGain();
    og.gain.setValueAtTime(vol * 0.85, when);
    og.gain.exponentialRampToValueAtTime(0.0005, when + 0.09);
    osc.connect(og); og.connect(out);
    osc.start(when);
    osc.stop(when + 0.11);

    this.count.hoofs++;
  }

  /* 카운트다운 비프 (n = 3,2,1) */
  beep(n) {
    if (!this.ctx) return;
    const ctx = this.ctx, t = ctx.currentTime + 0.01;
    const osc = ctx.createOscillator();
    osc.type = 'triangle';
    const f = n >= 2 ? 620 : 760;
    osc.frequency.setValueAtTime(f, t);
    const g = ctx.createGain();
    g.gain.setValueAtTime(0.0001, t);
    g.gain.linearRampToValueAtTime(0.30, t + 0.008);
    g.gain.exponentialRampToValueAtTime(0.0004, t + 0.22);
    osc.connect(g); g.connect(this.sfx);
    osc.start(t); osc.stop(t + 0.25);
    this.count.beeps++;
  }

  /* 출발 신호 */
  go() {
    if (!this.ctx) return;
    const ctx = this.ctx, t = ctx.currentTime + 0.01;
    for (const [f, d] of [[880, 0], [1320, 0.06]]) {
      const osc = ctx.createOscillator();
      osc.type = 'square';
      osc.frequency.setValueAtTime(f, t + d);
      const g = ctx.createGain();
      g.gain.setValueAtTime(0.0001, t + d);
      g.gain.linearRampToValueAtTime(0.22, t + d + 0.01);
      g.gain.exponentialRampToValueAtTime(0.0004, t + d + 0.34);
      osc.connect(g); g.connect(this.sfx);
      osc.start(t + d); osc.stop(t + d + 0.4);
    }
    // 짧은 휘슬 노이즈
    const src = ctx.createBufferSource();
    src.buffer = this.noise;
    src.playbackRate.value = 1.6;
    const hp = ctx.createBiquadFilter();
    hp.type = 'highpass';
    hp.frequency.value = 1800;
    const g2 = ctx.createGain();
    g2.gain.setValueAtTime(0.0001, t);
    g2.gain.linearRampToValueAtTime(0.12, t + 0.02);
    g2.gain.exponentialRampToValueAtTime(0.0004, t + 0.4);
    src.connect(hp); hp.connect(g2); g2.connect(this.sfx);
    src.start(t); src.stop(t + 0.45);
    this.count.gos++;
  }

  /* 우승 팡파레 (짧은 트럼펫 아르페지오 + 마지막 화음) */
  fanfare() {
    if (!this.ctx) return;
    const ctx = this.ctx;
    const t0 = ctx.currentTime + 0.05;
    const notes = [523.25, 659.25, 783.99, 1046.5];
    const dur = 0.16;
    notes.forEach((f, i) => {
      this._brass(f, t0 + i * 0.13, dur * (i === 3 ? 1.4 : 1), 0.16);
    });
    // 마지막 화음
    const chordAt = t0 + 0.62;
    [523.25, 659.25, 783.99, 1046.5].forEach((f) => this._brass(f, chordAt, 1.15, 0.10));
    // 베이스 드럼
    const osc = ctx.createOscillator();
    osc.type = 'sine';
    osc.frequency.setValueAtTime(120, t0);
    osc.frequency.exponentialRampToValueAtTime(45, t0 + 0.35);
    const g = ctx.createGain();
    g.gain.setValueAtTime(0.28, t0);
    g.gain.exponentialRampToValueAtTime(0.0005, t0 + 0.5);
    osc.connect(g); g.connect(this.sfx);
    osc.start(t0); osc.stop(t0 + 0.55);
    // 반짝임
    const src = ctx.createBufferSource();
    src.buffer = this.noise;
    src.playbackRate.value = 2.2;
    const bp = ctx.createBiquadFilter();
    bp.type = 'bandpass';
    bp.frequency.value = 5200;
    bp.Q.value = 0.8;
    const ng = ctx.createGain();
    ng.gain.setValueAtTime(0.09, chordAt);
    ng.gain.exponentialRampToValueAtTime(0.0003, chordAt + 1.1);
    src.connect(bp); bp.connect(ng); ng.connect(this.sfx);
    src.start(chordAt); src.stop(chordAt + 1.2);
    this.count.fanfares++;
  }

  _brass(freq, when, dur, vol) {
    const ctx = this.ctx;
    const osc = ctx.createOscillator();
    osc.type = 'sawtooth';
    osc.frequency.setValueAtTime(freq, when);
    const lp = ctx.createBiquadFilter();
    lp.type = 'lowpass';
    lp.frequency.setValueAtTime(1200, when);
    lp.frequency.linearRampToValueAtTime(3200, when + 0.06);
    lp.Q.value = 0.9;
    const g = ctx.createGain();
    g.gain.setValueAtTime(0.0001, when);
    g.gain.linearRampToValueAtTime(vol, when + 0.02);
    g.gain.exponentialRampToValueAtTime(vol * 0.6, when + dur * 0.6);
    g.gain.exponentialRampToValueAtTime(0.0004, when + dur + 0.12);
    osc.connect(lp); lp.connect(g); g.connect(this.sfx);
    // 살짝 떨림
    const lfo = ctx.createOscillator();
    lfo.frequency.value = 5.5;
    const lfoG = ctx.createGain();
    lfoG.gain.value = 4;
    lfo.connect(lfoG); lfoG.connect(osc.frequency);
    osc.start(when); lfo.start(when);
    osc.stop(when + dur + 0.15); lfo.stop(when + dur + 0.15);
  }

  reset() {
    this.running = false;
    this._setHoofGain(0);
  }
}

