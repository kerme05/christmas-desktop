/* Christmas Desktop Web Demo — 60fps Canvas, SpringPhysics, Window Snow Physics & Pomodoro */
(function () {
  "use strict";

  // =========================================================================
  // 1. Unified 60fps Damped Spring Physics & Color/Easing Primitives
  // =========================================================================
  const SPRING_MORPH = [300.0, 24.5];
  const SPRING_POP = [420.0, 29.0];
  const SPRING_SLIDE = [380.0, 29.0];
  const SPRING_SQUASH = [360.0, 16.5];

  function clamp(v, lo, hi) {
    return v < lo ? lo : v > hi ? hi : v;
  }

  function lerp(a, b, t) {
    return a + (b - a) * t;
  }

  function easeOutCubic(t) {
    const u = 1.0 - clamp(t, 0.0, 1.0);
    return 1.0 - u * u * u;
  }

  function easeInCubic(t) {
    const u = clamp(t, 0.0, 1.0);
    return u * u * u;
  }

  function rgba(r, g, b, a) {
    return `rgba(${Math.round(r)}, ${Math.round(g)}, ${Math.round(b)}, ${clamp(a, 0, 1).toFixed(3)})`;
  }

  function lerpRgba(c1, c2, t) {
    const u = clamp(t, 0, 1);
    return rgba(
      lerp(c1[0], c2[0], u),
      lerp(c1[1], c2[1], u),
      lerp(c1[2], c2[2], u),
      lerp(c1[3], c2[3], u)
    );
  }

  class SpringPhysics {
    constructor(value = 0, target = 0, stiffness = 300, damping = 24.5, precision = 1e-3) {
      this.value = value;
      this.target = target;
      this.velocity = 0;
      this.stiffness = stiffness;
      this.damping = damping;
      this.precision = precision;
    }

    setTarget(t) {
      this.target = t;
    }

    impulse(dv) {
      this.velocity += dv;
    }

    snap(v) {
      this.value = v;
      this.target = v;
      this.velocity = 0;
    }

    isSettled() {
      return (
        Math.abs(this.value - this.target) < this.precision &&
        Math.abs(this.velocity) < this.precision * 12
      );
    }

    step(dt) {
      const safeDt = clamp(dt, 0, 0.05);
      if (safeDt <= 0 || this.isSettled()) {
        if (this.isSettled()) {
          this.value = this.target;
          this.velocity = 0;
        }
        return this.value;
      }
      const maxSub = 1 / 120;
      let rem = safeDt;
      while (rem > 1e-7) {
        const h = Math.min(rem, maxSub);
        const acc = -this.stiffness * (this.value - this.target) - this.damping * this.velocity;
        this.velocity += acc * h;
        this.value += this.velocity * h;
        rem -= h;
      }
      if (this.isSettled()) {
        this.value = this.target;
        this.velocity = 0;
      }
      return this.value;
    }
  }

  class WormStretchSpring {
    constructor(start = 0, end = 0) {
      this.startSp = new SpringPhysics(start, start, 520, 30);
      this.endSp = new SpringPhysics(end, end, 280, 23);
    }

    get span() {
      return [this.startSp.value, this.endSp.value];
    }

    setSpan(start, end, snap = false) {
      if (snap) {
        this.startSp.snap(start);
        this.endSp.snap(end);
        return;
      }
      const prevMid = 0.5 * (this.startSp.value + this.endSp.value);
      const nextMid = 0.5 * (start + end);
      if (nextMid >= prevMid) {
        this.endSp.stiffness = 520;
        this.endSp.damping = 30;
        this.startSp.stiffness = 280;
        this.startSp.damping = 23;
      } else {
        this.startSp.stiffness = 520;
        this.startSp.damping = 30;
        this.endSp.stiffness = 280;
        this.endSp.damping = 23;
      }
      this.startSp.setTarget(start);
      this.endSp.setTarget(end);
    }

    step(dt) {
      return [this.startSp.step(dt), this.endSp.step(dt)];
    }

    isSettled() {
      return this.startSp.isSettled() && this.endSp.isSettled();
    }
  }

  class SafeTriangleGuard {
    constructor(maxSamples = 6) {
      this.samples = [];
      this.maxSamples = maxSamples;
      this.holdStart = null;
    }

    record(x, y, nowSec) {
      this.samples.push({ x, y, t: nowSec });
      if (this.samples.length > this.maxSamples) this.samples.shift();
    }

    reset() {
      this.samples = [];
      this.holdStart = null;
    }

    static pointInTriangle(px, py, ax, ay, bx, by, cx, cy) {
      const sign = (x1, y1, x2, y2, x3, y3) => (x1 - x3) * (y2 - y3) - (x2 - x3) * (y1 - y3);
      const d1 = sign(px, py, ax, ay, bx, by);
      const d2 = sign(px, py, bx, by, cx, cy);
      const d3 = sign(px, py, cx, cy, ax, ay);
      const hasNeg = d1 < -1e-5 || d2 < -1e-5 || d3 < -1e-5;
      const hasPos = d1 > 1e-5 || d2 > 1e-5 || d3 > 1e-5;
      return !(hasNeg && hasPos);
    }

    shouldHold(curX, curY, subRect, nowSec, maxHold = 0.30) {
      if (!subRect || subRect.width <= 0) return false;
      if (curX >= subRect.left && curX <= subRect.right && curY >= subRect.top && curY <= subRect.bottom) {
        this.holdStart = null;
        return false;
      }
      if (!this.samples.length) return false;
      let anchor = null;
      for (const s of this.samples) {
        const age = nowSec - s.t;
        if (age >= 0.04 && age <= 0.22 && (s.x < subRect.left || s.x > subRect.right)) {
          anchor = s;
          break;
        }
      }
      if (!anchor) anchor = this.samples.find((s) => s.x < subRect.left || s.x > subRect.right) || this.samples[0];
      if (nowSec - this.samples[this.samples.length - 1].t > maxHold) {
        this.holdStart = null;
        return false;
      }
      const nearX = anchor.x <= subRect.left ? subRect.left : anchor.x >= subRect.right ? subRect.right : Math.abs(anchor.x - subRect.left) <= Math.abs(anchor.x - subRect.right) ? subRect.left : subRect.right;
      const inside = SafeTriangleGuard.pointInTriangle(curX, curY, anchor.x, anchor.y, nearX, subRect.top - 8, nearX, subRect.bottom + 8);
      if (!inside) {
        this.holdStart = null;
        return false;
      }
      if (this.holdStart == null) this.holdStart = nowSec;
      if (nowSec - this.holdStart > maxHold) {
        this.holdStart = null;
        return false;
      }
      return true;
    }
  }

  class IntentTooltipTracker {
    constructor() {
      this.activeKey = null;
      this.dwell = 0;
      this.coolLeft = 0;
      this.hasCursor = false;
      this.prevX = 0;
      this.prevY = 0;
      this.cxInit = false;
      this.opSpring = new SpringPhysics(0, 0, SPRING_POP[0], SPRING_POP[1]);
      this.cxSpring = new SpringPhysics(0, 0, SPRING_SLIDE[0], SPRING_SLIDE[1]);
      this.ySpring = new SpringPhysics(0, 0, SPRING_SLIDE[0], SPRING_SLIDE[1]);
    }

    reset() {
      this.activeKey = null;
      this.dwell = 0;
      this.coolLeft = 0;
      this.cxInit = false;
      this.opSpring.snap(0);
    }

    update(targetKey, targetCx, targetY, cursorX, cursorY, dt) {
      const safeDt = clamp(dt, 0.0001, 0.05);
      const speed = this.hasCursor ? Math.hypot(cursorX - this.prevX, cursorY - this.prevY) / safeDt : 0;
      this.prevX = cursorX;
      this.prevY = cursorY;
      this.hasCursor = true;

      if (!targetKey) {
        this.dwell = 0;
        if (this.coolLeft > 0) this.coolLeft = Math.max(0, this.coolLeft - safeDt);
        this.opSpring.setTarget(0);
        if (this.opSpring.value < 0.03 && this.coolLeft <= 0) this.activeKey = null;
      } else {
        const warm = this.activeKey !== null || this.coolLeft > 0;
        if (warm) {
          const wasHidden = this.activeKey === null;
          this.activeKey = targetKey;
          this.coolLeft = 0.5;
          this.opSpring.setTarget(1);
          if (!this.cxInit || wasHidden) {
            this.cxSpring.snap(targetCx);
            this.ySpring.snap(targetY);
            this.cxInit = true;
          } else {
            this.cxSpring.setTarget(targetCx);
            this.ySpring.setTarget(targetY);
          }
        } else if (speed < 85) {
          this.dwell += safeDt;
          if (this.dwell >= 0.09) {
            this.activeKey = targetKey;
            this.coolLeft = 0.5;
            this.opSpring.setTarget(1);
            this.cxSpring.snap(targetCx);
            this.ySpring.snap(targetY);
            this.cxInit = true;
          }
        } else {
          this.dwell = Math.max(0, this.dwell - safeDt * 2);
        }
      }
      const op = clamp(this.opSpring.step(safeDt), 0, 1);
      const cx = this.cxSpring.step(safeDt);
      const cy = this.ySpring.step(safeDt);
      return { key: op > 0.02 ? this.activeKey : null, opacity: op, cx, y: cy };
    }
  }

  function evalSafeArithmetic(expr) {
    const cleaned = String(expr || "").replace(/\s+/g, "");
    if (!cleaned || !/^[\d.+\-*/()]+$/.test(cleaned)) return null;
    const tokens = cleaned.match(/\d+(?:\.\d+)?|[+\-*/()]/g);
    if (!tokens || tokens.join("") !== cleaned) return null;
    let idx = 0;
    function parseExpr() {
      let val = parseTerm();
      while (idx < tokens.length && (tokens[idx] === "+" || tokens[idx] === "-")) {
        const op = tokens[idx++];
        const r = parseTerm();
        val = op === "+" ? val + r : val - r;
      }
      return val;
    }
    function parseTerm() {
      let val = parseFactor();
      while (idx < tokens.length && (tokens[idx] === "*" || tokens[idx] === "/")) {
        const op = tokens[idx++];
        const r = parseFactor();
        if (op === "/" && Math.abs(r) < 1e-9) throw new Error("div0");
        val = op === "*" ? val * r : val / r;
      }
      return val;
    }
    function parseFactor() {
      if (tokens[idx] === "+" || tokens[idx] === "-") {
        const op = tokens[idx++];
        return (op === "-" ? -1 : 1) * parseFactor();
      }
      if (tokens[idx] === "(") {
        idx++;
        const v = parseExpr();
        if (tokens[idx] !== ")") throw new Error("paren");
        idx++;
        return v;
      }
      const n = Number(tokens[idx++]);
      if (!Number.isFinite(n)) throw new Error("nan");
      return n;
    }
    try {
      const res = parseExpr();
      return idx === tokens.length && Number.isFinite(res) ? res : null;
    } catch {
      return null;
    }
  }

  function roundRectPath(ctx, x, y, w, h, r) {
    const rr = Math.min(r, w * 0.5, h * 0.5);
    ctx.beginPath();
    ctx.moveTo(x + rr, y);
    ctx.arcTo(x + w, y, x + w, y + h, rr);
    ctx.arcTo(x + w, y + h, x, y + h, rr);
    ctx.arcTo(x, y + h, x, y, rr);
    ctx.arcTo(x, y, x + w, y, rr);
    ctx.closePath();
  }

  function drawSoftShadow(ctx, x, y, w, h, r, opacityMult = 1.0, maxSpread = 14, yOffset = 3.2) {
    const op = clamp(opacityMult, 0, 1);
    if (op <= 0.02) return;
    const layers = [
      [1.0, 1.0, 0.015],
      [0.78, 0.85, 0.024],
      [0.58, 0.68, 0.036],
      [0.42, 0.52, 0.048],
      [0.25, 0.36, 0.06],
      [0.11, 0.18, 0.07],
    ];
    ctx.save();
    for (const [sf, yf, ba] of layers) {
      const sp = maxSpread * sf;
      const dy = yOffset * yf;
      ctx.fillStyle = rgba(15, 23, 42, ba * op);
      roundRectPath(ctx, x - sp, y - sp + dy, w + sp * 2, h + sp * 2, r + sp * 0.45);
      ctx.fill();
    }
    ctx.restore();
  }

  class OdometerDisplay {
    constructor(initialText = "25:00") {
      this.text = "";
      this.slots = [];
      this.setText(initialText, false);
    }

    setText(text, animate = true, direction = 1) {
      const next = String(text);
      const dirSign = direction < 0 ? -1 : 1;
      if (next === this.text && this.slots.length === next.length) return;
      if (!animate || next.length !== this.text.length || !this.slots.length) {
        this.slots = [...next].map((ch) => ({
          prev: ch,
          curr: ch,
          dir: dirSign,
          spring: new SpringPhysics(1, 1, SPRING_SLIDE[0], SPRING_SLIDE[1]),
        }));
        this.text = next;
        return;
      }
      for (let i = 0; i < next.length; i++) {
        const ch = next[i];
        const s = this.slots[i];
        if (s.curr === ch) continue;
        if (/\d/.test(ch) || /\d/.test(s.curr)) {
          s.prev = s.curr;
          s.curr = ch;
          s.dir = dirSign;
          s.spring.snap(0);
          s.spring.setTarget(1);
        } else {
          s.prev = ch;
          s.curr = ch;
          s.dir = dirSign;
          s.spring.snap(1);
        }
      }
      this.text = next;
    }

    update(dt) {
      let busy = false;
      for (const s of this.slots) {
        if (!s.spring.isSettled()) {
          s.spring.step(dt);
          busy = true;
        }
      }
      return busy;
    }

    paint(ctx, cx, cy, h, font, colorTuple, alphaMult = 1, rollDist = 7) {
      if (!this.slots.length || alphaMult <= 0.02) return;
      ctx.save();
      ctx.font = font;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      let digitAdv = 10;
      for (let d = 0; d <= 9; d++) {
        digitAdv = Math.max(digitAdv, ctx.measureText(String(d)).width);
      }
      const colonAdv = Math.max(5, ctx.measureText(":").width);
      const widths = this.slots.map((s) => (/\d/.test(s.curr) ? digitAdv : s.curr === ":" ? colonAdv : ctx.measureText(s.curr).width));
      const totalW = widths.reduce((a, b) => a + b, 0);
      let x = cx - totalW * 0.5;

      for (let i = 0; i < this.slots.length; i++) {
        const s = this.slots[i];
        const w = widths[i];
        const sx = x + w * 0.5;
        const p = s.spring.value;
        if (s.spring.isSettled() || s.prev === s.curr) {
          ctx.fillStyle = rgba(colorTuple[0], colorTuple[1], colorTuple[2], colorTuple[3] * alphaMult);
          ctx.fillText(s.curr, sx, cy);
        } else {
          ctx.save();
          ctx.beginPath();
          ctx.rect(x - 1, cy - h * 0.5, w + 2, h);
          ctx.clip();
          const dir = s.dir || 1;
          const outA = clamp(1 - p, 0, 1) * alphaMult;
          if (outA > 0.02) {
            ctx.fillStyle = rgba(colorTuple[0], colorTuple[1], colorTuple[2], colorTuple[3] * outA);
            ctx.fillText(s.prev, sx, cy - p * rollDist * dir);
          }
          const inA = clamp(p, 0, 1) * alphaMult;
          if (inA > 0.02) {
            ctx.fillStyle = rgba(colorTuple[0], colorTuple[1], colorTuple[2], colorTuple[3] * inA);
            ctx.fillText(s.curr, sx, cy + (1 - p) * rollDist * dir);
          }
          ctx.restore();
        }
        x += w;
      }
      ctx.restore();
    }
  }

  // =========================================================================
  // 2. Constants, Notes, Lights & WebAudio Gentle SFX
  // =========================================================================
  const DEFAULT_GIFT_NOTES = [
    "热可可已就位，今天也辛苦啦 ☕",
    "检测到认真生活，奖励一颗冬日好运星 ✨",
    "窗外雪落得很慢，但好心情已经签收 ❄️",
    "圣诞树说：你今天的专注值已经满格 🎄",
    "别忘了伸个懒腰，肩膀也要过冬节~",
    "叮咚！一份来自驯鹿快递的小小惊喜 🦌",
    "把忙碌折叠起来，放进这个蝴蝶结里 🎀",
    "喝口温水，眨眨眼，屏幕外的世界也很温暖 💛",
    "如果今天有点累，就允许自己偷偷松口气吧 ☁️",
    "雪人刚刚悄悄给你比了个耶 ⛄",
    "祝你今天的代码一遍过，报表零返工 ✨",
    "冬夜很长，但手边的台灯一直亮着为你加油 🕯️",
    "正在打包一捧刚出炉的幸运雪花送给你 🌨️",
    "小提示：再忙也要按时吃饭哦 🍲",
    "今日宜：慢一点、暖一点、开心多一点 🧣",
    "刚刚路过的一片雪花，其实在给你点赞 👍",
    "圣诞老人备注：这位的愿望清单优先派送 📜",
    "允许自己偶尔放空五分钟，也是很好的休息 🌙",
    "愿你今晚的梦里也有温暖琥珀色的灯串 ✨",
    "辛苦啦！今天的你也在闪闪发光呢 🌟",
    "系统提示：检测到可爱人类，好运率 +99% 🎁",
    "手凉了的话，记得搓搓手再继续出发 🧤",
    "每一份微小坚持，都会在冬天悄悄开花 🌸",
    "哪怕只是完成一件小事，也值得一个小礼盒 🎉",
    "祝你岁岁常欢愉，万事皆顺意 🔔",
  ];

  const DEFAULT_TREE_LIGHTS = {
    star: { u: 0.4972, v: 0.0736, radius: 0.065 },
    bulbs: [
      { u: 0.2887, v: 0.3374, radius: 0.036 },
      { u: 0.3539, v: 0.3645, radius: 0.036 },
      { u: 0.4662, v: 0.3555, radius: 0.036 },
      { u: 0.5502, v: 0.3219, radius: 0.036 },
      { u: 0.5988, v: 0.3518, radius: 0.036 },
      { u: 0.7049, v: 0.336, radius: 0.036 },
      { u: 0.2951, v: 0.491, radius: 0.036 },
      { u: 0.3719, v: 0.5229, radius: 0.036 },
      { u: 0.4052, v: 0.4229, radius: 0.036 },
      { u: 0.4488, v: 0.4608, radius: 0.036 },
      { u: 0.2841, v: 0.6257, radius: 0.036 },
      { u: 0.543, v: 0.6427, radius: 0.036 },
      { u: 0.5473, v: 0.5472, radius: 0.036 },
      { u: 0.6543, v: 0.6229, radius: 0.036 },
      { u: 0.7596, v: 0.6254, radius: 0.036 },
      { u: 0.1451, v: 0.7733, radius: 0.036 },
      { u: 0.7642, v: 0.7774, radius: 0.036 },
      { u: 0.8612, v: 0.7711, radius: 0.036 },
      { u: 0.3786, v: 0.8264, radius: 0.036 },
      { u: 0.4733, v: 0.8452, radius: 0.036 },
      { u: 0.5618, v: 0.7812, radius: 0.036 },
      { u: 0.6954, v: 0.8383, radius: 0.036 },
    ],
  };

  class WebAudioSfx {
    constructor() {
      this.enabled = true;
      this.ctx = null;
    }

    _ensureCtx() {
      if (!this.enabled) return null;
      if (!this.ctx) {
        const Ctx = window.AudioContext || window.webkitAudioContext;
        if (!Ctx) return null;
        this.ctx = new Ctx();
      }
      if (this.ctx.state === "suspended") {
        this.ctx.resume().catch(() => {});
      }
      return this.ctx;
    }

    playChime() {
      const ctx = this._ensureCtx();
      if (!ctx) return;
      const now = ctx.currentTime;
      const notes = [659.25, 987.77, 1318.51, 1661.22];
      notes.forEach((freq, idx) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "sine";
        osc.frequency.setValueAtTime(freq, now + idx * 0.045);
        gain.gain.setValueAtTime(0.0001, now + idx * 0.045);
        gain.gain.exponentialRampToValueAtTime(0.065 / (idx + 1), now + idx * 0.045 + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.0001, now + idx * 0.045 + 0.65);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(now + idx * 0.045);
        osc.stop(now + idx * 0.045 + 0.7);
      });
    }

    playShakeSnow() {
      const ctx = this._ensureCtx();
      if (!ctx) return;
      const len = Math.floor(ctx.sampleRate * 0.35);
      const buf = ctx.createBuffer(1, len, ctx.sampleRate);
      const ch = buf.getChannelData(0);
      for (let i = 0; i < len; i++) {
        ch[i] = (Math.random() * 2 - 1) * Math.exp(-i / (ctx.sampleRate * 0.14));
      }
      const src = ctx.createBufferSource();
      src.buffer = buf;
      const filter = ctx.createBiquadFilter();
      filter.type = "bandpass";
      filter.frequency.value = 2600;
      filter.Q.value = 1.1;
      const gain = ctx.createGain();
      gain.gain.value = 0.12;
      src.connect(filter);
      filter.connect(gain);
      gain.connect(ctx.destination);
      src.start();
    }
  }

  class WebAudioSoundscape {
    constructor(sfx) {
      this.sfx = sfx;
      this.volumes = { fireplace: 0, wind: 0, musicbox: 0 };
      this.autoWithFocus = true;
      this.previewActive = false;
      this.envelope = 0;
      this.started = false;
      this.nodes = null;
      this.masterGain = null;
    }

    _ensureStarted() {
      const ctx = this.sfx._ensureCtx();
      if (!ctx) return false;
      if (this.started && this.masterGain) return true;

      const sr = ctx.sampleRate;
      const master = ctx.createGain();
      master.gain.value = 0;
      master.connect(ctx.destination);
      this.masterGain = master;

      const makeBuffer = (secs, genFn) => {
        const len = Math.floor(sr * secs);
        const buf = ctx.createBuffer(1, len, sr);
        const data = buf.getChannelData(0);
        genFn(data, len, sr);
        // Smooth 0.12s crossfade loop seam
        const cf = Math.floor(sr * 0.12);
        for (let i = 0; i < cf; i++) {
          const u = i / cf;
          data[i] = data[i] * u + data[len - cf + i] * (1 - u);
        }
        return buf;
      };

      // 1. Fireplace crackle + warm low rumble
      const fireBuf = makeBuffer(4.0, (d, len) => {
        let lp = 0;
        let popAmp = 0;
        for (let i = 0; i < len; i++) {
          const w = Math.random() * 2 - 1;
          lp = lp * 0.94 + w * 0.06;
          if (Math.random() < 0.0028) popAmp = 0.45 + Math.random() * 0.45;
          popAmp *= 0.994;
          d[i] = clamp(lp * 2.2 + w * popAmp * 0.35, -0.9, 0.9);
        }
      });

      // 2. Soft winter wind
      const windBuf = makeBuffer(5.0, (d, len) => {
        let lp = 0;
        for (let i = 0; i < len; i++) {
          const w = Math.random() * 2 - 1;
          lp = lp * 0.985 + w * 0.015;
          const swell = 0.65 + 0.35 * Math.sin((i / len) * Math.PI * 2);
          d[i] = clamp(lp * 3.5 * swell, -0.85, 0.85);
        }
      });

      // 3. Musicbox pentatonic chime loop
      const boxBuf = makeBuffer(6.0, (d, len, rate) => {
        const notes = [1046.5, 1318.5, 1567.98, 1975.53, 1760.0, 1318.5, 1174.66, 1567.98];
        const stepSamples = Math.floor(len / notes.length);
        notes.forEach((freq, idx) => {
          const start = idx * stepSamples;
          for (let j = 0; j < Math.floor(rate * 1.4); j++) {
            const p = (start + j) % len;
            const t = j / rate;
            const env = Math.exp(-t * 3.4) * (1 - Math.exp(-t * 95));
            d[p] += Math.sin(2 * Math.PI * freq * t) * 0.24 * env;
          }
        });
      });

      const attachTrack = (buf, filterType, freq) => {
        const src = ctx.createBufferSource();
        src.buffer = buf;
        src.loop = true;
        const flt = ctx.createBiquadFilter();
        flt.type = filterType;
        flt.frequency.value = freq;
        const gn = ctx.createGain();
        gn.gain.value = 0;
        src.connect(flt);
        flt.connect(gn);
        gn.connect(master);
        src.start();
        return gn;
      };

      this.nodes = {
        fireplace: attachTrack(fireBuf, "lowpass", 1100),
        wind: attachTrack(windBuf, "bandpass", 520),
        musicbox: attachTrack(boxBuf, "lowpass", 4200),
      };
      this.started = true;
      return true;
    }

    setVolume(track, vol01) {
      if (!(track in this.volumes)) return;
      this.volumes[track] = clamp(vol01, 0, 1);
      if (vol01 > 0.01 && (this.previewActive || !this.autoWithFocus)) {
        this._ensureStarted();
      }
    }

    setPreview(active) {
      this.previewActive = Boolean(active);
      if (this.previewActive) this._ensureStarted();
    }

    update(dt, focusRunning, snoozed) {
      const hasVol = this.volumes.fireplace > 0.01 || this.volumes.wind > 0.01 || this.volumes.musicbox > 0.01;
      let targetEnv = 0;
      if (this.sfx.enabled && !snoozed && hasVol) {
        if (this.previewActive || !this.autoWithFocus || focusRunning) targetEnv = 1;
      }
      if (targetEnv > 0 && !this.started) {
        this._ensureStarted();
      }
      const speed = targetEnv > this.envelope ? 2.4 : 3.2;
      this.envelope += (targetEnv - this.envelope) * Math.min(1, dt * speed);
      if (Math.abs(this.envelope - targetEnv) < 0.002) this.envelope = targetEnv;

      if (this.nodes && this.masterGain && this.sfx.ctx) {
        const now = this.sfx.ctx.currentTime;
        this.masterGain.gain.setTargetAtTime(clamp(this.envelope, 0, 1), now, 0.06);
        this.nodes.fireplace.gain.setTargetAtTime(this.volumes.fireplace * 0.24, now, 0.05);
        this.nodes.wind.gain.setTargetAtTime(this.volumes.wind * 0.22, now, 0.05);
        this.nodes.musicbox.gain.setTargetAtTime(this.volumes.musicbox * 0.26, now, 0.05);
      }
    }
  }

  class DaylightAtmosphere {
    constructor(enabled = true) {
      this.enabled = Boolean(enabled);
    }

    _smoothstep(t) {
      const u = clamp(t, 0, 1);
      return u * u * (3 - 2 * u);
    }

    evaluate(date = new Date()) {
      if (!this.enabled) return { glowMult: 1.0, warmMult: 1.0, snowAlpha: 1.0, phase: "constant" };
      const hour = date.getHours() + date.getMinutes() / 60 + date.getSeconds() / 3600;
      const day = [0.55, 0.42, 0.92];
      const night = [1.08, 1.15, 1.0];
      if (hour >= 8 && hour < 16.5) return { glowMult: day[0], warmMult: day[1], snowAlpha: day[2], phase: "day" };
      if (hour >= 16.5 && hour < 19.5) {
        const t = this._smoothstep((hour - 16.5) / 3);
        return { glowMult: lerp(day[0], night[0], t), warmMult: lerp(day[1], night[1], t), snowAlpha: lerp(day[2], night[2], t), phase: "dusk" };
      }
      if (hour >= 5.5 && hour < 8) {
        const t = this._smoothstep((hour - 5.5) / 2.5);
        return { glowMult: lerp(night[0], day[0], t), warmMult: lerp(night[1], day[1], t), snowAlpha: lerp(night[2], day[2], t), phase: "dawn" };
      }
      return { glowMult: night[0], warmMult: night[1], snowAlpha: night[2], phase: "night" };
    }
  }

  class ReindeerSleigh {
    constructor(enabled = true) {
      this.enabled = Boolean(enabled);
      this.active = false;
      this.elapsed = 0;
      this.dur = 8.5;
      this.x = -200;
      this.y = 92;
      this.sparkles = [];
      this.lastSlot = "";
      this.trailAccum = 0;
    }

    triggerFlyby() {
      this.active = true;
      this.elapsed = 0;
      this.x = -200;
      this.y = 92;
      this.trailAccum = 0;
      this.sparkles = [];
    }

    update(dt, w, h) {
      const now = new Date();
      if (this.enabled && !this.active) {
        const isEve = now.getMonth() === 11 && (now.getDate() === 24 || now.getDate() === 25);
        const slot = `${now.getMonth()}-${now.getDate()}-${now.getHours()}-${isEve ? (now.getMinutes() >= 30 ? 30 : 0) : 0}`;
        if ((now.getMinutes() === 0 || (isEve && now.getMinutes() === 30)) && now.getSeconds() <= 4 && this.lastSlot !== slot) {
          this.lastSlot = slot;
          this.triggerFlyby();
        }
      }

      for (let i = this.sparkles.length - 1; i >= 0; i--) {
        const sp = this.sparkles[i];
        sp.life -= dt;
        if (sp.life <= 0) {
          this.sparkles.splice(i, 1);
          continue;
        }
        sp.vy += 26 * dt;
        sp.x += sp.vx * dt;
        sp.y += sp.vy * dt;
      }

      if (!this.active) return;
      this.elapsed += dt;
      const p = clamp(this.elapsed / this.dur, 0, 1);
      this.x = lerp(-200, w + 240, p);
      const baseY = clamp(h * 0.115, 62, 134);
      this.y = baseY + Math.sin(p * Math.PI * 2.4) * clamp(h * 0.018, 10, 22);

      this.trailAccum += dt;
      while (this.trailAccum >= 0.032) {
        this.trailAccum -= 0.032;
        if (this.sparkles.length < 150) {
          const life = 0.55 + Math.random() * 0.6;
          this.sparkles.push({
            x: this.x - 18 + (Math.random() - 0.5) * 14,
            y: this.y + (Math.random() - 0.5) * 10,
            vx: -38 - Math.random() * 30,
            vy: -4 + Math.random() * 20,
            size: 1.5 + Math.random() * 2.2,
            life,
            maxLife: life,
            phase: Math.random() * Math.PI * 2,
          });
        }
      }
      if (this.elapsed >= this.dur) {
        this.active = false;
      }
    }

    paint(ctx, glowMult = 1) {
      if (!this.active && !this.sparkles.length) return;
      ctx.save();
      for (const sp of this.sparkles) {
        const f = clamp(sp.life / sp.maxLife, 0, 1);
        const tw = 0.65 + 0.35 * Math.sin(this.elapsed * 9 + sp.phase);
        const a = f * tw * clamp(0.75 + glowMult * 0.25, 0.45, 1);
        const r = sp.size * (0.7 + 0.5 * f);
        const g = ctx.createRadialGradient(sp.x, sp.y, 0.3, sp.x, sp.y, r * 2.6);
        g.addColorStop(0, rgba(255, 246, 196, 0.85 * a));
        g.addColorStop(1, "rgba(255, 200, 92, 0)");
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(sp.x, sp.y, r * 2.6, 0, Math.PI * 2);
        ctx.fill();
      }
      if (this.active) {
        const p = clamp(this.elapsed / this.dur, 0, 1);
        const fade = Math.min(clamp(p / 0.12, 0, 1), clamp((1 - p) / 0.12, 0, 1));
        const alpha = fade * clamp(0.74 + glowMult * 0.24, 0.45, 0.96);
        const slope = Math.cos(p * Math.PI * 2.4) * 0.08;
        ctx.translate(this.x, this.y);
        ctx.rotate(slope);
        ctx.globalAlpha = alpha;
        // Soft sleigh aura
        const hg = ctx.createRadialGradient(20, -4, 4, 20, -4, 72);
        hg.addColorStop(0, "rgba(255, 224, 138, 0.25)");
        hg.addColorStop(1, "rgba(255, 205, 96, 0)");
        ctx.fillStyle = hg;
        ctx.beginPath();
        ctx.arc(20, -4, 72, 0, Math.PI * 2);
        ctx.fill();

        // Runner + sleigh body
        ctx.strokeStyle = "#fde6b0";
        ctx.lineWidth = 1.8;
        ctx.beginPath();
        ctx.moveTo(-40, 8);
        ctx.quadraticCurveTo(-45, 1, -36, -1);
        ctx.moveTo(-42, 8);
        ctx.bezierCurveTo(-18, 12, -2, 11, 8, 5);
        ctx.stroke();

        ctx.fillStyle = "#2b1c1c";
        ctx.strokeStyle = "#f9d682";
        ctx.lineWidth = 1.25;
        ctx.beginPath();
        ctx.moveTo(-36, 4);
        ctx.quadraticCurveTo(-39, -10, -24, -7);
        ctx.quadraticCurveTo(-10, -4, -3, -9);
        ctx.quadraticCurveTo(3, -10, 4, 3);
        ctx.lineTo(-30, 6);
        ctx.closePath();
        ctx.fill();
        ctx.stroke();

        // 3 Antlered Reindeer
        ctx.strokeStyle = "rgba(255, 232, 168, 0.65)";
        ctx.lineWidth = 0.9;
        ctx.beginPath();
        ctx.moveTo(4, -2);
        ctx.lineTo(106, -4);
        ctx.stroke();

        const offsets = [[34, 1], [66, -1], [98, -3]];
        offsets.forEach(([dx, dy], idx) => {
          const gallop = Math.sin(this.elapsed * 12 + idx * 1.1) * 4;
          ctx.save();
          ctx.translate(dx, dy);
          ctx.fillStyle = "#2b1c1c";
          ctx.strokeStyle = "#f6d484";
          ctx.lineWidth = 1.1;
          ctx.beginPath();
          ctx.ellipse(0, 0, 8.5, 4.4, -0.1, 0, Math.PI * 2);
          ctx.fill();
          ctx.stroke();
          ctx.beginPath();
          ctx.moveTo(6, -2);
          ctx.lineTo(10, -8);
          ctx.ellipse(11, -9, 3.8, 2.5, 0.2, 0, Math.PI * 2);
          ctx.fill();
          ctx.beginPath();
          ctx.moveTo(-5, 3); ctx.lineTo(-8 - gallop * 0.4, 9);
          ctx.moveTo(5, 3); ctx.lineTo(9 + gallop * 0.5, 8);
          ctx.stroke();
          // Antler
          ctx.beginPath();
          ctx.moveTo(10, -11); ctx.lineTo(8, -16);
          ctx.moveTo(9, -14); ctx.lineTo(12, -16);
          ctx.stroke();
          if (idx === 2) {
            ctx.fillStyle = "#ff4f5a";
            ctx.beginPath();
            ctx.arc(14.8, -8.5, 1.9, 0, Math.PI * 2);
            ctx.fill();
          }
          ctx.restore();
        });
      }
      ctx.restore();
    }
  }

  class CornerFrost {
    constructor(enabled = true) {
      this.enabled = Boolean(enabled);
      this.idleDelay = 12.0; // quicker for Web Demo interactive discovery
      this.idleSeconds = 0;
      this.prevCursor = null;
      this.mist = [];
      const specs = { top_left: [12, 78], top_right: [102, 168], bottom_left: [282, 348], bottom_right: [192, 258] };
      this.clusters = Object.entries(specs).map(([corner, [a0, a1]]) => {
        const branches = [];
        for (let i = 0; i < 6; i++) {
          const ang = (lerp(a0, a1, i / 5) * Math.PI) / 180;
          branches.push({ ang, len: 42 + ((i * 19) % 36) });
        }
        return { corner, growth: 0, branches };
      });
    }

    _origin(corner, w, h) {
      if (corner === "top_left") return [6, 6];
      if (corner === "top_right") return [w - 6, 6];
      if (corner === "bottom_left") return [6, h - 6];
      return [w - 6, h - 6];
    }

    update(dt, cx, cy, w, h) {
      for (let i = this.mist.length - 1; i >= 0; i--) {
        const m = this.mist[i];
        m.life -= dt;
        if (m.life <= 0) {
          this.mist.splice(i, 1);
          continue;
        }
        m.vy += 18 * dt;
        m.x += m.vx * dt;
        m.y += m.vy * dt;
      }
      if (!this.enabled) {
        this.idleSeconds = 0;
        this.clusters.forEach((c) => { c.growth = Math.max(0, c.growth - dt * 2.5); });
        return;
      }
      if (this.prevCursor) {
        if (Math.hypot(cx - this.prevCursor[0], cy - this.prevCursor[1]) < 4) this.idleSeconds += dt;
        else this.idleSeconds = 0;
      }
      this.prevCursor = [cx, cy];
      const canGrow = this.idleSeconds >= this.idleDelay;
      for (const cl of this.clusters) {
        const [ox, oy] = this._origin(cl.corner, w, h);
        const ix = ox + (cl.corner.includes("left") ? 34 : -34);
        const iy = oy + (cl.corner.includes("top") ? 34 : -34);
        if (Math.hypot(cx - ix, cy - iy) <= 95) {
          if (cl.growth > 0.12 && this.mist.length < 28) {
            this.mist.push({
              x: cx + (Math.random() - 0.5) * 24,
              y: cy + (Math.random() - 0.5) * 24,
              vx: (Math.random() - 0.5) * 28,
              vy: 14 + Math.random() * 20,
              r: 1.8 + Math.random() * 1.6,
              life: 0.45,
              maxLife: 0.45,
            });
          }
          cl.growth = Math.max(0, cl.growth - dt / 0.35);
        } else if (canGrow) {
          cl.growth = Math.min(1, cl.growth + dt / 7.5);
        }
      }
    }

    paint(ctx, w, h) {
      if (!this.clusters.some((c) => c.growth > 0.02) && !this.mist.length) return;
      ctx.save();
      for (const cl of this.clusters) {
        const g = clamp(cl.growth, 0, 1);
        if (g <= 0.02) continue;
        const [ox, oy] = this._origin(cl.corner, w, h);
        const a = 0.34 * easeOutCubic(g);
        const ix = ox + (cl.corner.includes("left") ? 20 : -20);
        const iy = oy + (cl.corner.includes("top") ? 20 : -20);
        const rg = ctx.createRadialGradient(ix, iy, 2, ix, iy, 74 * g + 14);
        rg.addColorStop(0, rgba(212, 238, 255, 0.28 * a));
        rg.addColorStop(1, "rgba(196, 228, 255, 0)");
        ctx.fillStyle = rg;
        ctx.beginPath();
        ctx.arc(ix, iy, 74 * g + 14, 0, Math.PI * 2);
        ctx.fill();

        ctx.strokeStyle = rgba(235, 248, 255, a);
        ctx.lineWidth = 1.25;
        ctx.lineCap = "round";
        for (const br of cl.branches) {
          const bl = br.len * g;
          const ex = ox + Math.cos(br.ang) * bl;
          const ey = oy + Math.sin(br.ang) * bl;
          ctx.beginPath();
          ctx.moveTo(ox, oy);
          ctx.lineTo(ex, ey);
          ctx.stroke();
          for (const frac of [0.42, 0.7]) {
            const bx = ox + Math.cos(br.ang) * (bl * frac);
            const by = oy + Math.sin(br.ang) * (bl * frac);
            const tl = 11 * g;
            for (const dAng of [-0.62, 0.62]) {
              ctx.beginPath();
              ctx.moveTo(bx, by);
              ctx.lineTo(bx + Math.cos(br.ang + dAng) * tl, by + Math.sin(br.ang + dAng) * tl);
              ctx.stroke();
            }
          }
        }
      }
      for (const m of this.mist) {
        const f = clamp(m.life / m.maxLife, 0, 1);
        ctx.fillStyle = rgba(230, 246, 255, 0.72 * f);
        ctx.beginPath();
        ctx.arc(m.x, m.y, m.r * (0.6 + 0.5 * f), 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();
    }
  }

  // =========================================================================
  // 3. Sprite Loader with Pixel Alpha Mask
  // =========================================================================
  class AssetSprite {
    constructor(src, fallbackW, fallbackH, featherBottomPx = 0) {
      this.src = src;
      this.width = fallbackW;
      this.height = fallbackH;
      this.loaded = false;
      this.img = new Image();
      this.alphaData = null;
      this.renderCanvas = null;

      this.img.onload = () => {
        this.width = this.img.naturalWidth || fallbackW;
        this.height = this.img.naturalHeight || fallbackH;
        this.loaded = true;
        this._prepareBuffers(featherBottomPx);
      };
      this.img.src = src;
    }

    _prepareBuffers(featherBottomPx) {
      const c = document.createElement("canvas");
      c.width = this.width;
      c.height = this.height;
      const g = c.getContext("2d", { willReadFrequently: true });
      g.drawImage(this.img, 0, 0);

      try {
        const imgData = g.getImageData(0, 0, this.width, this.height);
        const d = imgData.data;
        const mask = new Uint8Array(this.width * this.height);
        for (let i = 0; i < mask.length; i++) {
          mask[i] = d[i * 4 + 3];
        }
        this.alphaData = mask;

        if (featherBottomPx > 0) {
          const yStart = Math.max(0, this.height - featherBottomPx);
          for (let y = yStart; y < this.height; y++) {
            const fade = clamp((this.height - 1 - y) / featherBottomPx, 0, 1);
            for (let x = 0; x < this.width; x++) {
              const idx = (y * this.width + x) * 4 + 3;
              d[idx] = Math.round(d[idx] * fade);
            }
          }
          g.putImageData(imgData, 0, 0);
        }
        this.renderCanvas = c;
      } catch (_err) {
        // file:/// fallback without pixel readback
        this.alphaData = null;
        this.renderCanvas = this.img;
      }
    }

    isOpaque(relX, relY, drawW, drawH, threshold = 20) {
      if (relX < 0 || relY < 0 || relX > drawW || relY > drawH) return false;
      if (!this.alphaData) {
        const u = relX / Math.max(1, drawW);
        const v = relY / Math.max(1, drawH);
        const half = Math.max(0.14, v * 0.48);
        return Math.abs(u - 0.5) <= half;
      }
      const px = clamp(Math.floor((relX / Math.max(1, drawW)) * this.width), 0, this.width - 1);
      const py = clamp(Math.floor((relY / Math.max(1, drawH)) * this.height), 0, this.height - 1);
      return this.alphaData[py * this.width + px] > threshold;
    }

    sampleOpaquePoints(count = 48) {
      const pts = [];
      for (let i = 0; i < count * 3 && pts.length < count; i++) {
        const u = 0.14 + Math.random() * 0.72;
        const v = 0.14 + Math.random() * 0.72;
        if (this.isOpaque(u * 100, v * 100, 100, 100, 35)) {
          pts.push([u, v]);
        }
      }
      if (!pts.length) {
        for (let i = 0; i < count; i++) {
          const v = 0.2 + Math.random() * 0.65;
          const u = 0.5 + (Math.random() - 0.5) * v * 0.75;
          pts.push([u, v]);
        }
      }
      return pts;
    }

    draw(ctx, x, y, w, h) {
      if (!this.loaded) return;
      ctx.drawImage(this.renderCanvas || this.img, x, y, w, h);
    }
  }

  // =========================================================================
  // 4. Three-Layer Depth Snowfall Engine
  // =========================================================================
  const SNOW_COUNTS = { light: 95, medium: 190, heavy: 290, blizzard: 410 };
  const WIND_SPECS = {
    none: { mean: 0, amp: 0 },
    breeze: { mean: 18, amp: 14 },
    strong: { mean: 72, amp: 26 },
    gust: { mean: 56, amp: 68 },
  };

  class SnowEngine {
    constructor(w, h) {
      this.w = w;
      this.h = h;
      this.intensity = "medium";
      this.windMode = "breeze";
      this.paused = false;
      this.t = 0;
      this.currentWind = 18;
      this.particles = [];
      this.rebuild(true);
    }

    resize(w, h) {
      this.w = Math.max(200, w);
      this.h = Math.max(200, h);
    }

    setIntensity(mode) {
      if (!SNOW_COUNTS[mode]) return;
      this.intensity = mode;
      this.rebuild(false);
    }

    setWindMode(mode) {
      if (WIND_SPECS[mode]) this.windMode = mode;
    }

    _spawnFlake(randomY) {
      const r = Math.random();
      const layer = r < 0.42 ? 0 : r < 0.78 ? 1 : 2;
      const isCrystal = layer === 2 ? Math.random() < 0.52 : layer === 1 ? Math.random() < 0.26 : false;
      const baseSpeed = layer === 0 ? 34 : layer === 1 ? 62 : 96;
      const size = isCrystal ? (layer === 2 ? 4.8 + Math.random() * 2.8 : 3.2 + Math.random() * 1.8) : (layer === 0 ? 1.4 + Math.random() * 0.9 : layer === 1 ? 2.1 + Math.random() * 1.1 : 2.8 + Math.random() * 1.2);
      return {
        x: Math.random() * (this.w + 80) - 40,
        y: randomY ? Math.random() * this.h : -10 - Math.random() * 30,
        vxExtra: 0,
        vy: baseSpeed * (0.85 + Math.random() * 0.35),
        size,
        layer,
        isCrystal,
        alpha: layer === 0 ? 0.38 + Math.random() * 0.2 : layer === 1 ? 0.62 + Math.random() * 0.22 : 0.78 + Math.random() * 0.2,
        phase: Math.random() * Math.PI * 2,
        rot: Math.random() * Math.PI * 2,
        rotSpd: (Math.random() - 0.5) * 1.2,
      };
    }

    rebuild(randomY) {
      const target = SNOW_COUNTS[this.intensity] || 190;
      while (this.particles.length < target) {
        this.particles.push(this._spawnFlake(randomY));
      }
      if (this.particles.length > target) {
        this.particles.length = target;
      }
    }

    applyMouseWind(lx, ly, vx, vy, dt) {
      const spd = Math.hypot(vx, vy);
      if (spd < 380) return;
      for (const p of this.particles) {
        const dx = p.x - lx;
        const dy = p.y - ly;
        const dist = Math.hypot(dx, dy);
        if (dist < 62) {
          const factor = (1 - dist / 62) * Math.min(1.0, spd / 1200);
          p.vxExtra += clamp(vx * 0.14 * factor, -160, 160) * dt * 20;
        }
      }
    }

    update(dt, hitTester) {
      if (this.paused) return;
      this.t += dt;
      const ws = WIND_SPECS[this.windMode] || WIND_SPECS.breeze;
      this.currentWind = ws.mean + Math.sin(this.t * 0.85) * ws.amp * 0.65 + Math.sin(this.t * 2.1) * ws.amp * 0.35;

      for (let i = 0; i < this.particles.length; i++) {
        const p = this.particles[i];
        const prevY = p.y;
        const layerDrift = p.layer === 0 ? 0.45 : p.layer === 1 ? 0.78 : 1.05;
        const flutter = Math.sin(this.t * 1.7 + p.phase) * (10 + p.layer * 6);
        p.x += (this.currentWind * layerDrift + flutter + p.vxExtra) * dt;
        p.y += p.vy * dt;
        p.vxExtra *= Math.pow(0.08, dt);
        p.rot += p.rotSpd * dt;

        if (p.x < -50) p.x += this.w + 90;
        else if (p.x > this.w + 50) p.x -= this.w + 90;

        if (hitTester && p.y > 0 && hitTester(p.x, prevY, p.y, p.size)) {
          this.particles[i] = this._spawnFlake(false);
          continue;
        }
        if (p.y > this.h + 12) {
          this.particles[i] = this._spawnFlake(false);
        }
      }
    }

    paint(ctx, alphaMult = 1) {
      ctx.save();
      const am = clamp(alphaMult, 0, 1);
      for (const p of this.particles) {
        if (p.isCrystal) {
          ctx.save();
          ctx.translate(p.x, p.y);
          ctx.rotate(p.rot);
          ctx.strokeStyle = rgba(238, 247, 255, p.alpha * am);
          ctx.lineWidth = p.layer === 2 ? 1.15 : 0.9;
          ctx.lineCap = "round";
          const arm = p.size;
          for (let k = 0; k < 3; k++) {
            const ang = (k * Math.PI) / 3;
            const dx = Math.sin(ang) * arm;
            const dy = Math.cos(ang) * arm;
            ctx.beginPath();
            ctx.moveTo(-dx, -dy);
            ctx.lineTo(dx, dy);
            ctx.stroke();
          }
          ctx.restore();
        } else {
          ctx.fillStyle = rgba(246, 251, 255, p.alpha * am);
          ctx.beginPath();
          ctx.arc(p.x, p.y, p.size, 0, Math.PI * 2);
          ctx.fill();
        }
      }
      ctx.restore();
    }
  }

  // =========================================================================
  // 5. Window Tracker (Z-order Occlusion), Heightmap Snow, Shed, Shatter, Icicles & Sweep
  // =========================================================================
  class SnowPile {
    constructor(id, xLeft, xRight, yTop, isTaskbar = false) {
      this.id = id;
      this.xLeft = xLeft;
      this.xRight = xRight;
      this.yTop = yTop;
      this.prevX = xLeft;
      this.prevY = yTop;
      this.vx = 0;
      this.vy = 0;
      this.isTaskbar = isTaskbar;
      this.step = 5;
      this.maxH = isTaskbar ? 18.0 : 14.5;
      this.bins = [];
      this.visibleSpans = [[xLeft, xRight]];
      this.stillTime = 0;
      this.icicles = [];
      this.shedCooldown = 0;
      this._resizeBins(xRight - xLeft);
      if (isTaskbar) {
        this._seedTaskbarSnow();
      } else {
        this._seedGentleSnow(3.6);
      }
    }

    _resizeBins(width) {
      const count = Math.max(4, Math.ceil(width / this.step) + 1);
      if (this.bins.length === count) return;
      const old = this.bins;
      const next = new Float32Array(count);
      for (let i = 0; i < count; i++) {
        next[i] = i < old.length ? old[i] : old.length ? old[old.length - 1] * 0.5 : 0;
      }
      this.bins = next;
    }

    _seedGentleSnow(baseH) {
      for (let i = 0; i < this.bins.length; i++) {
        const edgeFade = Math.sin(((i + 0.5) / this.bins.length) * Math.PI);
        const wave = 0.72 + 0.28 * Math.sin(i * 0.35 + 1.1);
        this.bins[i] = baseH * clamp(edgeFade * 1.4, 0.2, 1.0) * wave;
      }
    }

    _seedTaskbarSnow() {
      for (let i = 0; i < this.bins.length; i++) {
        const x = i * this.step;
        const u = x * 0.012;
        const drift = 7.8 + 2.8 * Math.sin(u * 0.9 + 0.4) + 1.5 * Math.cos(u * 2.1) + 0.9 * Math.sin(u * 4.2 + 1.2);
        this.bins[i] = clamp(drift, 5.2, 14.2);
      }
    }

    averageHeight() {
      if (!this.bins.length) return 0;
      let s = 0;
      for (let i = 0; i < this.bins.length; i++) s += this.bins[i];
      return s / this.bins.length;
    }

    depositAt(worldX, amount) {
      const idx = Math.round((worldX - this.xLeft) / this.step);
      if (idx < 0 || idx >= this.bins.length) return;
      for (let k = -2; k <= 2; k++) {
        const ii = idx + k;
        if (ii >= 0 && ii < this.bins.length) {
          const w = k === 0 ? 1.0 : Math.abs(k) === 1 ? 0.58 : 0.25;
          this.bins[ii] = Math.min(this.maxH, this.bins[ii] + amount * w);
        }
      }
    }

    isXInVisibleSpan(worldX) {
      for (const [s1, s2] of this.visibleSpans) {
        if (worldX >= s1 && worldX <= s2) return true;
      }
      return false;
    }

    smoothStep(dt, supportAnchors) {
      const n = this.bins.length;
      if (n < 3) return;
      if (this.shedCooldown > 0) this.shedCooldown = Math.max(0, this.shedCooldown - dt);
      const copy = new Float32Array(this.bins);
      const rate = clamp(dt * 4.5, 0, 0.35);
      for (let i = 1; i < n - 1; i++) {
        const avg = (copy[i - 1] + copy[i] * 2 + copy[i + 1]) * 0.25;
        this.bins[i] = copy[i] + (avg - copy[i]) * rate;
      }
      if (this.isTaskbar && supportAnchors && supportAnchors.length) {
        for (const [ax, halfW, targetBoost] of supportAnchors) {
          const i0 = Math.max(0, Math.floor((ax - halfW - this.xLeft) / this.step));
          const i1 = Math.min(n - 1, Math.ceil((ax + halfW - this.xLeft) / this.step));
          for (let i = i0; i <= i1; i++) {
            const wx = this.xLeft + i * this.step;
            const d = Math.abs(wx - ax) / Math.max(1, halfW);
            if (d < 1) {
              const bump = Math.cos(d * Math.PI * 0.5) ** 1.4 * targetBoost;
              this.bins[i] = Math.max(this.bins[i], Math.min(this.maxH, 9.2 + bump));
            }
          }
        }
      }
    }
  }

  class SnowPhysicsEngine {
    constructor(screenW, taskbarY) {
      this.screenW = screenW;
      this.taskbarY = taskbarY;
      this.windowSnowEnabled = true;
      this.taskbarSnowEnabled = true;
      this.iciclesEnabled = true;
      this.mouseSweepEnabled = true;
      this.piles = new Map();
      this.clumps = [];
      this.spray = [];
      this.fallingIcicles = [];
      this.iceShards = [];
      this.supportAnchors = [];
      this.visibleSegments = [];
      this.icicleDelay = 8.0; // shortened slightly for snappy live Web Demo preview
    }

    setDimensions(screenW, taskbarY) {
      this.screenW = screenW;
      this.taskbarY = taskbarY;
    }

    clearAllSnow() {
      for (const pile of this.piles.values()) {
        pile.bins.fill(0);
        pile.icicles.length = 0;
        pile.stillTime = 0;
      }
      this.clumps.length = 0;
      this.spray.length = 0;
      this.fallingIcicles.length = 0;
      this.iceShards.length = 0;
    }

    syncWindows(winList, dt) {
      // winList sorted front-to-back: [{id, title, left, top, right, bottom, minimized}]
      const seen = new Set(["taskbar"]);
      this.visibleSegments = [];

      // Taskbar pile
      let tbPile = this.piles.get("taskbar");
      if (!tbPile) {
        tbPile = new SnowPile("taskbar", 0, this.screenW, this.taskbarY, true);
        this.piles.set("taskbar", tbPile);
      } else {
        tbPile.xRight = this.screenW;
        tbPile.yTop = this.taskbarY;
        tbPile._resizeBins(this.screenW);
      }
      tbPile.visibleSpans = [[0, this.screenW]];
      tbPile.smoothStep(dt, this.supportAnchors);

      // Compute Z-order clipped visible spans for each non-minimized window
      const occluders = [];
      for (const w of winList) {
        if (w.minimized) {
          const prevPile = this.piles.get(w.id);
          if (prevPile) {
            this._shatterPile(prevPile);
            this.piles.delete(w.id);
          }
          continue;
        }
        seen.add(w.id);

        // Clip window top edge [w.left, w.right] against all occluders above it
        let spans = [[Math.max(0, w.left), Math.min(this.screenW, w.right)]];
        if (w.top < 0 || w.top >= this.taskbarY) {
          spans = [];
        } else {
          for (const occ of occluders) {
            if (occ.top <= w.top && occ.bottom > w.top) {
              const next = [];
              for (const [s1, s2] of spans) {
                if (occ.right <= s1 || occ.left >= s2) {
                  next.push([s1, s2]);
                } else {
                  if (occ.left > s1 + 4) next.push([s1, occ.left]);
                  if (occ.right < s2 - 4) next.push([occ.right, s2]);
                }
              }
              spans = next;
            }
          }
        }
        occluders.push(w);

        for (const [x1, x2] of spans) {
          if (x2 - x1 > 6) {
            this.visibleSegments.push({ id: w.id, title: w.title, x1, x2, y: w.top });
          }
        }

        let pile = this.piles.get(w.id);
        if (!pile) {
          pile = new SnowPile(w.id, w.left, w.right, w.top, false);
          this.piles.set(w.id, pile);
        } else {
          const dx = w.left - pile.prevX;
          const dy = w.top - pile.prevY;
          pile.vx = dx / Math.max(0.008, dt);
          pile.vy = dy / Math.max(0.008, dt);
          pile.prevX = w.left;
          pile.prevY = w.top;
          pile.xLeft = w.left;
          pile.xRight = w.right;
          pile.yTop = w.top;
          pile._resizeBins(w.right - w.left);

          const speed = Math.hypot(pile.vx, pile.vy);
          if (speed > 260 && pile.shedCooldown <= 0 && this.windowSnowEnabled) {
            this._shedSnowOnDrag(pile, dx, dy, speed);
          }
          if (Math.abs(dx) > 1.2 || Math.abs(dy) > 1.2) {
            pile.stillTime = 0;
            this._detachIcicles(pile, pile.vx, pile.vy);
          } else if (this.windowSnowEnabled && this.iciclesEnabled && spans.length && pile.averageHeight() >= 2.2) {
            pile.stillTime += dt;
            this._growIcicles(pile, dt);
          }
        }
        pile.visibleSpans = spans;
        pile.smoothStep(dt, null);
      }

      for (const key of [...this.piles.keys()]) {
        if (!seen.has(key)) {
          const p = this.piles.get(key);
          this._shatterPile(p);
          this.piles.delete(key);
        }
      }
    }

    _shedSnowOnDrag(pile, dx, dy, speed) {
      const avg = pile.averageHeight();
      if (avg < 0.8) return;
      pile.shedCooldown = 0.09;
      const ratio = clamp((speed - 260) / 1100, 0.14, 0.55);
      const count = clamp(Math.round(3 + ratio * 7), 3, 10);

      for (let i = 0; i < count; i++) {
        if (!pile.visibleSpans.length) break;
        const [s1, s2] = pile.visibleSpans[i % pile.visibleSpans.length];
        const rx = s1 + Math.random() * Math.max(4, s2 - s1);
        const bi = clamp(Math.round((rx - pile.xLeft) / pile.step), 0, pile.bins.length - 1);
        const h = pile.bins[bi];
        if (h < 0.6) continue;
        const shedAmt = h * ratio;
        pile.bins[bi] = Math.max(0, h - shedAmt);
        if (bi > 0) pile.bins[bi - 1] *= 0.85;
        if (bi < pile.bins.length - 1) pile.bins[bi + 1] *= 0.85;

        this.clumps.push({
          x: rx,
          y: pile.yTop - h * 0.45,
          vx: -pile.vx * (0.28 + Math.random() * 0.22) + (Math.random() - 0.5) * 80,
          vy: -pile.vy * 0.18 - 25 - Math.random() * 55,
          r: clamp(2.6 + shedAmt * 0.5, 2.5, 8.0),
          w: clamp(8 + shedAmt * 1.4, 8, 20),
          h: clamp(4 + shedAmt * 0.7, 4, 11),
          rot: Math.random() * Math.PI,
          rotSpd: (Math.random() - 0.5) * 6,
          fromId: pile.id,
        });
      }
      for (let i = 0; i < 10; i++) {
        const rx = pile.xLeft + Math.random() * (pile.xRight - pile.xLeft);
        if (!pile.isXInVisibleSpan(rx)) continue;
        this.spray.push({
          x: rx,
          y: pile.yTop - 3,
          vx: -pile.vx * 0.2 + (Math.random() - 0.5) * 90,
          vy: -20 - Math.random() * 65,
          r: 1.5 + Math.random() * 2.0,
          life: 0.35 + Math.random() * 0.35,
          maxLife: 0.7,
        });
      }
    }

    _shatterPile(pile) {
      if (!this.windowSnowEnabled) return;
      this._detachIcicles(pile, 0, 30);
      if (pile.averageHeight() < 0.75) return;
      for (const [s1, s2] of pile.visibleSpans) {
        const spanW = s2 - s1;
        if (spanW < 18) continue;
        const pieces = clamp(Math.round(spanW / 44), 6, 12);
        const pw = spanW / pieces;
        for (let i = 0; i < pieces; i++) {
          const cx = s1 + (i + 0.5) * pw;
          const bi = clamp(Math.round((cx - pile.xLeft) / pile.step), 0, pile.bins.length - 1);
          const h = Math.max(2.4, pile.bins[bi]);
          this.clumps.push({
            x: cx,
            y: pile.yTop - h * 0.5,
            vx: (Math.random() - 0.5) * 32,
            vy: -12 + Math.random() * 35,
            r: clamp(h * 0.65, 3, 9),
            w: clamp(pw * 0.72, 10, 34),
            h: clamp(h * 1.05, 4.5, 13),
            rot: (Math.random() - 0.5) * 0.35,
            rotSpd: (Math.random() - 0.5) * 2.4,
            fromId: pile.id,
          });
        }
      }
    }

    _growIcicles(pile, dt) {
      if (pile.stillTime < this.icicleDelay) return;
      if (!pile.icicles.length && pile.visibleSpans.length) {
        const [s1, s2] = pile.visibleSpans[0];
        if (s2 - s1 > 80) {
          pile.icicles.push({ u: s1 - pile.xLeft + 18, len: 1, maxLen: 14 + Math.random() * 7 });
          pile.icicles.push({ u: s2 - pile.xLeft - 18, len: 1, maxLen: 15 + Math.random() * 8 });
          if (s2 - s1 > 220) {
            pile.icicles.push({ u: (s1 + s2) * 0.5 - pile.xLeft, len: 1, maxLen: 12 + Math.random() * 6 });
          }
        }
      }
      for (const ic of pile.icicles) {
        if (ic.len < ic.maxLen) ic.len = Math.min(ic.maxLen, ic.len + dt * 2.8);
      }
    }

    _detachIcicles(pile, vx, vy) {
      if (!pile.icicles.length) return;
      for (const ic of pile.icicles) {
        if (ic.len >= 4) {
          this.fallingIcicles.push({
            x: pile.xLeft + ic.u,
            y: pile.yTop + 2,
            vx: vx * 0.25 + (Math.random() - 0.5) * 25,
            vy: Math.max(20, vy * 0.15 + 35),
            len: ic.len,
            rot: 0,
            rotSpd: (Math.random() - 0.5) * 5,
            fromId: pile.id,
          });
        }
      }
      pile.icicles.length = 0;
    }

    applyMouseSweep(px, py, lx, ly, vx, vy) {
      if (!this.mouseSweepEnabled || !this.windowSnowEnabled) return;
      const spd = Math.hypot(vx, vy);
      if (spd < 520) return;
      for (const pile of this.piles.values()) {
        if (pile.isTaskbar) continue;
        if (Math.abs(ly - pile.yTop) > 26 && Math.abs(py - pile.yTop) > 26) continue;
        if (lx < pile.xLeft || lx > pile.xRight || !pile.isXInVisibleSpan(lx)) continue;
        const centerBin = Math.round((lx - pile.xLeft) / pile.step);
        let removed = 0;
        for (let k = -5; k <= 5; k++) {
          const idx = centerBin + k;
          if (idx >= 0 && idx < pile.bins.length && pile.bins[idx] > 0.4) {
            const cut = pile.bins[idx] * (0.42 * (1 - Math.abs(k) / 6));
            pile.bins[idx] -= cut;
            removed += cut;
          }
        }
        if (removed > 0.3) {
          const n = clamp(Math.round(6 + removed), 6, 16);
          for (let i = 0; i < n; i++) {
            this.spray.push({
              x: lx + (Math.random() - 0.5) * 24,
              y: pile.yTop - 3,
              vx: vx * (0.28 + Math.random() * 0.2) + (Math.random() - 0.5) * 80,
              vy: vy * 0.14 - 35 - Math.random() * 65,
              r: 1.5 + Math.random() * 2.0,
              life: 0.35 + Math.random() * 0.35,
              maxLife: 0.7,
            });
          }
        }
      }
    }

    tryCatchFlake(x, prevY, currY, flakeSize) {
      if (this.windowSnowEnabled) {
        for (const pile of this.piles.values()) {
          if (pile.isTaskbar) continue;
          if (prevY <= pile.yTop && currY >= pile.yTop && x >= pile.xLeft && x <= pile.xRight) {
            if (pile.isXInVisibleSpan(x)) {
              pile.depositAt(x, 0.32 + flakeSize * 0.08);
              return true;
            }
          }
        }
      }
      if (this.taskbarSnowEnabled) {
        const tb = this.piles.get("taskbar");
        if (tb && prevY <= tb.yTop && currY >= tb.yTop) {
          tb.depositAt(x, 0.18 + flakeSize * 0.05);
          return true;
        }
      }
      return currY >= this.taskbarY;
    }

    _impactSurface(x, prevY, nextY, excludeId) {
      let bestPile = null;
      let bestY = Infinity;
      for (const pile of this.piles.values()) {
        if (pile.id === excludeId) continue;
        if (pile.isTaskbar && !this.taskbarSnowEnabled) continue;
        if (!pile.isTaskbar && !this.windowSnowEnabled) continue;
        if (prevY <= pile.yTop && nextY >= pile.yTop && x >= pile.xLeft && x <= pile.xRight && pile.isXInVisibleSpan(x)) {
          if (pile.yTop < bestY) {
            bestY = pile.yTop;
            bestPile = pile;
          }
        }
      }
      return bestPile;
    }

    update(dt, windVx) {
      for (let i = this.clumps.length - 1; i >= 0; i--) {
        const c = this.clumps[i];
        const prevY = c.y;
        c.vy += 860 * dt;
        c.vx += (windVx * 0.25 - c.vx * 0.2) * dt;
        c.x += c.vx * dt;
        c.y += c.vy * dt;
        c.rot += c.rotSpd * dt;

        const target = this._impactSurface(c.x, prevY, c.y, c.fromId);
        if (target || c.y >= this.taskbarY) {
          const hitY = target ? target.yTop : this.taskbarY;
          if (target) target.depositAt(c.x, Math.min(2.6, c.h * 0.34));
          for (let k = 0; k < 7; k++) {
            this.spray.push({
              x: c.x + (Math.random() - 0.5) * c.w * 0.6,
              y: hitY - 2,
              vx: (Math.random() - 0.5) * 145,
              vy: -35 - Math.random() * 95,
              r: 1.4 + Math.random() * 2.0,
              life: 0.32 + Math.random() * 0.34,
              maxLife: 0.66,
            });
          }
          this.clumps.splice(i, 1);
        }
      }

      for (let i = this.fallingIcicles.length - 1; i >= 0; i--) {
        const ic = this.fallingIcicles[i];
        const prevY = ic.y;
        ic.vy += 940 * dt;
        ic.x += ic.vx * dt;
        ic.y += ic.vy * dt;
        ic.rot += ic.rotSpd * dt;
        const target = this._impactSurface(ic.x, prevY, ic.y, ic.fromId);
        if (target || ic.y >= this.taskbarY) {
          const hitY = target ? target.yTop : this.taskbarY;
          for (let k = 0; k < 5; k++) {
            this.iceShards.push({
              x: ic.x + (Math.random() - 0.5) * 8,
              y: hitY - 3,
              vx: (Math.random() - 0.5) * 165,
              vy: -50 - Math.random() * 110,
              size: 2.4 + Math.random() * 2.2,
              life: 0.42 + Math.random() * 0.25,
              maxLife: 0.67,
            });
          }
          this.fallingIcicles.splice(i, 1);
        }
      }

      for (let i = this.spray.length - 1; i >= 0; i--) {
        const s = this.spray[i];
        s.vy += 420 * dt;
        s.x += s.vx * dt;
        s.y += s.vy * dt;
        s.life -= dt;
        if (s.life <= 0 || s.y > this.taskbarY + 6) this.spray.splice(i, 1);
      }

      for (let i = this.iceShards.length - 1; i >= 0; i--) {
        const sh = this.iceShards[i];
        sh.vy += 480 * dt;
        sh.x += sh.vx * dt;
        sh.y += sh.vy * dt;
        sh.life -= dt;
        if (sh.life <= 0) this.iceShards.splice(i, 1);
      }
    }

    _paintPileSpan(ctx, pile, s1, s2, isTaskbar) {
      const pts = [];
      const b0 = Math.max(0, Math.floor((s1 - pile.xLeft) / pile.step));
      const b1 = Math.min(pile.bins.length - 1, Math.ceil((s2 - pile.xLeft) / pile.step));
      for (let i = b0; i <= b1; i++) {
        const x = clamp(pile.xLeft + i * pile.step, s1, s2);
        const h = pile.bins[i];
        if (h > 0.08 || isTaskbar) pts.push([x, pile.yTop - h]);
      }
      if (pts.length < 2) return;

      const peak = Math.max(...pts.map((p) => pile.yTop - p[1]), 6);
      const grad = ctx.createLinearGradient(0, pile.yTop - peak, 0, pile.yTop + (isTaskbar ? 6 : 2));
      grad.addColorStop(0, "rgba(255, 255, 255, 0.98)");
      grad.addColorStop(0.68, "rgba(234, 245, 255, 0.96)");
      grad.addColorStop(1, "rgba(196, 219, 242, 0.93)");

      ctx.save();
      ctx.beginPath();
      ctx.moveTo(pts[0][0], pile.yTop + (isTaskbar ? 5 : 1));
      ctx.lineTo(pts[0][0], pts[0][1]);
      for (let i = 0; i < pts.length - 1; i++) {
        const mx = (pts[i][0] + pts[i + 1][0]) * 0.5;
        const my = (pts[i][1] + pts[i + 1][1]) * 0.5;
        ctx.quadraticCurveTo(pts[i][0], pts[i][1], mx, my);
      }
      const last = pts[pts.length - 1];
      ctx.lineTo(last[0], last[1]);
      ctx.lineTo(last[0], pile.yTop + (isTaskbar ? 5 : 1));
      ctx.closePath();
      ctx.fillStyle = grad;
      ctx.fill();

      // Top bright snow edge highlight
      ctx.strokeStyle = "rgba(255, 255, 255, 0.95)";
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.moveTo(pts[0][0], pts[0][1]);
      for (let i = 1; i < pts.length; i++) ctx.lineTo(pts[i][0], pts[i][1]);
      ctx.stroke();
      ctx.restore();
    }

    paint(ctx, debugMode) {
      // Window snow piles + icicles
      if (this.windowSnowEnabled) {
        for (const pile of this.piles.values()) {
          if (pile.isTaskbar) continue;
          for (const [s1, s2] of pile.visibleSpans) {
            this._paintPileSpan(ctx, pile, s1, s2, false);
          }
          for (const ic of pile.icicles) {
            const x = pile.xLeft + ic.u;
            if (!pile.isXInVisibleSpan(x)) continue;
            this._paintIcicle(ctx, x, pile.yTop + 1, ic.len, 0);
          }
        }
      }

      // Taskbar snow band
      if (this.taskbarSnowEnabled) {
        const tb = this.piles.get("taskbar");
        if (tb) this._paintPileSpan(ctx, tb, 0, this.screenW, true);
      }

      // Falling snow clumps & spray
      ctx.save();
      for (const c of this.clumps) {
        ctx.save();
        ctx.translate(c.x, c.y);
        ctx.rotate(c.rot);
        ctx.fillStyle = "rgba(244, 250, 255, 0.95)";
        ctx.strokeStyle = "rgba(186, 212, 238, 0.7)";
        ctx.lineWidth = 0.8;
        ctx.beginPath();
        ctx.ellipse(0, 0, c.w * 0.5, c.h * 0.5, 0, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
        ctx.restore();
      }
      for (const ic of this.fallingIcicles) {
        this._paintIcicle(ctx, ic.x, ic.y, ic.len, ic.rot);
      }
      for (const s of this.spray) {
        ctx.fillStyle = rgba(246, 251, 255, clamp(s.life / s.maxLife, 0, 1) * 0.9);
        ctx.beginPath();
        ctx.arc(s.x, s.y, s.r, 0, Math.PI * 2);
        ctx.fill();
      }
      for (const sh of this.iceShards) {
        const a = clamp(sh.life / sh.maxLife, 0, 1);
        ctx.fillStyle = rgba(205, 238, 255, a * 0.95);
        ctx.beginPath();
        ctx.moveTo(sh.x, sh.y - sh.size);
        ctx.lineTo(sh.x + sh.size * 0.7, sh.y);
        ctx.lineTo(sh.x, sh.y + sh.size);
        ctx.lineTo(sh.x - sh.size * 0.7, sh.y);
        ctx.closePath();
        ctx.fill();
      }
      ctx.restore();

      if (debugMode) {
        ctx.save();
        ctx.strokeStyle = "rgba(255, 42, 42, 0.95)";
        ctx.lineWidth = 2.0;
        ctx.font = "bold 11px Consolas, monospace";
        for (const seg of this.visibleSegments) {
          ctx.beginPath();
          ctx.moveTo(seg.x1, seg.y);
          ctx.lineTo(seg.x2, seg.y);
          ctx.stroke();
          if (seg.x2 - seg.x1 > 70) {
            const label = `${seg.id} y=${Math.round(seg.y)}`;
            const tw = ctx.measureText(label).width + 10;
            ctx.fillStyle = "rgba(18, 22, 30, 0.8)";
            roundRectPath(ctx, seg.x1 + 4, seg.y + 3, tw, 16, 3);
            ctx.fill();
            ctx.fillStyle = "#ff8585";
            ctx.fillText(label, seg.x1 + 9, seg.y + 14);
          }
        }
        ctx.restore();
      }
    }

    _paintIcicle(ctx, x, y, len, rot) {
      const halfW = clamp(len * 0.19, 1.8, 3.6);
      ctx.save();
      ctx.translate(x, y);
      if (rot) ctx.rotate(rot);
      const grad = ctx.createLinearGradient(0, 0, 0, len);
      grad.addColorStop(0, "rgba(232, 248, 255, 0.9)");
      grad.addColorStop(1, "rgba(164, 216, 252, 0.65)");
      ctx.fillStyle = grad;
      ctx.beginPath();
      ctx.moveTo(-halfW, 0);
      ctx.lineTo(halfW, 0);
      ctx.lineTo(0, len);
      ctx.closePath();
      ctx.fill();
      ctx.strokeStyle = "rgba(255, 255, 255, 0.7)";
      ctx.lineWidth = 0.7;
      ctx.stroke();
      ctx.restore();
    }
  }

  // =========================================================================
  // 6. Taskbar Lights, Icicles, Tree, Gifts & Snowman Builder
  // =========================================================================
  const BULB_PALETTE = [
    [255, 86, 94],
    [255, 198, 72],
    [76, 220, 142],
    [110, 206, 255],
  ];

  const GIFT_SLOTS = [
    [-0.35, 1.5],
    [0.35, 1.5],
    [-0.49, 0.2],
    [0.51, 0.2],
    [-0.17, 3.2],
    [0.17, 3.2],
  ];

  class SceneDecorations {
    constructor(sfx, physics) {
      this.sfx = sfx;
      this.physics = physics;

      this.treeSprite = new AssetSprite("assets/tree.png", 281, 380, 5);
      this.snowmanSprite = new AssetSprite("assets/snowman.png", 97, 110, 0);
      this.giftSprites = [
        new AssetSprite("assets/gifts/gift_1.png", 35, 38, 0),
        new AssetSprite("assets/gifts/gift_2.png", 35, 36, 0),
        new AssetSprite("assets/gifts/gift_3.png", 33, 34, 0),
      ];
      this.treeLights = DEFAULT_TREE_LIGHTS;
      if (location.protocol.startsWith("http")) {
        fetch("assets/tree_lights.json")
          .then((r) => (r.ok ? r.json() : null))
          .then((d) => {
            if (d && d.star && Array.isArray(d.bulbs)) this.treeLights = d;
          })
          .catch(() => {});
      }

      this.showLights = true;
      this.showTaskbarSnow = true;
      this.showTree = true;
      this.showSnowman = true;
      this.altGhostEnabled = true;

      this.treeHeight = 200;
      this.treeLightMode = "warm_gold";
      this.treePosMode = "bottom_right";
      this.treeCustomX = null;
      this.treeCenterX = 1200;
      this.treeBottomY = 700;
      this.treeOpacitySpring = new SpringPhysics(1, 1, 240, 24);
      this.ghostBadgeAlpha = new SpringPhysics(0, 0, 220, 23);
      this.treeGhostActive = false;
      this.swayElapsed = -1;
      this.swayDur = 0.85;
      this.swayDir = 1;

      this.time = 0;
      this.bulbSeeds = Array.from({ length: 48 }, (_, i) => i * 0.78 + Math.random() * 0.4);
      this.tbIcicles = Array.from({ length: 5 }, (_, i) => ({
        frac: 0.14 + i * 0.18 + (i % 2 ? 0.03 : -0.02),
        len: 10 + (i % 3) * 3.5,
      }));

      // Gifts & Winter Journal persistence
      this.gifts = [];
      this.nextGiftId = 1;
      this.hoveredGiftId = null;
      this.sparkles = [];
      this.activeNote = null;
      this.noteDeck = [];
      this.idleGiftElapsed = 0;
      this.onJournalChanged = null;
      const savedJournal = this._loadJournal();
      this.openedNoteHistory = savedJournal.openedNoteHistory;
      this.nextSelfNote = savedJournal.nextSelfNote;
      this.focusSessionsCompleted = savedJournal.focusSessionsCompleted;
      this.focusTotalMinutes = savedJournal.focusTotalMinutes;
      this.dailyStamps = savedJournal.dailyStamps;
      this.dropNewGift("companion", true);
      this.dropNewGift("companion", true);

      // Snowman builder state: "idle" | "rolling_base" | "rolling_body" | "completed"
      this.snowmanState = "completed";
      this.snowmanCenterX = null;
      this.snowmanBounceElapsed = -1;
      this.ballX = 900;
      this.ballY = 600;
      this.ballR = 12;
      this.rollAngle = 0;
      this.baseProg = 0;
      this.bodyProg = 0;
      this.lockedBaseX = null;
      this.capsuleAlpha = new SpringPhysics(0, 0, SPRING_POP[0], SPRING_POP[1]);
      this.capsuleScale = new SpringPhysics(0.88, 0.88, SPRING_POP[0], SPRING_POP[1]);
      this.displayProg = new SpringPhysics(0, 0, SPRING_SLIDE[0], SPRING_SLIDE[1]);
      this.completionRingElapsed = -1;
      this.completionRingX = 0;
      this.completionRingY = 0;
      this.completedBannerAlpha = 0;

      this.hoverTarget = null; // "tree" | "gift" | "snowman" | "snowball" | null
      this.activeDrag = null;
      this.activeGiftId = null;
      this.lastDragX = 0;
      this.dragDist = 0;
      this.screenW = window.innerWidth;
      this.taskbarY = window.innerHeight - 48;
      this._layoutTreeAndSnowman();
    }

    resize(w, taskbarY) {
      this.screenW = w;
      this.taskbarY = taskbarY;
      this._layoutTreeAndSnowman();
    }

    treeDrawW() {
      return this.treeHeight * (this.treeSprite.width / Math.max(1, this.treeSprite.height));
    }

    treeRect() {
      const w = this.treeDrawW();
      return {
        left: this.treeCenterX - w * 0.5,
        top: this.treeBottomY - this.treeHeight,
        right: this.treeCenterX + w * 0.5,
        bottom: this.treeBottomY,
        w,
        h: this.treeHeight,
      };
    }

    _layoutTreeAndSnowman() {
      const w = this.treeDrawW();
      const halfW = w * 0.5;
      if (this.treePosMode === "bottom_left") {
        this.treeCenterX = Math.max(halfW + 18, 28 + halfW);
      } else if (this.treePosMode === "draggable" && this.treeCustomX !== null) {
        this.treeCenterX = clamp(this.treeCustomX, halfW + 16, this.screenW - halfW - 16);
      } else {
        this.treeCenterX = Math.max(halfW + 16, this.screenW - 110 - halfW);
      }
      this.treeBottomY = this.taskbarY + 5.0;

      if (this.snowmanCenterX === null || this.snowmanState === "completed") {
        if (this.snowmanCenterX === null) {
          this.snowmanCenterX = this.treePosMode === "bottom_left" ? this.treeCenterX + halfW + 64 : this.treeCenterX - halfW - 66;
        }
        this.snowmanCenterX = clamp(this.snowmanCenterX, 60, this.screenW - 60);
      }
    }

    dropNewGift(source = "pomodoro", instant = false) {
      const used = new Set(this.gifts.map((g) => g.slot));
      let slot = -1;
      for (let s = 0; s < 6; s++) {
        if (!used.has(s)) {
          slot = s;
          break;
        }
      }
      if (slot < 0) return null;
      const g = {
        id: this.nextGiftId++,
        slot,
        variant: slot % 3,
        yOffset: instant ? 0 : -155,
        vy: instant ? 0 : 24,
        landed: instant,
        hoverSpring: new SpringPhysics(0, 0, SPRING_SLIDE[0], SPRING_SLIDE[1]),
        sxSpring: new SpringPhysics(1, 1, SPRING_SQUASH[0], SPRING_SQUASH[1]),
        sySpring: new SpringPhysics(1, 1, SPRING_SQUASH[0], SPRING_SQUASH[1]),
        rotSpring: new SpringPhysics(0, 0, SPRING_SQUASH[0], SPRING_SQUASH[1]),
        wiggleElapsed: -1,
      };
      this.gifts.push(g);
      return g;
    }

    removeGift(gid) {
      this.gifts = this.gifts.filter((g) => g.id !== gid);
      if (this.hoveredGiftId === gid) this.hoveredGiftId = null;
    }

    clearGifts() {
      this.gifts = [];
      this.activeNote = null;
      this.hoveredGiftId = null;
    }

    _giftRect(g) {
      const sp = this.giftSprites[g.variant % 3];
      const [dxF, dyOff] = GIFT_SLOTS[g.slot % 6];
      const tw = this.treeDrawW();
      const cx = this.treeCenterX + dxF * tw;
      const groundY = this.taskbarY + dyOff;
      const baseY = groundY + g.yOffset + g.hoverSpring.value;
      return { x: cx - sp.width * 0.5, y: baseY - sp.height, w: sp.width, h: sp.height, cx, groundY };
    }

    _loadJournal() {
      const def = {
        openedNoteHistory: [],
        nextSelfNote: "",
        focusSessionsCompleted: 0,
        focusTotalMinutes: 0,
        dailyStamps: [],
      };
      try {
        const raw = JSON.parse(localStorage.getItem("cd_demo_journal_v1") || "null");
        if (!raw || typeof raw !== "object") return def;
        if (Array.isArray(raw.openedNoteHistory)) {
          def.openedNoteHistory = raw.openedNoteHistory.filter((x) => typeof x === "string" && x.trim()).slice(0, 30);
        }
        if (typeof raw.nextSelfNote === "string") def.nextSelfNote = raw.nextSelfNote.trim().slice(0, 40);
        if (typeof raw.focusSessionsCompleted === "number") def.focusSessionsCompleted = Math.max(0, Math.round(raw.focusSessionsCompleted));
        if (typeof raw.focusTotalMinutes === "number") def.focusTotalMinutes = Math.max(0, Math.round(raw.focusTotalMinutes));
        if (Array.isArray(raw.dailyStamps)) def.dailyStamps = raw.dailyStamps.filter((x) => typeof x === "string").slice(0, 30);
      } catch (_) {}
      return def;
    }

    _saveJournal() {
      try {
        localStorage.setItem(
          "cd_demo_journal_v1",
          JSON.stringify({
            openedNoteHistory: this.openedNoteHistory.slice(0, 30),
            nextSelfNote: this.nextSelfNote,
            focusSessionsCompleted: this.focusSessionsCompleted,
            focusTotalMinutes: this.focusTotalMinutes,
            dailyStamps: this.dailyStamps.slice(0, 30),
          })
        );
      } catch (_) {}
    }

    setNextSelfNote(text) {
      this.nextSelfNote = String(text || "").trim().slice(0, 40);
      this._saveJournal();
      if (this.onJournalChanged) this.onJournalChanged();
    }

    recordFocusCompletion(mins) {
      this.focusSessionsCompleted += 1;
      this.focusTotalMinutes += Math.max(1, Math.round(mins || 1));
      const d = new Date();
      const stamp = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
      this.dailyStamps = [stamp, ...this.dailyStamps.filter((s) => s !== stamp)].slice(0, 30);
      this._saveJournal();
      if (this.onJournalChanged) this.onJournalChanged();
    }

    flashNotePreview(text) {
      const cleaned = String(text || "").trim();
      if (!cleaned) return;
      this.activeNote = {
        text: cleaned,
        anchorX: this.treeCenterX,
        anchorY: Math.max(90, this.taskbarY - 68),
        elapsed: 0,
        duration: 4.2,
      };
    }

    _nextNote() {
      if (this.nextSelfNote) {
        const selfMsg = `💌 给今天的自己：${this.nextSelfNote}`;
        this.nextSelfNote = "";
        return selfMsg;
      }
      if (!this.noteDeck.length) {
        this.noteDeck = [...DEFAULT_GIFT_NOTES];
        for (let i = this.noteDeck.length - 1; i > 0; i--) {
          const j = Math.floor(Math.random() * (i + 1));
          [this.noteDeck[i], this.noteDeck[j]] = [this.noteDeck[j], this.noteDeck[i]];
        }
      }
      return this.noteDeck.pop();
    }

    openGift(gid) {
      const g = this.gifts.find((item) => item.id === gid);
      if (!g) return null;
      g.wiggleElapsed = 0;
      g.sxSpring.snap(1.08);
      g.sxSpring.velocity = 0.8;
      g.sxSpring.setTarget(1.0);
      g.sySpring.snap(0.9);
      g.sySpring.velocity = -0.9;
      g.sySpring.setTarget(1.0);
      g.rotSpring.impulse(135);
      g.rotSpring.setTarget(0);

      const gr = this._giftRect(g);
      const colors = [
        [255, 224, 118],
        [255, 244, 186],
        [255, 194, 92],
      ];
      for (let i = 0; i < 18; i++) {
        const ang = -Math.PI * (0.08 + Math.random() * 0.84);
        const spd = 45 + Math.random() * 100;
        const maxLife = 0.48 + Math.random() * 0.45;
        this.sparkles.push({
          x: gr.cx + (Math.random() - 0.5) * 18,
          y: gr.y + gr.h * 0.3,
          vx: Math.cos(ang) * spd,
          vy: Math.sin(ang) * spd - 12,
          size: 3.2 + Math.random() * 2.4,
          color: colors[i % 3],
          life: maxLife,
          maxLife,
          rot: Math.random() * Math.PI * 2,
          kind: "star",
        });
      }
      this.sfx.playChime();
      const text = this._nextNote();
      this.openedNoteHistory = [text, ...this.openedNoteHistory.filter((n) => n !== text)].slice(0, 30);
      this._saveJournal();
      if (this.onJournalChanged) this.onJournalChanged();
      this.activeNote = { text, anchorX: gr.cx, anchorY: gr.y - 8, elapsed: 0, duration: 4.2 };
      return text;
    }

    triggerTreeShake() {
      if (!this.showTree) return;
      this.swayElapsed = 0;
      this.swayDir = Math.random() < 0.5 ? -1 : 1;
      const tr = this.treeRect();
      const pts = this.treeSprite.sampleOpaquePoints(46);
      for (const [u, v] of pts) {
        this.physics.spray.push({
          x: tr.left + u * tr.w,
          y: tr.top + v * tr.h,
          vx: (Math.random() - 0.5) * 95 + this.swayDir * 28,
          vy: -18 + Math.random() * 45,
          r: 1.5 + Math.random() * 2.1,
          life: 0.65 + Math.random() * 0.65,
          maxLife: 1.3,
        });
      }
      this.sfx.playShakeSnow();
    }

    startSnowballBuilder() {
      this.showSnowman = true;
      const tr = this.treeRect();
      this.snowmanState = "rolling_base";
      this.baseProg = 0;
      this.bodyProg = 0;
      this.ballR = 12;
      this.ballX = clamp(tr.left - 130, 140, this.screenW - 140);
      this.ballY = this.taskbarY - this.ballR - 2;
      this.lockedBaseX = null;
      this.completedBannerAlpha = 0;
      this.displayProg.snap(0);
      this.capsuleAlpha.snap(0);
      this.capsuleAlpha.setTarget(1);
      this.capsuleScale.snap(0.86);
      this.capsuleScale.setTarget(1);
    }

    _rollSnowball(dx) {
      if (this.snowmanState !== "rolling_base" && this.snowmanState !== "rolling_body") return false;
      const minX = this.ballR + 14;
      const maxX = this.screenW - this.ballR - 14;
      const oldX = this.ballX;
      this.ballX = clamp(this.ballX + dx, minX, maxX);
      const actualDx = this.ballX - oldX;
      if (Math.abs(actualDx) < 0.01) return false;
      this.rollAngle += actualDx / Math.max(8, this.ballR);

      if (Math.abs(actualDx) >= 1.5 && this.physics.spray.length < 360) {
        this.physics.spray.push({
          x: this.ballX - Math.sign(actualDx) * this.ballR * 0.45,
          y: this.taskbarY - 2,
          vx: -actualDx * (2.5 + Math.random() * 2.5),
          vy: -24 - Math.random() * 45,
          r: 1.5 + Math.random() * 1.4,
          life: 0.35 + Math.random() * 0.2,
          maxLife: 0.55,
        });
      }

      if (this.snowmanState === "rolling_base") {
        this.baseProg = Math.min(1, this.baseProg + Math.abs(actualDx) / 360);
        this.ballR = 12 + (28 - 12) * this.baseProg;
        this.ballY = this.taskbarY - this.ballR - 2;
        if (this.baseProg >= 1) {
          this.lockedBaseX = this.ballX;
          this.snowmanState = "rolling_body";
          this.bodyProg = 0;
          this.ballR = 12;
          this.ballX = clamp(this.lockedBaseX + (this.lockedBaseX > this.screenW * 0.45 ? -82 : 82), 40, this.screenW - 40);
          this.ballY = this.taskbarY - this.ballR - 2;
          this.displayProg.snap(0);
          this.capsuleScale.impulse(1.8);
          this._spawnSnowmanSparkles(this.lockedBaseX, this.taskbarY - 28, 14);
          return true;
        }
        return false;
      }

      this.bodyProg = Math.min(1, this.bodyProg + Math.abs(actualDx) / 300);
      this.ballR = 12 + (22 - 12) * this.bodyProg;
      this.ballY = this.taskbarY - this.ballR - 2;
      if (this.bodyProg >= 1) {
        this.snowmanState = "completed";
        this.snowmanCenterX = this.lockedBaseX ?? this.ballX;
        this.completedBannerAlpha = 1.0;
        this.displayProg.setTarget(1);
        this.capsuleScale.impulse(2.0);
        this.completionRingElapsed = 0;
        this.completionRingX = this.snowmanCenterX;
        this.completionRingY = this.taskbarY - 52;
        this._spawnSnowmanSparkles(this.snowmanCenterX, this.taskbarY - 54, 34);
        this.sfx.playChime();
        return true;
      }
      return false;
    }

    _spawnSnowmanSparkles(cx, cy, count) {
      const palette = [
        [255, 240, 150],
        [255, 255, 255],
        [180, 228, 255],
      ];
      for (let i = 0; i < count; i++) {
        const ang = -Math.PI * (0.05 + Math.random() * 0.9);
        const spd = 45 + Math.random() * 125;
        const maxLife = 0.55 + Math.random() * 0.55;
        this.sparkles.push({
          x: cx + (Math.random() - 0.5) * 38,
          y: cy + (Math.random() - 0.5) * 30,
          vx: Math.cos(ang) * spd,
          vy: Math.sin(ang) * spd - 20,
          size: 3 + Math.random() * 3,
          color: palette[i % 3],
          life: maxLife,
          maxLife,
          rot: Math.random() * Math.PI * 2,
          kind: i % 2 === 0 ? "star" : "flake",
        });
      }
    }

    snowmanRect() {
      const h = 110;
      const w = h * (this.snowmanSprite.width / Math.max(1, this.snowmanSprite.height));
      return { left: this.snowmanCenterX - w * 0.5, top: this.taskbarY + 2 - h, w, h, cx: this.snowmanCenterX, bottom: this.taskbarY + 2 };
    }

    hitTest(lx, ly, altDown) {
      if (this.activeDrag) return this.activeDrag;

      // Alt hover near tree enables click-through ghosting
      if (this.altGhostEnabled && altDown && this.showTree) {
        const tr = this.treeRect();
        if (lx >= tr.left - 24 && lx <= tr.right + 24 && ly >= tr.top - 16 && ly <= tr.bottom + 12) {
          this.treeGhostActive = true;
          this.hoveredGiftId = null;
          return null;
        }
      }
      this.treeGhostActive = false;

      if (this.showSnowman && (this.snowmanState === "rolling_base" || this.snowmanState === "rolling_body")) {
        const hz = Math.max(this.ballR + 18, 32);
        if (Math.hypot(lx - this.ballX, ly - this.ballY) <= hz) return "snowball";
      }

      if (this.showTree) {
        const sorted = [...this.gifts].sort((a, b) => b.slot - a.slot);
        for (const g of sorted) {
          const sp = this.giftSprites[g.variant % 3];
          const gr = this._giftRect(g);
          if (sp.isOpaque(lx - gr.x, ly - gr.y, gr.w, gr.h, 20)) {
            this.hoveredGiftId = g.id;
            return "gift";
          }
        }
      }
      this.hoveredGiftId = null;

      if (this.showSnowman && this.snowmanState === "completed") {
        const sr = this.snowmanRect();
        if (this.snowmanSprite.isOpaque(lx - sr.left, ly - sr.top, sr.w, sr.h, 20)) return "snowman";
      }

      if (this.showTree) {
        const tr = this.treeRect();
        if (this.treeSprite.isOpaque(lx - tr.left, ly - tr.top, tr.w, tr.h, 20)) return "tree";
      }
      return null;
    }

    onMouseDown(lx, ly, button) {
      if (button === 2 && this.hoverTarget === "gift" && this.hoveredGiftId != null) {
        return { action: "gift_ctx", giftId: this.hoveredGiftId };
      }
      if (button !== 0 || !this.hoverTarget) return null;
      this.activeDrag = this.hoverTarget;
      this.activeGiftId = this.hoveredGiftId;
      this.lastDragX = lx;
      this.dragDist = 0;
      return { action: "captured", target: this.activeDrag };
    }

    onMouseMoveDrag(lx, ly) {
      if (!this.activeDrag) return;
      const dx = lx - this.lastDragX;
      this.lastDragX = lx;
      this.dragDist += Math.abs(dx);
      if (this.activeDrag === "snowball") {
        if (this._rollSnowball(dx)) {
          this.activeDrag = null;
        }
      } else if (this.activeDrag === "tree" && this.treePosMode === "draggable") {
        const halfW = this.treeDrawW() * 0.5;
        this.treeCenterX = clamp(this.treeCenterX + dx, halfW + 16, this.screenW - halfW - 16);
        this.treeCustomX = this.treeCenterX;
      }
    }

    onMouseUp(lx, ly) {
      const t = this.activeDrag;
      const gid = this.activeGiftId;
      const dist = this.dragDist;
      this.activeDrag = null;
      this.activeGiftId = null;
      if (!t) return;
      if (t === "gift" && gid != null && dist < 8) {
        this.openGift(gid);
      } else if (t === "tree" && dist < 6) {
        this.triggerTreeShake();
      } else if (t === "snowman" && dist < 8) {
        this.snowmanBounceElapsed = 0;
        this._spawnSnowmanSparkles(this.snowmanCenterX, this.taskbarY - 68, 9);
      }
    }

    update(dt) {
      this.time += dt;
      this._layoutTreeAndSnowman();

      this.treeOpacitySpring.setTarget(this.treeGhostActive ? 0.3 : 1.0);
      this.treeOpacitySpring.step(dt);
      this.ghostBadgeAlpha.setTarget(this.treeGhostActive && this.showTree ? 1.0 : 0.0);
      this.ghostBadgeAlpha.step(dt);

      if (this.swayElapsed >= 0) {
        this.swayElapsed += dt;
        if (this.swayElapsed >= this.swayDur) this.swayElapsed = -1;
      }
      if (this.snowmanBounceElapsed >= 0) {
        this.snowmanBounceElapsed += dt;
        if (this.snowmanBounceElapsed >= 0.5) this.snowmanBounceElapsed = -1;
      }

      // Support mounds under tree and snowman
      const anchors = [];
      if (this.showTree) anchors.push([this.treeCenterX, Math.max(36, this.treeDrawW() * 0.38), 4.2]);
      if (this.showSnowman && this.snowmanState === "completed") anchors.push([this.snowmanCenterX, 34, 3.2]);
      this.physics.supportAnchors = anchors;

      for (const g of this.gifts) {
        if (!g.landed) {
          g.vy += 820 * dt;
          g.yOffset += g.vy * dt;
          if (g.yOffset >= 0) {
            g.yOffset = 0;
            g.vy = 0;
            g.landed = true;
            g.sxSpring.snap(1.12);
            g.sxSpring.setTarget(1);
            g.sySpring.snap(0.88);
            g.sySpring.setTarget(1);
          }
        }
        g.hoverSpring.setTarget(g.id === this.hoveredGiftId && g.landed ? -4.5 : 0);
        g.hoverSpring.step(dt);
        g.sxSpring.step(dt);
        g.sySpring.step(dt);
        g.rotSpring.step(dt);
        if (g.wiggleElapsed >= 0) {
          g.wiggleElapsed += dt;
          if (g.wiggleElapsed >= 0.62) g.wiggleElapsed = -1;
        }
      }

      if (this.activeNote) {
        this.activeNote.elapsed += dt;
        if (this.activeNote.elapsed >= this.activeNote.duration) this.activeNote = null;
      }

      for (let i = this.sparkles.length - 1; i >= 0; i--) {
        const sp = this.sparkles[i];
        sp.vy += 210 * dt;
        sp.x += sp.vx * dt;
        sp.y += sp.vy * dt;
        sp.rot += 2.2 * dt;
        sp.life -= dt;
        if (sp.life <= 0) this.sparkles.splice(i, 1);
      }

      if (this.snowmanState === "rolling_base" || this.snowmanState === "rolling_body") {
        const p = this.snowmanState === "rolling_base" ? this.baseProg : this.bodyProg;
        this.displayProg.setTarget(p);
        this.capsuleAlpha.setTarget(1);
        this.capsuleScale.setTarget(1);
      } else if (this.snowmanState === "completed") {
        this.displayProg.setTarget(1);
        if (this.completedBannerAlpha > 0) this.completedBannerAlpha = Math.max(0, this.completedBannerAlpha - dt / 0.75);
        this.capsuleAlpha.setTarget(this.completedBannerAlpha > 0.35 ? 1 : 0);
        this.capsuleScale.setTarget(this.completedBannerAlpha > 0.35 ? 1 : 0.9);
      } else {
        this.capsuleAlpha.setTarget(0);
      }
      this.capsuleAlpha.step(dt);
      this.capsuleScale.step(dt);
      this.displayProg.step(dt);

      if (this.completionRingElapsed >= 0) {
        this.completionRingElapsed += dt;
        if (this.completionRingElapsed >= 0.65) this.completionRingElapsed = -1;
      }
    }

    paintBase(ctx, glowMult = 1, warmMult = 1) {
      const gm = clamp(glowMult, 0.25, 1.25);
      const wm = clamp(warmMult, 0.2, 1.25);
      // Taskbar icicles
      if (this.showTaskbarSnow) {
        for (const ic of this.tbIcicles) {
          const x = ic.frac * this.screenW;
          if (this.showTree && Math.abs(x - this.treeCenterX) < 88) continue;
          this.physics._paintIcicle(ctx, x, this.taskbarY + 3, ic.len, 0);
        }
      }

      // Fairy lights along taskbar
      if (this.showLights) {
        ctx.save();
        ctx.strokeStyle = "rgba(40, 48, 62, 0.7)";
        ctx.lineWidth = 1.4;
        const step = 46;
        const count = Math.ceil(this.screenW / step) + 1;
        ctx.beginPath();
        for (let i = 0; i < count; i++) {
          const bx = i * step + 18;
          const by = this.taskbarY + 6;
          if (i === 0) ctx.moveTo(bx - step, by);
          ctx.quadraticCurveTo(bx - step * 0.5, by + 6, bx, by);
        }
        ctx.stroke();

        for (let i = 0; i < count; i++) {
          const bx = i * step + 18;
          const by = this.taskbarY + 7;
          const [r, g, b] = BULB_PALETTE[i % 4];
          const breath = (0.68 + 0.32 * Math.sin(this.time * 2.2 + this.bulbSeeds[i % this.bulbSeeds.length])) * gm;
          const glow = ctx.createRadialGradient(bx, by, 1, bx, by, 14);
          glow.addColorStop(0, rgba(r, g, b, clamp(0.52 * breath, 0, 0.9)));
          glow.addColorStop(1, rgba(r, g, b, 0));
          ctx.fillStyle = glow;
          ctx.beginPath();
          ctx.arc(bx, by, 14, 0, Math.PI * 2);
          ctx.fill();

          ctx.fillStyle = rgba(r, g, b, clamp(0.92 * breath, 0.2, 1));
          ctx.beginPath();
          ctx.arc(bx, by, 3.1, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.restore();
      }

      const op = clamp(this.treeOpacitySpring.value, 0, 1);
      // Tree (5-layer root fusion + dynamic breathing glow lights)
      if (this.showTree && op > 0.02) {
        const tr = this.treeRect();
        const cx = this.treeCenterX;
        const ty = this.taskbarY;
        const swayAng =
          this.swayElapsed >= 0
            ? this.swayDir * 0.075 * Math.exp((-4.2 * this.swayElapsed) / this.swayDur) * Math.sin((this.swayElapsed / this.swayDur) * Math.PI * 5)
            : 0;

        ctx.save();
        ctx.globalAlpha = op;

        // 1-3: Ambient AO + contact shadow + warm snow reflection
        if (this.showTaskbarSnow) {
          const ao = ctx.createRadialGradient(cx, ty + 2, 2, cx, ty + 2, tr.w * 0.44);
          ao.addColorStop(0, "rgba(28, 46, 76, 0.28)");
          ao.addColorStop(1, "rgba(28, 46, 76, 0)");
          ctx.fillStyle = ao;
          ctx.save();
          ctx.translate(cx, ty + 2);
          ctx.scale(1, 0.24);
          ctx.beginPath();
          ctx.arc(0, 0, tr.w * 0.44, 0, Math.PI * 2);
          ctx.fill();
          ctx.restore();

          const warm = ctx.createRadialGradient(cx, ty + 2, 2, cx, ty + 2, tr.w * 0.46);
          warm.addColorStop(0, rgba(255, 198, 102, clamp(0.16 * wm, 0, 0.32)));
          warm.addColorStop(1, "rgba(255, 170, 60, 0)");
          ctx.fillStyle = warm;
          ctx.save();
          ctx.translate(cx, ty + 2);
          ctx.scale(1, 0.22);
          ctx.beginPath();
          ctx.arc(0, 0, tr.w * 0.46, 0, Math.PI * 2);
          ctx.fill();
          ctx.restore();
        }

        // 4: Swaying tree body + additive breathing lights
        ctx.save();
        ctx.translate(cx, tr.bottom);
        if (swayAng) ctx.rotate(swayAng);
        this.treeSprite.draw(ctx, -tr.w * 0.5, -tr.h, tr.w, tr.h);

        ctx.globalCompositeOperation = "lighter";
        const star = this.treeLights.star;
        if (star) {
          const sx = -tr.w * 0.5 + star.u * tr.w;
          const sy = -tr.h + star.v * tr.h;
          const sb = (0.72 + 0.28 * Math.sin(this.time * 2.1)) * gm;
          const sr = Math.max(12, star.radius * tr.w * 1.45);
          const sg = ctx.createRadialGradient(sx, sy, 1, sx, sy, sr);
          sg.addColorStop(0, rgba(255, 250, 224, 0.65 * sb));
          sg.addColorStop(0.4, rgba(255, 210, 102, 0.36 * sb));
          sg.addColorStop(1, "rgba(255, 180, 60, 0)");
          ctx.fillStyle = sg;
          ctx.beginPath();
          ctx.arc(sx, sy, sr, 0, Math.PI * 2);
          ctx.fill();
        }
        const multiColors = [
          [255, 110, 114],
          [255, 212, 110],
          [110, 224, 152],
          [130, 212, 255],
        ];
        this.treeLights.bulbs.forEach((b, idx) => {
          const bx = -tr.w * 0.5 + b.u * tr.w;
          const by = -tr.h + b.v * tr.h;
          const breath = (0.65 + 0.35 * Math.sin(this.time * 2.3 + idx * 0.9)) * gm;
          let col = [255, 218, 128];
          if (this.treeLightMode === "festive_multi") col = multiColors[idx % 4];
          else if (idx % 7 === 3) col = [245, 122, 118];
          const br = Math.max(6, b.radius * tr.w * 1.35);
          const bg = ctx.createRadialGradient(bx, by, 1, bx, by, br);
          bg.addColorStop(0, rgba(255, 248, 225, 0.55 * breath));
          bg.addColorStop(0.45, rgba(col[0], col[1], col[2], 0.34 * breath));
          bg.addColorStop(1, rgba(col[0], col[1], col[2], 0));
          ctx.fillStyle = bg;
          ctx.beginPath();
          ctx.arc(bx, by, br, 0, Math.PI * 2);
          ctx.fill();
        });
        ctx.restore();

        // 5: Static foreground snow mound covering submerged trunk base
        if (this.showTaskbarSnow) {
          const mw = Math.max(54, tr.w * 0.42);
          const grad = ctx.createLinearGradient(0, ty - 7, 0, ty + 5);
          grad.addColorStop(0, "rgba(255, 255, 255, 0.98)");
          grad.addColorStop(1, "rgba(210, 230, 248, 0.95)");
          ctx.fillStyle = grad;
          ctx.beginPath();
          ctx.moveTo(cx - mw, ty + 4);
          ctx.bezierCurveTo(cx - mw * 0.65, ty - 5, cx - mw * 0.25, ty - 8, cx, ty - 7);
          ctx.bezierCurveTo(cx + mw * 0.25, ty - 8, cx + mw * 0.65, ty - 5, cx + mw, ty + 4);
          ctx.closePath();
          ctx.fill();
        }

        // Gifts resting beside tree base
        const sorted = [...this.gifts].sort((a, b) => a.slot - b.slot);
        for (const g of sorted) {
          const sp = this.giftSprites[g.variant % 3];
          const gr = this._giftRect(g);
          const fallScale = Math.max(0.35, 1 - Math.abs(g.yOffset) / 170);
          ctx.save();
          const sh = ctx.createRadialGradient(gr.cx, gr.groundY - 1, 1, gr.cx, gr.groundY - 1, gr.w * 0.45);
          sh.addColorStop(0, rgba(24, 42, 72, 0.3 * fallScale));
          sh.addColorStop(1, "rgba(24, 42, 72, 0)");
          ctx.fillStyle = sh;
          ctx.save();
          ctx.translate(gr.cx, gr.groundY - 1);
          ctx.scale(1, 0.25);
          ctx.beginPath();
          ctx.arc(0, 0, gr.w * 0.45, 0, Math.PI * 2);
          ctx.fill();
          ctx.restore();

          if (g.id === this.hoveredGiftId && g.landed) {
            const hg = ctx.createRadialGradient(gr.cx, gr.y + gr.h * 0.5, 2, gr.cx, gr.y + gr.h * 0.5, gr.w * 0.85);
            hg.addColorStop(0, "rgba(255, 226, 130, 0.42)");
            hg.addColorStop(1, "rgba(255, 226, 130, 0)");
            ctx.fillStyle = hg;
            ctx.beginPath();
            ctx.arc(gr.cx, gr.y + gr.h * 0.5, gr.w * 0.85, 0, Math.PI * 2);
            ctx.fill();
          }

          const hop = g.wiggleElapsed >= 0 ? 6.5 * Math.abs(Math.sin((g.wiggleElapsed / 0.62) * Math.PI * 1.4)) * Math.exp((-2.4 * g.wiggleElapsed) / 0.62) : 0;
          ctx.translate(gr.cx, gr.groundY + g.yOffset + g.hoverSpring.value - hop);
          ctx.rotate((g.rotSpring.value * Math.PI) / 180);
          ctx.scale(g.sxSpring.value, g.sySpring.value);
          sp.draw(ctx, -gr.w * 0.5, -gr.h, gr.w, gr.h);
          ctx.restore();
        }
        ctx.restore();
      }

      // Snowman or Snowball Builder
      if (this.showSnowman) {
        if (this.snowmanState === "rolling_base" || this.snowmanState === "rolling_body") {
          if (this.snowmanState === "rolling_body" && this.lockedBaseX != null) {
            this._paintSnowball(ctx, this.lockedBaseX, this.taskbarY - 28 - 2, 28, 0.4, false);
          }
          this._paintSnowball(ctx, this.ballX, this.ballY, this.ballR, this.rollAngle, this.hoverTarget === "snowball" || this.activeDrag === "snowball");
        } else if (this.snowmanState === "completed") {
          const sr = this.snowmanRect();
          let sx = 1;
          let sy = 1;
          let dy = 0;
          if (this.snowmanBounceElapsed >= 0) {
            const p = this.snowmanBounceElapsed / 0.5;
            const sq = Math.sin(p * Math.PI * 2.5) * Math.exp(-3.2 * p) * 0.14;
            sx = 1 - sq;
            sy = 1 + sq;
            dy = -Math.abs(Math.sin(p * Math.PI * 1.5)) * 12 * Math.exp(-2.8 * p);
          }
          ctx.save();
          ctx.translate(sr.cx, sr.bottom + dy);
          ctx.scale(sx, sy);
          this.snowmanSprite.draw(ctx, -sr.w * 0.5, -sr.h, sr.w, sr.h);
          ctx.restore();

          if (this.completionRingElapsed >= 0) {
            const p = clamp(this.completionRingElapsed / 0.65, 0, 1);
            const r = lerp(18, 94, easeOutCubic(p));
            const a = clamp((1 - p) * 0.85, 0, 1);
            ctx.save();
            const hg = ctx.createRadialGradient(this.completionRingX, this.completionRingY, Math.max(1, r - 8), this.completionRingX, this.completionRingY, r + 14);
            hg.addColorStop(0, "rgba(255, 248, 224, 0)");
            hg.addColorStop(0.55, rgba(255, 244, 200, 0.45 * a));
            hg.addColorStop(1, "rgba(220, 238, 255, 0)");
            ctx.fillStyle = hg;
            ctx.beginPath();
            ctx.arc(this.completionRingX, this.completionRingY, r + 14, 0, Math.PI * 2);
            ctx.fill();

            ctx.strokeStyle = rgba(255, 248, 220, 0.88 * a);
            ctx.lineWidth = lerp(3.2, 1.1, p);
            ctx.beginPath();
            ctx.arc(this.completionRingX, this.completionRingY, r, 0, Math.PI * 2);
            ctx.stroke();
            ctx.restore();
          }
        }
      }
    }

    paintForeground(ctx) {
      // Sparkles & capsules & floating warm note ABOVE snowman and tree
      for (const sp of this.sparkles) {
        const a = clamp(sp.life / sp.maxLife, 0, 1);
        ctx.save();
        ctx.translate(sp.x, sp.y);
        ctx.rotate(sp.rot);
        if (sp.kind === "star") {
          ctx.fillStyle = rgba(sp.color[0], sp.color[1], sp.color[2], a);
          ctx.beginPath();
          for (let k = 0; k < 4; k++) {
            const ang = (k * Math.PI) / 2;
            ctx.lineTo(Math.cos(ang) * sp.size, Math.sin(ang) * sp.size);
            ctx.lineTo(Math.cos(ang + Math.PI / 4) * sp.size * 0.36, Math.sin(ang + Math.PI / 4) * sp.size * 0.36);
          }
          ctx.closePath();
          ctx.fill();
        } else {
          ctx.fillStyle = rgba(246, 252, 255, a);
          ctx.beginPath();
          ctx.arc(0, 0, sp.size * 0.45, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.restore();
      }

      if (this.capsuleAlpha.value > 0.02) {
        const sp = clamp(this.displayProg.value, 0, 1);
        let label = "堆雪人完成 ✨";
        let cx = this.snowmanCenterX || this.ballX;
        let topY = this.taskbarY - 102;
        if (this.snowmanState === "rolling_base") {
          const pct = this.baseProg < 1 ? Math.min(99, Math.round(sp * 100)) : 100;
          label = `底座 ${pct}% · 拖动滚雪球`;
          cx = this.ballX;
          topY = this.ballY - this.ballR;
        } else if (this.snowmanState === "rolling_body") {
          const pct = this.bodyProg < 1 ? Math.min(99, Math.round(sp * 100)) : 100;
          label = `身体 ${pct}% · 拖动滚雪球`;
          cx = this.ballX;
          topY = this.ballY - this.ballR;
        }
        this._paintSnowballCapsule(ctx, cx, topY, label, sp);
      }

      if (this.activeNote) {
        this._paintFloatingNote(ctx, this.activeNote, clamp(this.treeOpacitySpring.value, 0, 1));
      }

      const ga = clamp(this.ghostBadgeAlpha.value, 0, 1);
      if (ga > 0.02 && this.showTree) {
        this._paintShortcutRevealBadge(ctx, this.treeCenterX, this.treeRect().top, ga);
      }
    }

    _paintShortcutRevealBadge(ctx, cx, treeTop, a) {
      const keyTxt = "Alt";
      const descTxt = "穿透树后图标";
      ctx.save();
      ctx.font = '500 11px "Microsoft YaHei UI", "PingFang SC", sans-serif';
      const descW = ctx.measureText(descTxt).width;
      const keyW = 26;
      const w = 10 + keyW + 6 + descW + 10;
      const h = 24;
      const x = Math.max(8, cx - w * 0.5);
      const y = Math.max(14, treeTop - 34 - (1 - a) * 5);

      ctx.fillStyle = rgba(18, 25, 36, 0.92 * a);
      ctx.strokeStyle = rgba(255, 240, 206, 0.38 * a);
      ctx.lineWidth = 1;
      roundRectPath(ctx, x, y, w, h, 8);
      ctx.fill();
      ctx.stroke();

      ctx.fillStyle = rgba(255, 255, 255, 0.14 * a);
      ctx.strokeStyle = rgba(255, 232, 185, 0.5 * a);
      ctx.lineWidth = 0.9;
      roundRectPath(ctx, x + 8, y + 3.5, keyW, 17, 4.5);
      ctx.fill();
      ctx.stroke();

      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.font = '700 10.5px "Microsoft YaHei UI", "PingFang SC", sans-serif';
      ctx.fillStyle = rgba(255, 238, 198, 0.98 * a);
      ctx.fillText(keyTxt, x + 8 + keyW * 0.5, y + 12.3);

      ctx.textAlign = "left";
      ctx.font = '500 11px "Microsoft YaHei UI", "PingFang SC", sans-serif';
      ctx.fillStyle = rgba(240, 244, 250, 0.96 * a);
      ctx.fillText(descTxt, x + 8 + keyW + 6, y + 12.3);
      ctx.restore();
    }

    _paintSnowball(ctx, cx, cy, r, rollAngle, hot) {
      ctx.save();
      if (hot) {
        const h = ctx.createRadialGradient(cx, cy, r * 0.5, cx, cy, r + 12);
        h.addColorStop(0, "rgba(205, 238, 255, 0.45)");
        h.addColorStop(1, "rgba(205, 238, 255, 0)");
        ctx.fillStyle = h;
        ctx.beginPath();
        ctx.arc(cx, cy, r + 12, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.fillStyle = "rgba(22, 40, 68, 0.22)";
      ctx.beginPath();
      ctx.ellipse(cx, cy + r - 1.5, r * 0.85, Math.max(2.2, r * 0.22), 0, 0, Math.PI * 2);
      ctx.fill();

      const grad = ctx.createRadialGradient(cx - r * 0.28, cy - r * 0.3, 1, cx, cy, r * 1.25);
      grad.addColorStop(0, "#ffffff");
      grad.addColorStop(0.65, "#eef7ff");
      grad.addColorStop(1, "#c4daf2");
      ctx.fillStyle = grad;
      ctx.strokeStyle = "rgba(145, 178, 214, 0.55)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();

      ctx.clip();
      for (let i = 0; i < 6; i++) {
        const ang = rollAngle + i * 1.1;
        const d = (0.3 + (i % 3) * 0.18) * r;
        ctx.fillStyle = "rgba(175, 202, 232, 0.28)";
        ctx.beginPath();
        ctx.arc(cx + Math.cos(ang) * d, cy + Math.sin(ang) * d, r * 0.14, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();
    }

    _paintSnowballCapsule(ctx, cx, topY, text, prog) {
      const ea = clamp(this.capsuleAlpha.value * (this.snowmanState === "completed" ? this.completedBannerAlpha : 1), 0, 1);
      if (ea <= 0.02) return;
      ctx.save();
      ctx.font = 'bold 12px "Microsoft YaHei UI", sans-serif';
      const tw = ctx.measureText(text).width;
      const pw = tw + 26;
      const ph = 32;
      const px = clamp(cx - pw * 0.5, 10, this.screenW - pw - 10);
      const py = Math.max(10, topY - 16 - ph);
      const sc = Math.max(0.7, this.capsuleScale.value);

      ctx.translate(px + pw * 0.5, py + ph);
      ctx.scale(sc, sc);
      ctx.translate(-(px + pw * 0.5), -(py + ph));

      drawSoftShadow(ctx, px, py, pw, ph, ph * 0.5, ea, 8, 2);
      ctx.fillStyle = rgba(18, 24, 34, 0.88 * ea);
      ctx.strokeStyle = rgba(215, 236, 255, 0.48 * ea);
      ctx.lineWidth = 1;
      roundRectPath(ctx, px, py, pw, ph, ph * 0.5);
      ctx.fill();
      ctx.stroke();

      ctx.fillStyle = rgba(246, 250, 255, 0.98 * ea);
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(text, px + pw * 0.5, py + 13);

      const tx = px + 11;
      const ty = py + ph - 6.5;
      const ttw = pw - 22;
      ctx.fillStyle = rgba(255, 255, 255, 0.16 * ea);
      roundRectPath(ctx, tx, ty, ttw, 3, 1.5);
      ctx.fill();
      if (prog > 0.01) {
        const fw = Math.max(4, ttw * prog);
        const pg = ctx.createLinearGradient(tx, ty, tx + fw, ty);
        pg.addColorStop(0, rgba(172, 224, 255, 0.96 * ea));
        pg.addColorStop(1, rgba(255, 236, 178, 0.98 * ea));
        ctx.fillStyle = pg;
        roundRectPath(ctx, tx, ty, fw, 3, 1.5);
        ctx.fill();
      }
      ctx.restore();
    }

    _paintFloatingNote(ctx, note, op) {
      let a = 1;
      if (note.elapsed < 0.28) a = easeOutCubic(note.elapsed / 0.28);
      else if (note.elapsed > note.duration - 0.58) a = easeOutCubic((note.duration - note.elapsed) / 0.58);
      a *= op;
      if (a <= 0.02) return;

      ctx.save();
      ctx.font = '500 12px "Microsoft YaHei UI", sans-serif';
      const tw = ctx.measureText(note.text).width;
      const cw = tw + 26;
      const ch = 31;
      const inP = easeOutCubic(Math.min(1, note.elapsed / 0.28));
      let rise = 10 * inP;
      if (note.elapsed > note.duration - 0.58) {
        rise += 6 * easeOutCubic(clamp((note.elapsed - (note.duration - 0.58)) / 0.58, 0, 1));
      }
      const scale = lerp(0.94, 1.0, inP);
      const cx = clamp(note.anchorX, cw * 0.5 + 10, this.screenW - cw * 0.5 - 10);
      const bottomY = Math.max(ch + 10, note.anchorY - rise);
      const rx = cx - cw * 0.5;
      const ry = bottomY - ch;

      ctx.translate(cx, ry + ch * 0.5);
      ctx.scale(scale, scale);
      ctx.translate(-cx, -(ry + ch * 0.5));

      drawSoftShadow(ctx, rx, ry, cw, ch, 10, a, 7, 2);
      ctx.fillStyle = rgba(255, 249, 236, 0.96 * a);
      ctx.strokeStyle = rgba(232, 184, 110, 0.82 * a);
      ctx.lineWidth = 1;
      roundRectPath(ctx, rx, ry, cw, ch, 10);
      ctx.fill();
      ctx.stroke();

      ctx.fillStyle = rgba(74, 46, 27, 0.98 * a);
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(note.text, cx, ry + ch * 0.5);
      ctx.restore();
    }
  }

  // =========================================================================
  // 7. Cute Winter Custom Pomodoro Controller (Dynamic-Island Fixed Envelope)
  // =========================================================================
  const PRESET_LIST = [15, 25, 45, 60];

  class PomodoroController {
    constructor(decorations, sfx, onStateChange) {
      this.decor = decorations;
      this.sfx = sfx;
      this.onStateChange = onStateChange;

      this.root = document.getElementById("pomodoro-root");
      this.canvas = document.getElementById("pomo-canvas");
      this.ctx = this.canvas.getContext("2d");
      this.collapsedHit = document.getElementById("pomo-collapsed-hit");
      this.expPanel = document.getElementById("pomo-expanded-panel");
      this.expHandle = document.getElementById("pomo-exp-drag-handle");

      this.miniToggleBtn = document.getElementById("pomo-mini-toggle");
      this.miniTogglePath = document.getElementById("pomo-mini-toggle-path");
      this.miniResetBtn = document.getElementById("pomo-mini-reset");
      this.miniExpandBtn = document.getElementById("pomo-mini-expand");
      this.miniHideBtn = document.getElementById("pomo-mini-hide");

      this.btnCollapse = document.getElementById("pomo-btn-collapse");
      this.btnHide = document.getElementById("pomo-btn-hide");
      this.expBadge = document.getElementById("pomo-exp-badge");
      this.expIcon = document.getElementById("pomo-exp-icon");
      this.presetSliderEl = document.getElementById("pomo-preset-slider");
      this.presetBtns = [...document.querySelectorAll(".pomo-preset-btn")];
      this.btnMinus = document.getElementById("pomo-btn-minus");
      this.btnPlus = document.getElementById("pomo-btn-plus");
      this.minusArc = this.btnMinus.querySelector(".gear-arc");
      this.plusArc = this.btnPlus.querySelector(".gear-arc");
      this.gearPill = document.getElementById("pomo-gear-pill");
      this.minsScrub = document.getElementById("pomo-mins-scrub");
      this.minsLine = document.getElementById("pomo-mins-line");
      this.scrubRuler = document.getElementById("pomo-scrub-ruler");
      this.resetDot = document.getElementById("pomo-reset-dot");
      this.customInput = document.getElementById("pomo-custom-input");
      this.btn5s = document.getElementById("pomo-btn-5s");
      this.labelInput = document.getElementById("pomo-label-input");
      this.tagRing = document.getElementById("pomo-tag-ring");
      this.tagRingFg = document.getElementById("pomo-tag-ring-fg");
      this.tagRem = document.getElementById("pomo-tag-rem");
      this.autoBreakChk = document.getElementById("pomo-auto-break");
      this.autoBreakSwitch = this.autoBreakChk.closest(".pomo-switch");
      this.btnPrimary = document.getElementById("pomo-btn-primary");
      this.btnStop = document.getElementById("pomo-btn-stop");

      // 3-tab Switcher, DawnUI 07·01 Vernier Sound Mixer & 07·07 Fisheye Journal
      this.tabSliderEl = document.getElementById("pomo-tab-slider");
      this.tabBtns = [...document.querySelectorAll(".pomo-tab-btn")];
      this.tabPanes = {
        focus: document.getElementById("pomo-pane-focus"),
        sound: document.getElementById("pomo-pane-sound"),
        journal: document.getElementById("pomo-pane-journal"),
      };
      this.vernierGearBadge = document.getElementById("pomo-vernier-gear");
      this.soundAutoChk = document.getElementById("pomo-sound-auto");
      this.soundAutoSwitch = this.soundAutoChk ? this.soundAutoChk.closest(".pomo-switch") : null;
      this.soundPreviewBtn = document.getElementById("pomo-sound-preview");
      this.soundMuteBtn = document.getElementById("pomo-sound-mute");
      this.journalStatsEl = document.getElementById("pomo-journal-stats");
      this.stampsRowEl = document.getElementById("pomo-stamps-row");
      this.fisheyeListEl = document.getElementById("pomo-fisheye-list");
      this.selfNoteInput = document.getElementById("pomo-self-note-input");
      this.selfNoteSaveBtn = document.getElementById("pomo-self-note-save");
      this.selfNoteStatusEl = document.getElementById("pomo-self-note-status");

      // State
      this.activeTab = "focus"; // "focus" | "sound" | "journal"
      this.visible = true;
      this.expanded = false;
      this.hovered = false;
      this.collapsing = false;
      this.mode = "focus"; // "focus" | "break"
      this.state = "idle"; // "idle" | "running" | "paused"
      this.customMinutes = 25;
      this.durationSecs = 1500;
      this.breakDurationSecs = 300;
      this.remainingSecs = 1500;
      this.autoBreak = false;
      this.label = "";
      this.vernierOvershoots = { fireplace: 0, wind: 0, musicbox: 0 };
      this.fisheyeFocus = new SpringPhysics(0, 0, 280, 27);
      this.fisheyeHover = false;

      // Springs & DawnUI stepper/scrub states
      this.morphSpring = new SpringPhysics(0, 0, SPRING_MORPH[0], SPRING_MORPH[1]);
      this.hoverSpring = new SpringPhysics(0, 0, SPRING_SLIDE[0], SPRING_SLIDE[1]);
      this.presetSpan = new WormStretchSpring(1, 2);
      this.tabSpan = new WormStretchSpring(0, 1);
      this.presetAlphaSpring = new SpringPhysics(1, 1, SPRING_SLIDE[0], SPRING_SLIDE[1]);
      this.progressSpring = new SpringPhysics(0, 0, SPRING_SLIDE[0], SPRING_SLIDE[1]);
      this.bounceSpring = new SpringPhysics(0, 0, SPRING_SQUASH[0], SPRING_SQUASH[1]);
      this.limitBounceSpring = new SpringPhysics(0, 0, SPRING_SQUASH[0], SPRING_SQUASH[1]);
      this.odometer = new OdometerDisplay("25:00");
      this.bellShake = 0;
      this.sheenPhase = 0;
      this.collapseTimer = null;

      this.holdBtn = null;
      this.holdElapsed = 0;
      this.holdAccum = 0;
      this.holdGear = 1;
      this.holdGearProg = 0;
      this.scrubbing = false;
      this.scrubOffset = 0;

      // Anchor
      this.customAnchor = null;
      this.anchorX = 0;
      this.anchorY = 0;
      this._placeDefault();
      this._bindEvents();
      this._syncUiDom();
      this.refreshJournal();
      this.decor.onJournalChanged = () => this.refreshJournal();
    }

    switchTab(tabKey) {
      const idxMap = { focus: 0, sound: 1, journal: 2 };
      if (!(tabKey in idxMap)) return;
      this.activeTab = tabKey;
      const idx = idxMap[tabKey];
      this.tabSpan.setSpan(idx, idx + 1, false);
      this.tabBtns.forEach((b) => {
        const act = b.dataset.pomoTab === tabKey;
        b.classList.toggle("active", act);
        b.setAttribute("aria-selected", act ? "true" : "false");
      });
      Object.entries(this.tabPanes).forEach(([k, pane]) => {
        if (!pane) return;
        const act = k === tabKey;
        pane.classList.toggle("active", act);
        pane.setAttribute("aria-hidden", act ? "false" : "true");
      });
      if (tabKey === "journal") this.refreshJournal();
    }

    refreshJournal() {
      if (!this.journalStatsEl || !this.stampsRowEl || !this.fisheyeListEl) return;
      this.journalStatsEl.textContent = `累计专注 ${this.decor.focusTotalMinutes} 分钟 · 已完成 ${this.decor.focusSessionsCompleted} 次`;

      const stampSet = new Set(this.decor.dailyStamps || []);
      const today = new Date();
      this.stampsRowEl.innerHTML = "";
      for (let i = 6; i >= 0; i--) {
        const d = new Date(today.getFullYear(), today.getMonth(), today.getDate() - i);
        const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
        const pill = document.createElement("span");
        pill.className = "stamp-pill" + (stampSet.has(key) ? " stamped" : "");
        pill.textContent = stampSet.has(key) ? "❄" : String(d.getDate());
        pill.title = key;
        this.stampsRowEl.appendChild(pill);
      }

      const items = (this.decor.openedNoteHistory || []).slice(0, 16);
      this.fisheyeListEl.innerHTML = "";
      if (!items.length) {
        const empty = document.createElement("div");
        empty.className = "fisheye-empty";
        empty.textContent = "拆开树下礼盒后，温暖短句会收录在这里~";
        this.fisheyeListEl.appendChild(empty);
      } else {
        items.forEach((note, idx) => {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "fisheye-item";
          btn.dataset.idx = String(idx);
          btn.textContent = note;
          btn.title = "点击重温这条纸条";
          btn.addEventListener("click", () => {
            this.decor.flashNotePreview(note);
            showToast("💌 已在圣诞树上方重温这条冬日短句");
          });
          this.fisheyeListEl.appendChild(btn);
        });
      }

      if (this.selfNoteInput && document.activeElement !== this.selfNoteInput) {
        this.selfNoteInput.value = this.decor.nextSelfNote || "";
      }
      if (this.selfNoteStatusEl) {
        this.selfNoteStatusEl.textContent = this.decor.nextSelfNote
          ? `💌 已暂存，下次拆礼盒优先拆出：「${this.decor.nextSelfNote}」`
          : "写一句小提醒，下次专注掉落并拆开礼盒时优先出现";
      }
    }

    syncSoundDom() {
      const sc = this.sfx.soundscape;
      if (!sc) return;
      document.querySelectorAll(".vernier-row").forEach((row) => {
        const k = row.dataset.track;
        const pct = Math.round((sc.volumes[k] || 0) * 100);
        const valEl = row.querySelector(`[data-track-val="${k}"]`);
        const fill = row.querySelector(".vernier-fill");
        const thumb = row.querySelector(".vernier-thumb");
        const loupe = row.querySelector(".vernier-loupe");
        const ov = this.vernierOvershoots[k] || 0;
        const vis = clamp(pct + ov, 0, 100);
        if (valEl) valEl.textContent = `${pct}%`;
        if (fill) fill.style.width = `${vis}%`;
        if (thumb) thumb.style.left = `${clamp(pct + ov * 0.4, 0, 100)}%`;
        if (loupe) {
          loupe.style.left = `${vis}%`;
          loupe.textContent = `${pct}%`;
        }
      });
      if (this.soundPreviewBtn) {
        this.soundPreviewBtn.textContent = sc.previewActive ? "⏸ 停止试听" : "🎧 试听当前混音";
      }
      if (this.soundAutoChk) this.soundAutoChk.checked = sc.autoWithFocus;
    }

    _placeDefault() {
      if (this.customAnchor) {
        this._placeAt(this.customAnchor.x, this.customAnchor.y);
        return;
      }
      const tr = this.decor.treeRect();
      const ax = clamp(tr.left - 44, 175, window.innerWidth - 175);
      const ay = clamp(tr.top + 18, Math.min(392, window.innerHeight - 58), window.innerHeight - 58);
      this._placeAt(ax, ay);
    }

    _placeAt(ax, ay) {
      const clampedX = clamp(ax, 158, window.innerWidth - 158);
      const minY = Math.min(392, window.innerHeight - 58);
      const clampedY = clamp(ay, minY, window.innerHeight - 54);
      this.anchorX = clampedX;
      this.anchorY = clampedY;
      this.root.style.left = `${Math.round(clampedX - 178)}px`;
      this.root.style.top = `${Math.round(clampedY - 378)}px`;
    }

    onViewportResize() {
      this._placeDefault();
    }

    formattedTime() {
      const total = Math.max(0, Math.ceil(this.remainingSecs));
      const m = Math.floor(total / 60);
      const s = total % 60;
      return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
    }

    progress() {
      if (this.state === "idle") return 0;
      const tot = this.mode === "break" ? this.breakDurationSecs : this.durationSecs;
      return tot > 0 ? clamp(1 - this.remainingSecs / tot, 0, 1) : 0;
    }

    showWidget(expandCard = false) {
      this.visible = true;
      this.root.classList.remove("hidden-widget");
      if (expandCard) this.expand();
      this.onStateChange();
    }

    hideWidget() {
      this.visible = false;
      this.hovered = false;
      this.hoverSpring.setTarget(0);
      this.root.classList.remove("hovered");
      this.root.classList.add("hidden-widget");
      if (this.expanded) this.collapse(true);
      this.onStateChange();
    }

    expand() {
      if (!this.visible) this.showWidget(false);
      if (this.collapseTimer) {
        clearTimeout(this.collapseTimer);
        this.collapseTimer = null;
      }
      this.collapsing = false;
      this.expanded = true;
      this.root.classList.add("expanded");
      this.expPanel.setAttribute("aria-hidden", "false");
      this.morphSpring.setTarget(1);
      setTimeout(() => {
        if (this.expanded) this.root.classList.add("expanded-visible");
      }, 110);
      this.onStateChange();
    }

    collapse(immediate = false) {
      this.expanded = false;
      this.root.classList.remove("expanded-visible");
      this.expPanel.setAttribute("aria-hidden", "true");
      if (immediate) {
        this.collapsing = false;
        this.root.classList.remove("expanded");
        this.morphSpring.snap(0);
        this.onStateChange();
        return;
      }
      this.collapsing = true;
      this.collapseTimer = setTimeout(() => {
        this.collapsing = false;
        if (!this.expanded) {
          this.root.classList.remove("expanded");
          this.morphSpring.setTarget(0);
        }
        this.onStateChange();
      }, 105);
    }

    setCustomMinutes(mins) {
      const prev = this.customMinutes;
      const m = clamp(Math.round(Number(mins) || 25), 1, 180);
      const dir = m < prev ? -1 : 1;
      this.customMinutes = m;
      this.durationSecs = m * 60;
      if (this.state === "idle" && this.mode === "focus") {
        this.remainingSecs = this.durationSecs;
        this.odometer.setText(this.formattedTime(), true, dir);
      }
      const pIdx = PRESET_LIST.indexOf(m);
      if (pIdx >= 0) {
        this.presetSpan.setSpan(pIdx, pIdx + 1, false);
        this.presetAlphaSpring.setTarget(1);
      } else {
        this.presetAlphaSpring.setTarget(0);
      }
      this._syncUiDom();
      this.onStateChange();
    }

    _stepMinutesByGear(sign, gear, snapToGear = false) {
      const cur = this.customMinutes;
      let nxt;
      if (snapToGear && gear > 1) {
        nxt = sign > 0 ? (Math.floor(cur / gear) + 1) * gear : Math.floor((cur - 1) / gear) * gear;
      } else {
        nxt = cur + sign * gear;
      }
      const clamped = clamp(nxt, 1, 180);
      if ((sign > 0 && cur >= 180) || (sign < 0 && cur <= 1) || clamped === cur) {
        this.limitBounceSpring.impulse(sign * 5.2);
        return false;
      }
      this.setCustomMinutes(clamped);
      return true;
    }

    _syncTagRing() {
      const len = this.label.length;
      this.tagRing.classList.toggle("visible", len > 0);
      const circum = 47.12;
      const ratio = clamp(len / 24, 0, 1);
      this.tagRingFg.style.strokeDashoffset = (circum * (1 - ratio)).toFixed(2);
      this.tagRing.classList.toggle("warn", len >= 18 && len < 23);
      this.tagRing.classList.toggle("danger", len >= 23);
      this.tagRem.textContent = len >= 18 ? String(Math.max(0, 24 - len)) : "";
    }

    startSecondsTest(secs = 5) {
      if (!this.visible) this.showWidget(false);
      this.mode = "focus";
      this.durationSecs = secs;
      this.remainingSecs = secs;
      this.state = "running";
      this.odometer.setText(this.formattedTime(), true);
      this._syncUiDom();
      this.onStateChange();
    }

    toggleStartPause() {
      if (this.state === "idle") {
        this.mode = "focus";
        this.remainingSecs = this.durationSecs;
        this.state = "running";
      } else if (this.state === "running") {
        this.state = "paused";
      } else {
        this.state = "running";
      }
      this.odometer.setText(this.formattedTime(), true);
      this._syncUiDom();
      this.onStateChange();
    }

    reset() {
      this.mode = "focus";
      this.state = "idle";
      this.durationSecs = this.customMinutes * 60;
      this.remainingSecs = this.durationSecs;
      this.odometer.setText(this.formattedTime(), true);
      this._syncUiDom();
      this.onStateChange();
    }

    _syncUiDom() {
      if (!this.customInput.classList.contains("editing")) {
        this.customInput.value = String(this.customMinutes);
      }
      this.resetDot.classList.toggle("visible", this.customMinutes !== 25);
      this.expBadge.textContent = this.mode === "break" ? "休息中" : this.state === "running" ? "专注中" : this.formattedTime();
      this.expBadge.classList.toggle("break", this.mode === "break");
      this.expIcon.textContent = this.mode === "break" ? "☕" : "🔔";
      this.presetBtns.forEach((b) => {
        b.classList.toggle("active", Number(b.dataset.mins) === this.customMinutes);
      });
      this._syncTagRing();
      if (this.state === "idle") {
        this.btnPrimary.textContent = "开始专注";
        this.btnStop.classList.add("hidden");
      } else {
        this.btnPrimary.textContent = this.state === "running" ? "暂停" : "继续";
        this.btnStop.classList.remove("hidden");
      }
      // Mini toggle SVG (play vs pause)
      this.miniTogglePath.setAttribute(
        "d",
        this.state === "running"
          ? "M4.5 3.5H7V12.5H4.5ZM9 3.5H11.5V12.5H9Z"
          : "M5 3.5L12.5 8L5 12.5Z"
      );
    }

    _bindEvents() {
      this.collapsedHit.addEventListener("mouseenter", () => {
        if (!this.expanded && this.visible) {
          this.hovered = true;
          this.root.classList.add("hovered");
          this.hoverSpring.setTarget(1);
        }
      });
      this.collapsedHit.addEventListener("mouseleave", () => {
        this.hovered = false;
        this.root.classList.remove("hovered");
        this.hoverSpring.setTarget(0);
      });

      const attachDrag = (el, onShortClick) => {
        el.addEventListener("pointerdown", (e) => {
          if (e.button !== 0 || e.target.closest("button, input, label")) return;
          const startX = e.clientX;
          const startY = e.clientY;
          const origAx = this.anchorX;
          const origAy = this.anchorY;
          let moved = false;
          el.setPointerCapture(e.pointerId);

          const onMove = (ev) => {
            const dx = ev.clientX - startX;
            const dy = ev.clientY - startY;
            if (!moved && Math.abs(dx) + Math.abs(dy) >= 5) moved = true;
            if (moved) {
              this._placeAt(origAx + dx, origAy + dy);
              this.customAnchor = { x: this.anchorX, y: this.anchorY };
            }
          };
          const onUp = () => {
            el.removeEventListener("pointermove", onMove);
            el.removeEventListener("pointerup", onUp);
            el.removeEventListener("pointercancel", onUp);
            if (!moved && onShortClick) onShortClick();
          };
          el.addEventListener("pointermove", onMove);
          el.addEventListener("pointerup", onUp);
          el.addEventListener("pointercancel", onUp);
        });
      };

      attachDrag(this.collapsedHit, () => this.expand());
      attachDrag(this.expHandle, null);

      this.miniToggleBtn.addEventListener("click", (e) => { e.stopPropagation(); this.toggleStartPause(); });
      this.miniResetBtn.addEventListener("click", (e) => { e.stopPropagation(); this.reset(); });
      this.miniExpandBtn.addEventListener("click", (e) => { e.stopPropagation(); this.expand(); });
      this.miniHideBtn.addEventListener("click", (e) => { e.stopPropagation(); this.hideWidget(); });

      this.btnCollapse.addEventListener("click", () => this.collapse(false));
      this.btnHide.addEventListener("click", () => this.hideWidget());

      this.presetBtns.forEach((btn) => {
        btn.addEventListener("click", () => this.setCustomMinutes(Number(btn.dataset.mins)));
      });

      const stopHold = () => {
        this.holdBtn = null;
        this.holdElapsed = 0;
        this.holdAccum = 0;
        this.holdGear = 1;
        this.holdGearProg = 0;
        this.btnMinus.classList.remove("holding");
        this.btnPlus.classList.remove("holding");
        this.minusArc.style.strokeDashoffset = "124";
        this.plusArc.style.strokeDashoffset = "124";
        this.gearPill.classList.remove("visible");
      };
      const startHold = (kind, e) => {
        if (e.button !== 0) return;
        e.preventDefault();
        const sign = kind === "minus" ? -1 : 1;
        this._stepMinutesByGear(sign, e.shiftKey ? 5 : 1, false);
        this.holdBtn = kind;
        this.holdElapsed = 0;
        this.holdAccum = 0;
        this.holdGear = 1;
        this.holdGearProg = 0;
        (kind === "minus" ? this.btnMinus : this.btnPlus).classList.add("holding");
        const onEnd = () => {
          window.removeEventListener("pointerup", onEnd);
          window.removeEventListener("pointercancel", onEnd);
          stopHold();
        };
        window.addEventListener("pointerup", onEnd);
        window.addEventListener("pointercancel", onEnd);
      };
      this.btnMinus.addEventListener("pointerdown", (e) => startHold("minus", e));
      this.btnPlus.addEventListener("pointerdown", (e) => startHold("plus", e));
      this.btnMinus.addEventListener("click", (e) => {
        if (e.detail === 0) this._stepMinutesByGear(-1, e.shiftKey ? 5 : 1, false);
      });
      this.btnPlus.addEventListener("click", (e) => {
        if (e.detail === 0) this._stepMinutesByGear(1, e.shiftKey ? 5 : 1, false);
      });

      this.resetDot.addEventListener("click", (e) => {
        e.stopPropagation();
        this.setCustomMinutes(25);
      });

      const commitCustom = () => {
        this.customInput.classList.remove("editing");
        const res = evalSafeArithmetic(this.customInput.value);
        if (res !== null && res >= 1 && res <= 180) {
          this.setCustomMinutes(Math.round(res));
        } else {
          this.limitBounceSpring.impulse(7.0);
          this.customInput.value = String(this.customMinutes);
        }
      };
      this.customInput.addEventListener("blur", commitCustom);
      this.customInput.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          this.customInput.blur();
        } else if (e.key === "Escape") {
          e.preventDefault();
          this.customInput.value = String(this.customMinutes);
          this.customInput.classList.remove("editing");
          this.customInput.blur();
        }
      });

      this.minsScrub.addEventListener("pointerdown", (e) => {
        if (e.button !== 0 || e.target.closest("#pomo-reset-dot, #pomo-btn-5s")) return;
        if (this.customInput.classList.contains("editing") && e.target === this.customInput) return;
        e.preventDefault();
        const startX = e.clientX;
        const startMins = this.customMinutes;
        const shiftInit = e.shiftKey;
        let moved = false;

        const onMove = (ev) => {
          const dx = ev.clientX - startX;
          if (!moved && Math.abs(dx) >= 4) {
            moved = true;
            this.scrubbing = true;
            this.minsScrub.classList.add("scrubbing");
            this.customInput.classList.remove("editing");
            this.customInput.blur();
          }
          if (moved) {
            const unit = shiftInit || ev.shiftKey ? 5 : 1;
            const steps = Math.round(dx / 4) * unit;
            this.scrubOffset = dx;
            const target = clamp(startMins + steps, 1, 180);
            if (target !== this.customMinutes) this.setCustomMinutes(target);
            const posPx = Math.round(this.customMinutes * 6 + dx * 0.5);
            this.scrubRuler.style.backgroundPosition = `${posPx}px bottom, ${posPx}px bottom`;
          }
        };
        const onUp = () => {
          document.removeEventListener("pointermove", onMove);
          document.removeEventListener("pointerup", onUp);
          document.removeEventListener("pointercancel", onUp);
          this.scrubbing = false;
          this.scrubOffset = 0;
          this.minsScrub.classList.remove("scrubbing");
          if (!moved) {
            this.customInput.classList.add("editing");
            this.customInput.focus();
            this.customInput.select();
          }
        };
        document.addEventListener("pointermove", onMove);
        document.addEventListener("pointerup", onUp);
        document.addEventListener("pointercancel", onUp);
      });

      this.btn5s.addEventListener("click", () => {
        this.startSecondsTest(5);
        this.collapse(false);
        showToast("⏱️ 已开启 5 秒体验倒计时，结束将在树下掉落新礼盒！");
      });
      this.labelInput.addEventListener("input", () => {
        this.label = this.labelInput.value.trim().slice(0, 24);
        this._syncTagRing();
      });
      this.autoBreakChk.addEventListener("change", () => {
        this.autoBreak = this.autoBreakChk.checked;
        if (this.autoBreakSwitch) {
          this.autoBreakSwitch.classList.add("stretching");
          setTimeout(() => this.autoBreakSwitch.classList.remove("stretching"), 190);
        }
      });
      this.btnPrimary.addEventListener("click", () => this.toggleStartPause());
      this.btnStop.addEventListener("click", () => this.reset());

      // Tab switcher
      this.tabBtns.forEach((btn) => {
        btn.addEventListener("click", () => this.switchTab(btn.dataset.pomoTab));
      });

      // DawnUI 07·01 Vernier Sliders
      document.querySelectorAll(".vernier-track").forEach((trackEl) => {
        const trackKey = trackEl.dataset.track;
        trackEl.addEventListener("pointerdown", (e) => {
          if (e.button !== 0 || !this.sfx.soundscape) return;
          e.preventDefault();
          const rect = trackEl.getBoundingClientRect();
          const spanW = Math.max(80, rect.width);
          const initPct = clamp(Math.round(((e.clientX - rect.left) / spanW) * 100), 0, 100);
          let rawVal = initPct;
          let lastX = e.clientX;
          const startY = e.clientY;
          trackEl.classList.add("dragging");
          this.sfx.soundscape.setVolume(trackKey, initPct / 100);
          this.syncSoundDom();
          if (this.vernierGearBadge) this.vernierGearBadge.textContent = "1×";

          const onMove = (ev) => {
            const dx = ev.clientX - lastX;
            lastX = ev.clientX;
            const dyAbs = Math.abs(ev.clientY - startY);
            let rate = 1;
            let gearLbl = "1×";
            if (dyAbs >= 84) { rate = 0.1; gearLbl = "0.1×"; }
            else if (dyAbs >= 52) { rate = 0.25; gearLbl = "0.25×"; }
            else if (dyAbs >= 24) { rate = 0.5; gearLbl = "0.5×"; }
            if (this.vernierGearBadge) this.vernierGearBadge.textContent = gearLbl;
            rawVal = clamp(rawVal + (dx / spanW) * 100 * rate, -12, 112);
            const clamped = clamp(rawVal, 0, 100);
            this.vernierOvershoots[trackKey] = rawVal < 0 ? rawVal * 0.45 : rawVal > 100 ? (rawVal - 100) * 0.45 : 0;
            this.sfx.soundscape.setVolume(trackKey, Math.round(clamped) / 100);
            this.syncSoundDom();
          };
          const onUp = () => {
            document.removeEventListener("pointermove", onMove);
            document.removeEventListener("pointerup", onUp);
            document.removeEventListener("pointercancel", onUp);
            trackEl.classList.remove("dragging");
            if (this.vernierGearBadge) this.vernierGearBadge.textContent = "1×";
            this.onStateChange();
          };
          document.addEventListener("pointermove", onMove);
          document.addEventListener("pointerup", onUp);
          document.addEventListener("pointercancel", onUp);
        });
      });

      if (this.soundAutoChk) {
        this.soundAutoChk.addEventListener("change", () => {
          if (this.sfx.soundscape) this.sfx.soundscape.autoWithFocus = this.soundAutoChk.checked;
          if (this.soundAutoSwitch) {
            this.soundAutoSwitch.classList.add("stretching");
            setTimeout(() => this.soundAutoSwitch.classList.remove("stretching"), 190);
          }
        });
      }
      if (this.soundPreviewBtn) {
        this.soundPreviewBtn.addEventListener("click", () => {
          const sc = this.sfx.soundscape;
          if (!sc) return;
          const next = !sc.previewActive;
          if (next && sc.volumes.fireplace < 0.01 && sc.volumes.wind < 0.01 && sc.volumes.musicbox < 0.01) {
            sc.setVolume("fireplace", 0.45);
          }
          sc.setPreview(next);
          this.syncSoundDom();
        });
      }
      if (this.soundMuteBtn) {
        this.soundMuteBtn.addEventListener("click", () => {
          const sc = this.sfx.soundscape;
          if (!sc) return;
          ["fireplace", "wind", "musicbox"].forEach((k) => sc.setVolume(k, 0));
          sc.setPreview(false);
          this.syncSoundDom();
        });
      }

      // DawnUI 07·07 Fisheye Hover & Self-Note save
      if (this.fisheyeListEl) {
        this.fisheyeListEl.addEventListener("mousemove", (e) => {
          const item = e.target.closest(".fisheye-item");
          if (item) {
            this.fisheyeHover = true;
            this.fisheyeFocus.setTarget(Number(item.dataset.idx) || 0);
          }
        });
        this.fisheyeListEl.addEventListener("mouseleave", () => {
          this.fisheyeHover = false;
        });
      }
      const saveSelf = () => {
        if (!this.selfNoteInput) return;
        const txt = this.selfNoteInput.value.trim().slice(0, 40);
        this.decor.setNextSelfNote(txt);
        showToast(txt ? "💌 已存入，下次拆礼盒时优先出现！" : "已清空给自己的预留纸条");
      };
      if (this.selfNoteSaveBtn) this.selfNoteSaveBtn.addEventListener("click", saveSelf);
      if (this.selfNoteInput) {
        this.selfNoteInput.addEventListener("keydown", (e) => {
          if (e.key === "Enter") { e.preventDefault(); saveSelf(); }
        });
      }
    }

    update(dt) {
      if (this.state === "running") {
        this.remainingSecs = Math.max(0, this.remainingSecs - dt);
        this.sheenPhase = (this.sheenPhase + dt) % 8.5;
        if (this.remainingSecs <= 0) {
          if (this.mode === "focus") {
            this.sfx.playChime();
            this.decor.recordFocusCompletion(Math.max(1, Math.round(this.durationSecs / 60)));
            this.decor.dropNewGift("pomodoro", false);
            this.bounceSpring.snap(0);
            this.bounceSpring.velocity = 9.5;
            this.bellShake = 1;
            showToast("🎉 专注完成！树下掉落了一个新礼盒~");
            if (this.autoBreak) {
              this.mode = "break";
              this.remainingSecs = this.breakDurationSecs;
              this.state = "running";
            } else {
              this.state = "idle";
              this.durationSecs = this.customMinutes * 60;
              this.remainingSecs = this.durationSecs;
            }
          } else {
            this.mode = "focus";
            this.state = "idle";
            this.durationSecs = this.customMinutes * 60;
            this.remainingSecs = this.durationSecs;
          }
          this._syncUiDom();
          this.onStateChange();
        }
      } else {
        this.sheenPhase = 0;
      }

      const txt = this.formattedTime();
      if (txt !== this.odometer.text) {
        this.odometer.setText(txt, true);
        if (this.expanded) this.expBadge.textContent = this.mode === "break" ? "休息中" : this.state === "running" ? "专注中" : txt;
      }

      if (this.holdBtn) {
        const sign = this.holdBtn === "minus" ? -1 : 1;
        const prevG = this.holdGear;
        this.holdElapsed += dt;
        if (this.holdElapsed >= 0.38) {
          let newG = 1;
          let prog = 0;
          if (this.holdElapsed >= 2.48) {
            newG = 25;
            prog = 1;
          } else if (this.holdElapsed >= 1.28) {
            newG = 5;
            prog = clamp((this.holdElapsed - 1.28) / 1.2, 0, 1);
          } else {
            newG = 1;
            prog = clamp((this.holdElapsed - 0.38) / 0.9, 0, 1);
          }
          this.holdGear = newG;
          this.holdGearProg = prog;
          this.gearPill.textContent = `×${newG}`;
          this.gearPill.classList.add("visible");
          const arcEl = this.holdBtn === "minus" ? this.minusArc : this.plusArc;
          arcEl.style.strokeDashoffset = (124 * (1 - prog)).toFixed(1);

          if (newG !== prevG) {
            this.holdAccum = 0;
            this._stepMinutesByGear(sign, newG, true);
          } else {
            const rate = newG === 1 ? 0.13 : newG === 5 ? 0.11 : 0.12;
            this.holdAccum += dt;
            if (this.holdAccum >= rate) {
              this.holdAccum -= rate;
              this._stepMinutesByGear(sign, newG, false);
            }
          }
        }
      }

      this.morphSpring.step(dt);
      this.hoverSpring.step(dt);
      this.presetSpan.step(dt);
      this.presetAlphaSpring.step(dt);
      this.tabSpan.step(dt);
      this.fisheyeFocus.step(dt);
      this.progressSpring.setTarget(this.progress());
      this.progressSpring.step(dt);
      this.bounceSpring.step(dt);
      this.limitBounceSpring.step(dt);
      this.odometer.update(dt);
      if (this.bellShake > 0) this.bellShake = Math.max(0, this.bellShake - dt / 0.85);

      ["fireplace", "wind", "musicbox"].forEach((k) => {
        if (Math.abs(this.vernierOvershoots[k]) > 0.05) {
          this.vernierOvershoots[k] *= Math.exp(-dt * 12);
          if (Math.abs(this.vernierOvershoots[k]) <= 0.05) this.vernierOvershoots[k] = 0;
          this.syncSoundDom();
        }
      });

      if (this.tabSliderEl) {
        const [ts0, ts1] = this.tabSpan.span;
        const tSpan = Math.max(0.55, ts1 - ts0);
        this.tabSliderEl.style.left = `calc(2.5px + ${ts0.toFixed(4)} * (100% - 5px) / 3)`;
        this.tabSliderEl.style.width = `calc(${tSpan.toFixed(4)} * (100% - 5px) / 3)`;
      }

      if (this.activeTab === "journal" && this.fisheyeListEl) {
        const items = [...this.fisheyeListEl.querySelectorAll(".fisheye-item")];
        const fi = this.fisheyeFocus.value;
        items.forEach((btn, idx) => {
          const w = this.fisheyeHover ? 1 + 0.24 * Math.exp(-(((idx - fi) / 1.45) ** 2)) : 1;
          btn.style.transform = `scale(${w.toFixed(3)})`;
          btn.style.fontWeight = w > 1.12 ? "600" : "400";
          btn.classList.toggle("hot", this.fisheyeHover && Math.abs(idx - Math.round(fi)) === 0);
        });
      }

      this.minsLine.style.transform = `translateX(${this.limitBounceSpring.value.toFixed(2)}px)`;

      // Drive DawnUI worm-stretch coral slider in expanded card via WormStretchSpring
      const [ps0, ps1] = this.presetSpan.span;
      const pSpan = Math.max(0.55, ps1 - ps0);
      this.presetSliderEl.style.left = `calc(3px + ${ps0.toFixed(4)} * (100% - 6px) / 4)`;
      this.presetSliderEl.style.width = `calc(${pSpan.toFixed(4)} * (100% - 6px) / 4)`;
      this.presetSliderEl.style.opacity = String(clamp(this.presetAlphaSpring.value, 0, 1));
    }

    paint() {
      if (!this.visible) return;
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      const cw = 356;
      const ch = 406;
      if (this.canvas.width !== cw * dpr || this.canvas.height !== ch * dpr) {
        this.canvas.width = cw * dpr;
        this.canvas.height = ch * dpr;
      }
      const ctx = this.ctx;
      ctx.save();
      ctx.scale(dpr, dpr);
      ctx.clearRect(0, 0, cw, ch);

      const m = this.morphSpring.value;
      const mc = clamp(m, 0, 1);
      const hv = this.hoverSpring.value * clamp(1 - m * 2.5, 0, 1);
      const w = lerp(lerp(168, 268, hv), 300, mc);
      const h = lerp(66, 344, mc);
      const bounceDy = -Math.max(-4, this.bounceSpring.value * 9);
      const x = 178 - w * 0.5;
      const y = 378 - h + bounceDy;
      const radius = lerp(20, 16, mc);

      // Soft multi-layer shadow
      drawSoftShadow(ctx, x, y, w, h, radius, lerp(0.85, 1.0, mc), lerp(11, 15, mc), lerp(2.5, 4, mc));

      // Morphing frosted-mist to cream-white body
      const grad = ctx.createLinearGradient(x, y, x, y + h);
      grad.addColorStop(0, lerpRgba([26, 34, 48, 0.86], [255, 252, 247, 0.985], mc));
      grad.addColorStop(1, lerpRgba([18, 24, 36, 0.91], [252, 246, 238, 0.985], mc));
      ctx.fillStyle = grad;
      ctx.strokeStyle = lerpRgba([255, 246, 232, 0.32], [232, 220, 205, 0.88], mc);
      ctx.lineWidth = 1.05;
      roundRectPath(ctx, x, y, w, h, radius);
      ctx.fill();
      ctx.stroke();

      // Inner warm top specular edge
      ctx.strokeStyle = rgba(255, 255, 255, lerp(0.09, 0.28, mc));
      ctx.lineWidth = 0.9;
      roundRectPath(ctx, x + 1, y + 1, w - 2, h - 2, Math.max(2, radius - 1));
      ctx.stroke();

      // Fluffy cartoon snow cap hugging morphing width
      this._paintSnowCap(ctx, x, y, w);

      // Collapsed pill canvas contents
      const colAlpha = clamp(1 - mc * 3.8, 0, 1);
      if (colAlpha > 0.02) {
        this._paintCollapsed(ctx, x, y, w, h, colAlpha, hv);
      }

      ctx.restore();
    }

    _paintSnowCap(ctx, x, y, w) {
      const x0 = x + 11;
      const span = Math.max(24, w - 22);
      const pt = (u, dy) => [x0 + span * u, y + dy];
      ctx.save();
      ctx.beginPath();
      ctx.moveTo(...pt(0, 1.8));
      ctx.bezierCurveTo(...pt(0.08, -6.2), ...pt(0.22, -7.8), ...pt(0.34, -4.6));
      ctx.bezierCurveTo(...pt(0.45, -8.5), ...pt(0.6, -8.8), ...pt(0.71, -4.8));
      ctx.bezierCurveTo(...pt(0.82, -7.4), ...pt(0.93, -5.8), ...pt(1.0, 1.8));
      ctx.bezierCurveTo(...pt(0.94, 4.4), ...pt(0.84, 2.2), ...pt(0.75, 4.0));
      ctx.bezierCurveTo(...pt(0.64, 5.4), ...pt(0.54, 1.8), ...pt(0.43, 3.6));
      ctx.bezierCurveTo(...pt(0.32, 5.2), ...pt(0.18, 2.0), ...pt(0.08, 4.2));
      ctx.bezierCurveTo(...pt(0.03, 4.4), ...pt(0.01, 3.2), ...pt(0, 1.8));
      ctx.closePath();

      ctx.save();
      ctx.translate(0, 1.8);
      ctx.fillStyle = "rgba(22, 38, 64, 0.16)";
      ctx.fill();
      ctx.restore();

      const sg = ctx.createLinearGradient(0, y - 9, 0, y + 5.5);
      sg.addColorStop(0, "rgba(255, 255, 255, 0.99)");
      sg.addColorStop(0.68, "rgba(242, 248, 255, 0.98)");
      sg.addColorStop(1, "rgba(212, 229, 248, 0.96)");
      ctx.fillStyle = sg;
      ctx.strokeStyle = "rgba(200, 222, 244, 0.75)";
      ctx.lineWidth = 0.9;
      ctx.fill();
      ctx.stroke();
      ctx.restore();
    }

    _paintCollapsed(ctx, x, y, w, h, alpha, hv) {
      const midY = y + (h - 10) * 0.5;
      // Left cute bell or break cup
      ctx.save();
      ctx.translate(x + 23, midY + 1);
      if (this.bellShake > 0) {
        ctx.rotate((18 * this.bellShake * Math.sin(this.bellShake * Math.PI * 6) * Math.PI) / 180);
      }
      if (this.mode === "break") {
        ctx.fillStyle = rgba(238, 122, 102, 0.96 * alpha);
        roundRectPath(ctx, -7, -3.5, 12.5, 11.5, 3);
        ctx.fill();
        ctx.fillStyle = rgba(115, 68, 44, 0.95 * alpha);
        ctx.beginPath();
        ctx.ellipse(-0.8, -3.2, 5.4, 2, 0, 0, Math.PI * 2);
        ctx.fill();
      } else {
        const bg = ctx.createLinearGradient(-6, -7, 6, 5);
        bg.addColorStop(0, rgba(255, 235, 148, 0.98 * alpha));
        bg.addColorStop(0.6, rgba(246, 188, 72, 0.98 * alpha));
        bg.addColorStop(1, rgba(214, 142, 36, 0.98 * alpha));
        ctx.fillStyle = bg;
        ctx.beginPath();
        ctx.moveTo(0, -7.8);
        ctx.bezierCurveTo(-5.5, -7.5, -6.8, -1, -8.2, 4.5);
        ctx.lineTo(8.2, 4.5);
        ctx.bezierCurveTo(6.8, -1, 5.5, -7.5, 0, -7.8);
        ctx.closePath();
        ctx.fill();
        ctx.fillStyle = rgba(218, 136, 36, 0.96 * alpha);
        ctx.beginPath();
        ctx.arc(0, 5.6, 2.2, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = rgba(238, 86, 98, 0.96 * alpha);
        ctx.beginPath();
        ctx.ellipse(-2.5, -7.8, 2.2, 1.5, 0, 0, Math.PI * 2);
        ctx.ellipse(2.5, -7.8, 2.2, 1.5, 0, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();

      // Countdown odometer digits + label cleanly on left-center
      const tLeft = x + 41;
      const tRight = x + w - 12 - hv * 102;
      const tCx = (tLeft + tRight) * 0.5;
      this.odometer.paint(
        ctx,
        tCx,
        y + 22,
        24,
        'bold 18px "Microsoft YaHei UI", sans-serif',
        [250, 252, 255, 0.98],
        alpha,
        7
      );

      const subText = this.label || (this.mode === "break" ? "休息时光 ☕" : this.state === "running" ? "专注进行中" : this.state === "paused" ? "已暂停" : "点击展开 · 专注");
      ctx.save();
      ctx.font = '500 10px "Microsoft YaHei UI", sans-serif';
      ctx.fillStyle = rgba(232, 214, 186, 0.86 * alpha);
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(subText, tCx, y + 41.5, Math.max(60, tRight - tLeft));
      ctx.restore();

      // Warm gold bottom progress bar + sheen + tip snowflake
      const tx = x + 14;
      const ty = y + h - 8.5;
      const tw = w - 28;
      const prog = clamp(this.progressSpring.value, 0, 1);
      ctx.fillStyle = rgba(255, 255, 255, 0.16 * alpha);
      roundRectPath(ctx, tx, ty, tw, 3.5, 1.75);
      ctx.fill();

      if (prog > 0.005) {
        const fw = Math.max(4, tw * prog);
        const fg = ctx.createLinearGradient(tx, ty, tx + fw, ty);
        if (this.mode === "break") {
          fg.addColorStop(0, rgba(102, 212, 166, 0.96 * alpha));
          fg.addColorStop(1, rgba(186, 246, 216, 0.99 * alpha));
        } else {
          fg.addColorStop(0, rgba(246, 178, 86, 0.96 * alpha));
          fg.addColorStop(1, rgba(255, 228, 152, 0.99 * alpha));
        }
        ctx.fillStyle = fg;
        roundRectPath(ctx, tx, ty, fw, 3.5, 1.75);
        ctx.fill();

        if (this.state === "running" && this.sheenPhase < 1.25) {
          const sp = this.sheenPhase / 1.25;
          ctx.save();
          roundRectPath(ctx, tx, ty, fw, 3.5, 1.75);
          ctx.clip();
          const sx = lerp(tx - 20, tx + fw + 20, sp);
          const shg = ctx.createLinearGradient(sx - 12, ty, sx + 12, ty + 3.5);
          shg.addColorStop(0, "rgba(255,255,255,0)");
          shg.addColorStop(0.5, rgba(255, 255, 255, 0.55 * alpha));
          shg.addColorStop(1, "rgba(255,255,255,0)");
          ctx.fillStyle = shg;
          ctx.fillRect(tx, ty, fw, 3.5);
          ctx.restore();
        }

        const tipX = tx + fw;
        const tipY = ty + 1.75;
        const tg = ctx.createRadialGradient(tipX, tipY, 0.5, tipX, tipY, 7.5);
        tg.addColorStop(0, rgba(255, 242, 185, 0.72 * alpha));
        tg.addColorStop(1, "rgba(255, 232, 160, 0)");
        ctx.fillStyle = tg;
        ctx.beginPath();
        ctx.arc(tipX, tipY, 7.5, 0, Math.PI * 2);
        ctx.fill();

        ctx.save();
        ctx.translate(tipX, tipY);
        ctx.rotate(prog * Math.PI);
        ctx.strokeStyle = rgba(255, 252, 240, 0.96 * alpha);
        ctx.lineWidth = 1;
        for (let k = 0; k < 3; k++) {
          const a = (k * Math.PI) / 3;
          ctx.beginPath();
          ctx.moveTo(-Math.sin(a) * 3, -Math.cos(a) * 3);
          ctx.lineTo(Math.sin(a) * 3, Math.cos(a) * 3);
          ctx.stroke();
        }
        ctx.restore();
      }
    }
  }

  // =========================================================================
  // 7B. DawnUI 07·36 Snooze Picker & 07·16 Custom Hotkey Recorder
  // =========================================================================
  const SNOOZE_KNOTS = [
    [0.0, 15, 5],
    [0.25, 60, 10],
    [0.55, 240, 15],
    [0.8, 480, 30],
    [1.0, 960, 30],
  ];

  class SnoozePickerController {
    constructor(app) {
      this.app = app;
      this.modal = document.getElementById("snooze-modal");
      this.badge = document.getElementById("snooze-dur-badge");
      this.hint = document.getElementById("snooze-resume-hint");
      this.ruler = document.getElementById("snooze-ruler");
      this.nightBand = document.getElementById("snooze-night-band");
      this.fill = document.getElementById("snooze-track-fill");
      this.thumb = document.getElementById("snooze-thumb");
      this.presetsEl = document.getElementById("snooze-presets");
      this.selectedMinutes = 60;
      this.isOpen = false;
      this._bind();
      this._sync();
    }

    _xForMins(mins) {
      const m = clamp(mins, 15, 960);
      for (let i = 0; i < SNOOZE_KNOTS.length - 1; i++) {
        const [f0, a] = SNOOZE_KNOTS[i];
        const [f1, b] = SNOOZE_KNOTS[i + 1];
        if (m <= b) return f0 + ((m - a) / Math.max(1, b - a)) * (f1 - f0);
      }
      return 1;
    }

    _minsForX(frac) {
      const f = clamp(frac, 0, 1);
      for (let i = 0; i < SNOOZE_KNOTS.length - 1; i++) {
        const [f0, a, step0] = SNOOZE_KNOTS[i];
        const [f1, b] = SNOOZE_KNOTS[i + 1];
        if (f <= f1) {
          const raw = a + ((f - f0) / Math.max(1e-5, f1 - f0)) * (b - a);
          return clamp(Math.round(raw / step0) * step0, 15, 960);
        }
      }
      return 960;
    }

    _presets() {
      const now = new Date();
      const t20 = new Date(now);
      t20.setHours(20, 0, 0, 0);
      if (t20 <= now) t20.setDate(t20.getDate() + 1);
      const t9 = new Date(now);
      t9.setHours(9, 0, 0, 0);
      if (t9 <= now) t9.setDate(t9.getDate() + 1);
      return [
        { label: "30 分", mins: 30 },
        { label: "1 小时", mins: 60 },
        { label: "2 小时", mins: 120 },
        { label: "今晚 20:00", mins: clamp(Math.round((t20 - now) / 60000), 30, 960) },
        { label: "明早 09:00", mins: clamp(Math.round((t9 - now) / 60000), 120, 960) },
      ];
    }

    _formatDur(mins) {
      if (mins < 60) return `${mins} 分钟`;
      const h = Math.floor(mins / 60);
      const r = mins % 60;
      return r ? `${h} 小时 ${r} 分` : `${h} 小时`;
    }

    _sync() {
      const frac = this._xForMins(this.selectedMinutes);
      if (this.badge) this.badge.textContent = this._formatDur(this.selectedMinutes);
      if (this.fill) this.fill.style.width = `${(frac * 100).toFixed(2)}%`;
      if (this.thumb) this.thumb.style.left = `${(frac * 100).toFixed(2)}%`;
      const resDate = new Date(Date.now() + this.selectedMinutes * 60000);
      const dayTag = resDate.getDate() !== new Date().getDate() ? "明日 " : "";
      if (this.hint) {
        this.hint.textContent = `预计恢复：${dayTag}${String(resDate.getHours()).padStart(2, "0")}:${String(resDate.getMinutes()).padStart(2, "0")}`;
      }
      if (this.nightBand) {
        const nStart = new Date(); nStart.setHours(22, 0, 0, 0);
        const nEnd = new Date(nStart); nEnd.setDate(nEnd.getDate() + 1); nEnd.setHours(7, 0, 0, 0);
        const m0 = clamp((nStart - Date.now()) / 60000, 15, 960);
        const m1 = clamp((nEnd - Date.now()) / 60000, 15, 960);
        const x0 = this._xForMins(m0) * 100;
        const x1 = this._xForMins(m1) * 100;
        this.nightBand.style.left = `${x0.toFixed(1)}%`;
        this.nightBand.style.width = `${Math.max(4, x1 - x0).toFixed(1)}%`;
      }
      if (this.presetsEl) {
        const list = this._presets();
        this.presetsEl.innerHTML = "";
        list.forEach((p) => {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "snooze-chip" + (Math.abs(p.mins - this.selectedMinutes) <= 5 ? " active" : "");
          btn.textContent = p.label;
          btn.addEventListener("click", () => {
            this.selectedMinutes = p.mins;
            this._sync();
          });
          this.presetsEl.appendChild(btn);
        });
      }
    }

    _bind() {
      if (!this.modal) return;
      document.getElementById("snooze-cancel").addEventListener("click", () => this.close());
      document.getElementById("snooze-confirm").addEventListener("click", () => {
        this.app.startSnooze(this.selectedMinutes * 60);
        this.close();
      });
      this.ruler.addEventListener("pointerdown", (e) => {
        if (e.button !== 0) return;
        const updateX = (cx) => {
          const r = this.ruler.getBoundingClientRect();
          const frac = clamp((cx - r.left) / Math.max(60, r.width), 0, 1);
          let mins = this._minsForX(frac);
          for (const p of this._presets()) {
            if (Math.abs(this._xForMins(p.mins) - frac) < 0.032) mins = p.mins;
          }
          this.selectedMinutes = mins;
          this._sync();
        };
        updateX(e.clientX);
        const onMove = (ev) => updateX(ev.clientX);
        const onUp = () => {
          document.removeEventListener("pointermove", onMove);
          document.removeEventListener("pointerup", onUp);
        };
        document.addEventListener("pointermove", onMove);
        document.addEventListener("pointerup", onUp);
      });
    }

    open() {
      if (this.app.hotkeyCtrl) this.app.hotkeyCtrl.close();
      this._sync();
      this.isOpen = true;
      this.modal.classList.remove("hidden");
    }

    close() {
      this.isOpen = false;
      if (this.modal) this.modal.classList.add("hidden");
    }
  }

  class HotkeyRecorderController {
    constructor(app) {
      this.app = app;
      this.modal = document.getElementById("hotkey-modal");
      this.rowsEl = document.getElementById("hotkey-rows");
      this.statusEl = document.getElementById("hotkey-status");
      this.defaults = { snowman: "Ctrl+Shift+S", debug: "Ctrl+Shift+D", pomodoro: "Ctrl+Shift+P" };
      this.specs = [
        { slot: "snowman", label: "滚雪球堆雪人" },
        { slot: "debug", label: "调试窗口红线" },
        { slot: "pomodoro", label: "显示 / 隐藏番茄钟" },
      ];
      this.bindings = this._load();
      this.recordingSlot = null;
      this.candMods = new Set();
      this.candKey = null;
      this.isOpen = false;
      this._bind();
      this._renderRows();
    }

    _load() {
      const res = { ...this.defaults };
      try {
        const raw = JSON.parse(localStorage.getItem("cd_demo_hotkeys_v1") || "null");
        if (raw && typeof raw === "object") {
          for (const k of ["snowman", "debug", "pomodoro"]) {
            if (typeof raw[k] === "string") res[k] = raw[k].slice(0, 32);
          }
        }
      } catch (_) {}
      return res;
    }

    _save() {
      try { localStorage.setItem("cd_demo_hotkeys_v1", JSON.stringify(this.bindings)); } catch (_) {}
      this.app.syncGuideKbdLabels();
    }

    _normalizeKeyName(e) {
      const k = e.key;
      if (!k || ["Control", "Shift", "Alt", "Meta"].includes(k)) return null;
      if (k.length === 1 && /[a-z0-9]/i.test(k)) return k.toUpperCase();
      if (/^F([1-9]|1[0-2])$/i.test(k)) return k.toUpperCase();
      if (k === " ") return "Space";
      return null;
    }

    _formatCombo(mods, key) {
      const order = ["Ctrl", "Shift", "Alt"];
      const parts = order.filter((m) => mods.has(m));
      if (key) parts.push(key);
      return parts.join("+");
    }

    _setStatus(msg, isError = false) {
      if (!this.statusEl) return;
      this.statusEl.textContent = msg;
      this.statusEl.classList.toggle("error", Boolean(isError));
    }

    _renderRows(clashSlot = null) {
      if (!this.rowsEl) return;
      this.rowsEl.innerHTML = "";
      this.specs.forEach(({ slot, label }) => {
        const row = document.createElement("div");
        const isRec = this.recordingSlot === slot;
        row.className = "hotkey-row" + (isRec ? " recording" : "") + (clashSlot === slot ? " clash" : "");
        const lbl = document.createElement("span");
        lbl.className = "hotkey-slot-label";
        lbl.textContent = label;
        row.appendChild(lbl);

        const caps = document.createElement("span");
        caps.className = "hotkey-caps";
        const comboStr = isRec && (this.candMods.size || this.candKey)
          ? this._formatCombo(this.candMods, this.candKey)
          : this.bindings[slot] || "未绑定";
        comboStr.split("+").forEach((part) => {
          const cap = document.createElement("span");
          cap.className = "keycap";
          cap.textContent = part;
          caps.appendChild(cap);
        });
        row.appendChild(caps);

        const recBtn = document.createElement("button");
        recBtn.type = "button";
        recBtn.className = "hotkey-rec-btn" + (isRec ? " active" : "");
        recBtn.textContent = isRec ? "录制中..." : "录制";
        recBtn.addEventListener("click", () => {
          this.recordingSlot = isRec ? null : slot;
          this.candMods.clear();
          this.candKey = null;
          this._setStatus(this.recordingSlot ? "按住组合键，全部松开自动保存（Backspace 清空 / Esc 取消）" : "已取消录制");
          this._renderRows();
        });
        row.appendChild(recBtn);
        this.rowsEl.appendChild(row);
      });
    }

    _bind() {
      if (!this.modal) return;
      document.getElementById("hotkey-close").addEventListener("click", () => this.close());
      document.getElementById("hotkey-done").addEventListener("click", () => this.close());
      document.getElementById("hotkey-reset").addEventListener("click", () => {
        this.bindings = { ...this.defaults };
        this.recordingSlot = null;
        this._save();
        this._setStatus("✓ 已恢复默认快捷键");
        this._renderRows();
      });

      window.addEventListener("keydown", (e) => {
        if (!this.isOpen) return;
        if (e.key === "Escape") {
          e.preventDefault();
          if (this.recordingSlot) {
            this.recordingSlot = null;
            this.candMods.clear();
            this.candKey = null;
            this._setStatus("已取消录制");
            this._renderRows();
          } else {
            this.close();
          }
          return;
        }
        if (!this.recordingSlot) return;
        e.preventDefault();
        e.stopPropagation();
        if (e.key === "Backspace" && !e.ctrlKey && !e.altKey && !e.shiftKey) {
          this.bindings[this.recordingSlot] = "";
          this.recordingSlot = null;
          this._save();
          this._setStatus("已清空该快捷键");
          this._renderRows();
          return;
        }
        if (e.ctrlKey) this.candMods.add("Ctrl");
        if (e.shiftKey) this.candMods.add("Shift");
        if (e.altKey) this.candMods.add("Alt");
        const nk = this._normalizeKeyName(e);
        if (nk) this.candKey = nk;
        this._renderRows();
      });

      window.addEventListener("keyup", (e) => {
        if (!this.isOpen || !this.recordingSlot) return;
        if (!e.ctrlKey && !e.shiftKey && !e.altKey && this.candKey) {
          const isFn = /^F\d+$/.test(this.candKey);
          const hasValidMod = this.candMods.has("Ctrl") || this.candMods.has("Alt");
          if (!isFn && !hasValidMod) {
            this._setStatus("请配合 Ctrl 或 Alt 修饰键使用", true);
            const clSlot = this.recordingSlot;
            this.candMods.clear();
            this.candKey = null;
            this._renderRows(clSlot);
            return;
          }
          const combo = this._formatCombo(this.candMods, this.candKey);
          const clash = this.specs.find((s) => s.slot !== this.recordingSlot && (this.bindings[s.slot] || "").toLowerCase() === combo.toLowerCase());
          if (clash) {
            this._setStatus(`冲突：已被「${clash.label}」占用`, true);
            this.candMods.clear();
            this.candKey = null;
            this._renderRows(clash.slot);
            return;
          }
          this.bindings[this.recordingSlot] = combo;
          this.recordingSlot = null;
          this.candMods.clear();
          this.candKey = null;
          this._save();
          this._setStatus(`✓ 已保存 ${combo}`);
          this._renderRows();
        }
      });
    }

    open() {
      if (this.app.snoozeCtrl) this.app.snoozeCtrl.close();
      this.recordingSlot = null;
      this.isOpen = true;
      this._renderRows();
      this.modal.classList.remove("hidden");
    }

    close() {
      this.isOpen = false;
      this.recordingSlot = null;
      if (this.modal) this.modal.classList.add("hidden");
    }
  }

  // =========================================================================
  // 8. Modern Rounded Tray Menu (Spring Slider, Pop/Fade, 60ms Submenu)
  // =========================================================================
  const TRAY_ICONS = {
    pause: '<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><line x1="5.5" y1="3.5" x2="5.5" y2="12.5"/><line x1="10.5" y1="3.5" x2="10.5" y2="12.5"/></svg>',
    play: '<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"><polygon points="5,3.5 12,8 5,12.5"/></svg>',
    snooze: '<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"><path d="M9.6 2.6A5.6 5.6 0 1 0 13.4 10.4A4.3 4.3 0 0 1 9.6 2.6Z"/></svg>',
    snow: '<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"><line x1="8" y1="2" x2="8" y2="14"/><line x1="2.8" y1="5" x2="13.2" y2="11"/><line x1="13.2" y1="5" x2="2.8" y2="11"/></svg>',
    wind: '<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"><path d="M2 5.5H10.5C12.2 5.5 12.2 3 10.4 3"/><path d="M2 8.5H13.2"/><path d="M3 11.5H9.5C11 11.5 11 14 9.3 14"/></svg>',
    decor: '<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"><path d="M7 2C7 5.5 10.5 6.8 11.5 7.2C8.5 7.6 7.4 9.5 7 12C6.6 9.5 5.5 7.6 2.5 7.2C5.5 6.8 7 5.5 7 2Z"/><path d="M12 10V13.5M10.2 11.8H13.8"/></svg>',
    pin: '<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.4"><path d="M8 14C4.2 10 4 4.2 8 2.4C12 4.2 11.8 10 8 14Z"/><circle cx="8" cy="6.8" r="1.4"/></svg>',
    interact: '<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"><path d="M3 13L10 6"/><path d="M11.5 2.5V6M9.8 4.2H13.2"/></svg>',
    settings: '<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"><line x1="2.5" y1="5.2" x2="13.5" y2="5.2"/><line x1="2.5" y1="10.8" x2="13.5" y2="10.8"/><circle cx="6" cy="5.2" r="1.6" fill="#fff"/><circle cx="10" cy="10.8" r="1.6" fill="#fff"/></svg>',
    reset: '<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"><path d="M13 6A5 5 0 1 0 13.4 10"/><path d="M13.2 3V6.3H9.9"/></svg>',
  };

  class TrayMenuController {
    constructor(app) {
      this.app = app;
      this.rootEl = document.getElementById("tray-menu-root");
      this.subEl = document.getElementById("tray-submenu-root");
      this.rootRowsEl = document.getElementById("tray-menu-rows");
      this.subRowsEl = document.getElementById("tray-submenu-rows");
      this.rootSliderEl = document.getElementById("tray-root-slider");
      this.subSliderEl = document.getElementById("tray-sub-slider");
      this.giftCtxEl = document.getElementById("gift-ctx-menu");
      this.trayBtn = document.getElementById("tray-btn");

      this.isOpen = false;
      this.isClosing = false;
      this.closeElapsed = 0;
      this.activeSubKey = null;
      this.subOpenTimer = null;
      this.subCloseTimer = null;

      this.openSpring = new SpringPhysics(1, 1, SPRING_POP[0], SPRING_POP[1]);
      this.subOpenSpring = new SpringPhysics(1, 1, SPRING_POP[0], SPRING_POP[1]);
      this.rootHiSpan = new WormStretchSpring(0, 31);
      this.rootHiA = new SpringPhysics(0, 0, SPRING_SLIDE[0], SPRING_SLIDE[1]);
      this.subHiSpan = new WormStretchSpring(0, 31);
      this.subHiA = new SpringPhysics(0, 0, SPRING_SLIDE[0], SPRING_SLIDE[1]);
      this.safeTri = new SafeTriangleGuard(6);
      this.deferredHover = null;
      this.safeTriTimer = null;
      this.lastPointer = [0, 0];
      this.armedKey = null;
      this.armedUntil = 0;
      this.armedBarEl = null;
      this.ctxGiftId = null;

      document.addEventListener("mousemove", (e) => {
        if (!this.isOpen || this.isClosing) return;
        this.lastPointer = [e.clientX, e.clientY];
        this.safeTri.record(e.clientX, e.clientY, performance.now() / 1000);
      });

      this.trayBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        this.trayBtn.classList.remove("pulse-hint");
        if (this.isOpen && !this.isClosing) this.closeAll();
        else this.openMenu();
      });

      document.getElementById("btn-remove-gift").addEventListener("click", () => {
        if (this.ctxGiftId != null) {
          this.app.decor.removeGift(this.ctxGiftId);
          this.ctxGiftId = null;
          this.refresh();
        }
        this.closeGiftCtx();
      });

      document.addEventListener("pointerdown", (e) => {
        if (this.isOpen && !this.rootEl.contains(e.target) && !this.subEl.contains(e.target) && !this.trayBtn.contains(e.target)) {
          this.closeAll();
        }
        if (!this.giftCtxEl.classList.contains("hidden") && !this.giftCtxEl.contains(e.target)) {
          this.closeGiftCtx();
        }
      });

      window.addEventListener("keydown", (e) => {
        if (e.key === "Escape") {
          if (this.isOpen && !this.subEl.classList.contains("hidden")) {
            e.preventDefault();
            this.closeSubmenu();
            return;
          }
          this.closeAll();
          this.closeGiftCtx();
          return;
        }
        if (!this.isOpen || this.isClosing) return;
        const subOpen = !this.subEl.classList.contains("hidden");
        const activeRows = [...(subOpen ? this.subRowsEl : this.rootRowsEl).querySelectorAll(".tray-row")];
        if (!activeRows.length) return;
        const curIdx = activeRows.findIndex((r) => r.classList.contains("hot"));

        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
          e.preventDefault();
          const delta = e.key === "ArrowDown" ? 1 : -1;
          const nextIdx = curIdx >= 0 ? (curIdx + delta + activeRows.length) % activeRows.length : delta > 0 ? 0 : activeRows.length - 1;
          const btn = activeRows[nextIdx];
          const span = subOpen ? this.subHiSpan : this.rootHiSpan;
          const hiA = subOpen ? this.subHiA : this.rootHiA;
          activeRows.forEach((r) => r.classList.toggle("hot", r === btn));
          const yTop = btn.offsetTop + 1.5;
          span.setSpan(yTop, yTop + Math.max(24, btn.offsetHeight - 3), hiA.value < 0.05);
          hiA.setTarget(1);
        } else if (e.key === "ArrowRight" && !subOpen && curIdx >= 0) {
          const btn = activeRows[curIdx];
          const entry = this._entries().find((it) => it.key === btn.dataset.key);
          if (entry && entry.kind === "submenu") {
            e.preventDefault();
            this._openSubmenu(btn, entry);
            const firstSub = this.subRowsEl.querySelector(".tray-row");
            if (firstSub) {
              firstSub.classList.add("hot");
              const yt = firstSub.offsetTop + 1.5;
              this.subHiSpan.setSpan(yt, yt + Math.max(24, firstSub.offsetHeight - 3), true);
              this.subHiA.snap(1);
            }
          }
        } else if (e.key === "ArrowLeft" && subOpen) {
          e.preventDefault();
          this.closeSubmenu();
        } else if (e.key === "Enter" && curIdx >= 0) {
          e.preventDefault();
          activeRows[curIdx].click();
        }
      });
    }

    _entries() {
      const { snow, physics, decor, pomo, sleigh, cornerFrost, daylight } = this.app;
      const snowLabels = { light: "小雪", medium: "中雪", heavy: "大雪", blizzard: "暴风雪" };
      const windLabels = { none: "无风", breeze: "微风", strong: "强风", gust: "阵风" };
      const posLabels = { bottom_right: "右下角", bottom_left: "左下角", draggable: "自由拖拽" };
      const decorCount = [
        decor.showLights,
        decor.showTaskbarSnow,
        decor.showTree,
        decor.showSnowman,
        physics.iciclesEnabled,
        pomo.visible,
        sleigh.enabled,
        cornerFrost.enabled,
      ].filter(Boolean).length;
      const isSnoozed = this.app.isSnoozed();
      const remMins = isSnoozed ? Math.max(1, Math.round(this.app.snoozeRemainingSecs() / 60)) : 0;

      return [
        {
          key: "pause",
          kind: "action",
          icon: snow.paused ? "play" : "pause",
          label: snow.paused ? "继续下雪" : "暂停下雪",
          value: snow.paused ? "已暂停" : "",
          close: true,
          action: () => { snow.paused = !snow.paused; },
        },
        {
          key: "snooze_picker",
          kind: "action",
          icon: "snooze",
          label: isSnoozed ? `恢复下雪（余 ${remMins} 分钟）` : "稍后恢复免打扰...",
          value: isSnoozed ? "立即恢复" : "",
          close: true,
          action: () => {
            if (isSnoozed) this.app.cancelSnooze();
            else this.app.snoozeCtrl.open();
          },
        },
        { kind: "sep" },
        {
          key: "snow_intensity",
          kind: "submenu",
          icon: "snow",
          label: "雪量",
          value: snowLabels[snow.intensity],
          children: ["light", "medium", "heavy", "blizzard"].map((k) => ({
            key: `snow_${k}`,
            kind: "radio",
            label: snowLabels[k],
            checked: snow.intensity === k,
            close: true,
            action: () => { snow.setIntensity(k); },
          })),
        },
        {
          key: "wind_mode",
          kind: "submenu",
          icon: "wind",
          label: "风力",
          value: windLabels[snow.windMode],
          children: ["none", "breeze", "strong", "gust"].map((k) => ({
            key: `wind_${k}`,
            kind: "radio",
            label: windLabels[k],
            checked: snow.windMode === k,
            close: true,
            action: () => { snow.setWindMode(k); },
          })),
        },
        { kind: "sep" },
        {
          key: "decorations",
          kind: "submenu",
          icon: "decor",
          label: "桌面装饰",
          value: `${decorCount}/8`,
          children: [
            { key: "dl", kind: "toggle", label: "任务栏灯串", checked: decor.showLights, action: () => { decor.showLights = !decor.showLights; } },
            { key: "ds", kind: "toggle", label: "任务栏积雪", checked: decor.showTaskbarSnow, action: () => { decor.showTaskbarSnow = !decor.showTaskbarSnow; physics.taskbarSnowEnabled = decor.showTaskbarSnow; } },
            { key: "dt", kind: "toggle", label: "圣诞树", checked: decor.showTree, action: () => { decor.showTree = !decor.showTree; } },
            { key: "dm", kind: "toggle", label: "雪人", checked: decor.showSnowman, action: () => { decor.showSnowman = !decor.showSnowman; } },
            { key: "di", kind: "toggle", label: "窗角冰凌", checked: physics.iciclesEnabled, action: () => { physics.iciclesEnabled = !physics.iciclesEnabled; } },
            { key: "dp", kind: "toggle", label: "番茄钟挂件", checked: pomo.visible, action: () => { pomo.visible ? pomo.hideWidget() : pomo.showWidget(false); } },
            { key: "dsl", kind: "toggle", label: "整点驯鹿雪橇", checked: sleigh.enabled, action: () => { sleigh.enabled = !sleigh.enabled; } },
            { key: "dcf", kind: "toggle", label: "闲置边角霜花", checked: cornerFrost.enabled, action: () => { cornerFrost.enabled = !cornerFrost.enabled; } },
            { kind: "sep" },
            { kind: "hdr", label: "圣诞树大小" },
            ...[160, 200, 250].map((h) => ({
              key: `th_${h}`,
              kind: "radio",
              label: h === 160 ? "小 (160px)" : h === 200 ? "中 (200px)" : "大 (250px)",
              checked: decor.treeHeight === h,
              action: () => { decor.treeHeight = h; decor._layoutTreeAndSnowman(); },
            })),
            { kind: "sep" },
            { kind: "hdr", label: "圣诞树灯效" },
            { key: "lg", kind: "radio", label: "暖金微呼吸", checked: decor.treeLightMode === "warm_gold", action: () => { decor.treeLightMode = "warm_gold"; } },
            { key: "lm", kind: "radio", label: "节日彩灯微呼吸", checked: decor.treeLightMode === "festive_multi", action: () => { decor.treeLightMode = "festive_multi"; } },
          ],
        },
        {
          key: "tree_pos",
          kind: "submenu",
          icon: "pin",
          label: "圣诞树位置",
          value: posLabels[decor.treePosMode],
          children: [
            { key: "pr", kind: "radio", label: "右下角", checked: decor.treePosMode === "bottom_right", close: true, action: () => { decor.treePosMode = "bottom_right"; decor._layoutTreeAndSnowman(); } },
            { key: "pl", kind: "radio", label: "左下角", checked: decor.treePosMode === "bottom_left", close: true, action: () => { decor.treePosMode = "bottom_left"; decor._layoutTreeAndSnowman(); } },
            { key: "pd", kind: "radio", label: "允许自由拖拽", checked: decor.treePosMode === "draggable", close: true, action: () => { decor.treePosMode = "draggable"; showToast("🎄 现在可按住圣诞树沿任务栏水平拖动位置"); } },
          ],
        },
        { kind: "sep" },
        {
          key: "interactions",
          kind: "submenu",
          icon: "interact",
          label: "互动",
          children: [
            { key: "isp", kind: "toggle", label: "显示番茄钟", checked: pomo.visible, action: () => { pomo.visible ? pomo.hideWidget() : pomo.showWidget(false); } },
            { key: "iop", kind: "action", label: pomo.expanded ? "收起番茄钟设置" : "打开番茄钟", value: "自定义时长", close: true, action: () => { pomo.expanded ? pomo.collapse(false) : pomo.showWidget(true); } },
            { key: "ipm", kind: "action", label: pomo.state === "running" ? `暂停专注 (${pomo.formattedTime()})` : `开启 ${pomo.customMinutes} 分钟专注`, close: true, action: () => pomo.toggleStartPause() },
            { key: "ip5", kind: "action", label: "5 秒体验掉礼盒", close: true, action: () => { pomo.startSecondsTest(5); showToast("⏱️ 5 秒专注开始！"); } },
            { key: "isnd", kind: "action", label: "环境白噪音混音", value: "游标卡尺", close: true, action: () => { pomo.switchTab("sound"); pomo.showWidget(true); } },
            { key: "ijrn", kind: "action", label: "冬日手账与回忆", value: `${decor.focusSessionsCompleted}次`, close: true, action: () => { pomo.switchTab("journal"); pomo.showWidget(true); } },
            { kind: "sep" },
            { key: "isb", kind: "action", label: "开始滚雪球堆雪人", close: true, action: () => decor.startSnowballBuilder() },
            { key: "ish", kind: "action", label: "摇晃圣诞树抖雪", close: true, action: () => decor.triggerTreeShake() },
            { key: "ifl", kind: "action", label: "立即放飞驯鹿雪橇", close: true, action: () => this.app.triggerSleighFlyby() },
            { key: "ig+", kind: "action", label: "立即掉落一个礼盒", close: true, action: () => decor.dropNewGift("manual", false) },
            { key: "ics", kind: "action", label: "清除全部积雪", guarded: true, guardLabel: "再点确认清除积雪", close: true, action: () => physics.clearAllSnow() },
            { key: "icg", kind: "action", label: "一键清理礼盒", guarded: true, guardLabel: "再点确认清理礼盒", value: decor.gifts.length ? String(decor.gifts.length) : "", close: true, action: () => decor.clearGifts() },
          ],
        },
        {
          key: "settings",
          kind: "submenu",
          icon: "settings",
          label: "设置",
          children: [
            { key: "sws", kind: "toggle", label: "窗口积雪联动", checked: physics.windowSnowEnabled, action: () => { physics.windowSnowEnabled = !physics.windowSnowEnabled; } },
            { key: "sms", kind: "toggle", label: "鼠标扫雪", checked: physics.mouseSweepEnabled, action: () => { physics.mouseSweepEnabled = !physics.mouseSweepEnabled; } },
            { key: "ssx", kind: "toggle", label: "交互音效", checked: this.app.sfx.enabled, action: () => { this.app.sfx.enabled = !this.app.sfx.enabled; } },
            { key: "sag", kind: "toggle", label: "Alt 靠近树体微透", checked: decor.altGhostEnabled, action: () => { decor.altGhostEnabled = !decor.altGhostEnabled; } },
            { key: "sdl", kind: "toggle", label: "昼夜自然光效", checked: daylight.enabled, action: () => { daylight.enabled = !daylight.enabled; } },
            { key: "sdb", kind: "toggle", label: "调试窗口红线", checked: this.app.debugMode, action: () => { this.app.toggleDebug(); } },
            { key: "shk", kind: "action", label: "自定义快捷键...", value: this.app.hotkeyCtrl.bindings.snowman || "未绑定", close: true, action: () => this.app.hotkeyCtrl.open() },
          ],
        },
        { kind: "sep" },
        {
          key: "reset_layout",
          kind: "action",
          icon: "reset",
          label: "重置窗口与演示状态",
          close: true,
          action: () => this.app.resetDemoLayout(),
        },
      ];
    }

    _buildRows(container, entries, isSub) {
      container.innerHTML = "";
      entries.forEach((entry) => {
        if (entry.kind === "sep") {
          const sep = document.createElement("div");
          sep.className = "tray-sep";
          container.appendChild(sep);
          return;
        }
        if (entry.kind === "hdr") {
          const hdr = document.createElement("div");
          hdr.className = "tray-hdr";
          hdr.textContent = entry.label;
          container.appendChild(hdr);
          return;
        }
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "tray-row";
        btn.dataset.key = entry.key;

        const left = document.createElement("span");
        left.className = "tray-row-left";
        if (!isSub && entry.icon && TRAY_ICONS[entry.icon]) {
          const ic = document.createElement("span");
          ic.className = "tray-icon";
          ic.innerHTML = TRAY_ICONS[entry.icon];
          left.appendChild(ic);
        }
        const lbl = document.createElement("span");
        lbl.textContent = entry.label;
        left.appendChild(lbl);
        btn.appendChild(left);

        const right = document.createElement("span");
        right.className = "tray-row-right";
        if (entry.kind === "submenu") {
          if (entry.value) {
            const v = document.createElement("span");
            v.textContent = entry.value;
            right.appendChild(v);
          }
          const chv = document.createElement("span");
          chv.textContent = "›";
          chv.style.fontSize = "14px";
          right.appendChild(chv);
        } else if (entry.kind === "radio" || entry.kind === "toggle") {
          if (entry.checked) {
            const c = document.createElement("span");
            c.className = "tray-check";
            c.textContent = "✓";
            right.appendChild(c);
          } else if (entry.kind === "toggle") {
            const u = document.createElement("span");
            u.className = "tray-uncheck";
            right.appendChild(u);
          }
        } else if (entry.value) {
          const v = document.createElement("span");
          v.textContent = entry.value;
          right.appendChild(v);
        }
        btn.appendChild(right);

        btn.addEventListener("mouseenter", (e) => {
          this.lastPointer = [e.clientX, e.clientY];
          this._onRowHover(btn, entry, isSub);
        });
        btn.addEventListener("click", (e) => {
          e.stopPropagation();
          if (entry.kind === "submenu") {
            this._openSubmenu(btn, entry);
            return;
          }
          if (entry.guarded) {
            const now = performance.now();
            if (this.armedKey === entry.key && now < this.armedUntil) {
              this._clearArmed();
            } else {
              this._armRow(btn, entry);
              return;
            }
          } else {
            this._clearArmed();
          }
          if (entry.action) entry.action();
          if (entry.close) {
            this.closeAll();
          } else {
            this.refresh();
          }
        });
        container.appendChild(btn);
      });
    }

    _clearArmed() {
      this.armedKey = null;
      this.armedUntil = 0;
      this.armedBarEl = null;
      document.querySelectorAll(".tray-row.armed").forEach((el) => {
        el.classList.remove("armed");
        const bar = el.querySelector(".tray-arm-bar");
        if (bar) bar.remove();
      });
    }

    _armRow(btn, entry) {
      this._clearArmed();
      this.armedKey = entry.key;
      this.armedUntil = performance.now() + 3500;
      btn.classList.add("armed");
      const lblSpan = btn.querySelector(".tray-row-left span:last-child");
      if (lblSpan) lblSpan.textContent = entry.guardLabel || "再次点击确认";
      const bar = document.createElement("span");
      bar.className = "tray-arm-bar";
      btn.appendChild(bar);
      this.armedBarEl = bar;
    }

    _applyRootHover(btn, entry) {
      this.rootRowsEl.querySelectorAll(".tray-row").forEach((r) => r.classList.toggle("hot", r === btn));
      const yTop = btn.offsetTop + 1.5;
      const yBot = yTop + Math.max(24, btn.offsetHeight - 3);
      this.rootHiSpan.setSpan(yTop, yBot, this.rootHiA.value < 0.05);
      this.rootHiA.setTarget(1);

      clearTimeout(this.subOpenTimer);
      clearTimeout(this.subCloseTimer);
      if (entry.kind === "submenu") {
        this.subOpenTimer = setTimeout(() => {
          if (this.isOpen && !this.isClosing) this._openSubmenu(btn, entry);
        }, 60);
      } else if (!this.subEl.classList.contains("hidden")) {
        this.subCloseTimer = setTimeout(() => this.closeSubmenu(), 160);
      }
    }

    _onRowHover(btn, entry, isSub) {
      if (isSub) {
        this.deferredHover = null;
        clearTimeout(this.safeTriTimer);
        clearTimeout(this.subCloseTimer);
        this.safeTri.reset();
        this.subRowsEl.querySelectorAll(".tray-row").forEach((r) => r.classList.toggle("hot", r === btn));
        const yTop = btn.offsetTop + 1.5;
        const yBot = yTop + Math.max(24, btn.offsetHeight - 3);
        this.subHiSpan.setSpan(yTop, yBot, this.subHiA.value < 0.05);
        this.subHiA.setTarget(1);
        return;
      }

      if (!this.subEl.classList.contains("hidden") && entry.key !== this.activeSubKey) {
        const subRect = this.subEl.getBoundingClientRect();
        const nowSec = performance.now() / 1000;
        if (this.safeTri.shouldHold(this.lastPointer[0], this.lastPointer[1], subRect, nowSec, 0.30)) {
          this.deferredHover = { btn, entry };
          clearTimeout(this.subCloseTimer);
          clearTimeout(this.safeTriTimer);
          this.safeTriTimer = setTimeout(() => {
            if (this.deferredHover && this.isOpen && !this.isClosing) {
              const { btn: db, entry: de } = this.deferredHover;
              this.deferredHover = null;
              this._applyRootHover(db, de);
            }
          }, 310);
          return;
        }
      }
      this.deferredHover = null;
      clearTimeout(this.safeTriTimer);
      this._applyRootHover(btn, entry);
    }

    _openSubmenu(rowBtn, entry) {
      if (!entry.children) return;
      this.activeSubKey = entry.key;
      this._buildRows(this.subRowsEl, entry.children, true);
      this.subHiA.snap(0);
      this.subEl.classList.remove("hidden");

      const rRect = this.rootEl.getBoundingClientRect();
      const rowRect = rowBtn.getBoundingClientRect();
      const subW = this.subEl.offsetWidth;
      const subH = this.subEl.offsetHeight;
      const gap = 5;
      let sx = rRect.right + gap + subW <= window.innerWidth - 8 ? rRect.right + gap : rRect.left - gap - subW;
      sx = clamp(sx, 8, window.innerWidth - subW - 8);
      const sy = clamp(rowRect.top - 7, 8, window.innerHeight - 48 - subH - 8);
      this.subEl.style.left = `${Math.round(sx)}px`;
      this.subEl.style.top = `${Math.round(sy)}px`;
      this.subOpenSpring.snap(0);
      this.subOpenSpring.setTarget(1);
    }

    openMenu() {
      this.closeGiftCtx();
      this.isOpen = true;
      this.isClosing = false;
      this.closeElapsed = 0;
      this.activeSubKey = null;
      this.deferredHover = null;
      clearTimeout(this.safeTriTimer);
      this.safeTri.reset();
      this._clearArmed();
      this.rootHiA.snap(0);
      this._buildRows(this.rootRowsEl, this._entries(), false);
      this.rootEl.classList.remove("hidden");
      this.subEl.classList.add("hidden");

      const tbRect = this.trayBtn.getBoundingClientRect();
      const mw = this.rootEl.offsetWidth;
      const mh = this.rootEl.offsetHeight;
      const left = clamp(tbRect.left - mw + 36, 8, window.innerWidth - mw - 8);
      const top = clamp(tbRect.top - mh - 8, 8, window.innerHeight - 48 - mh - 8);
      this.rootEl.style.left = `${Math.round(left)}px`;
      this.rootEl.style.top = `${Math.round(top)}px`;

      this.openSpring.snap(0);
      this.openSpring.setTarget(1);
    }

    closeSubmenu() {
      this.activeSubKey = null;
      this.deferredHover = null;
      clearTimeout(this.safeTriTimer);
      this.safeTri.reset();
      this.subEl.classList.add("hidden");
    }

    closeAll() {
      if (!this.isOpen || this.isClosing) return;
      clearTimeout(this.subOpenTimer);
      clearTimeout(this.subCloseTimer);
      clearTimeout(this.safeTriTimer);
      this.deferredHover = null;
      this.safeTri.reset();
      this._clearArmed();
      this.isClosing = true;
      this.closeElapsed = 0;
    }

    refresh() {
      if (!this.isOpen) return;
      const entries = this._entries();
      this._buildRows(this.rootRowsEl, entries, false);
      if (this.activeSubKey) {
        const sub = entries.find((e) => e.key === this.activeSubKey);
        if (sub && sub.children) {
          this._buildRows(this.subRowsEl, sub.children, true);
        }
      }
    }

    openGiftCtx(giftId, clientX, clientY) {
      this.closeAll();
      this.ctxGiftId = giftId;
      this.giftCtxEl.classList.remove("hidden");
      const w = this.giftCtxEl.offsetWidth;
      const h = this.giftCtxEl.offsetHeight;
      const x = clamp(clientX - w * 0.5, 8, window.innerWidth - w - 8);
      const y = clamp(clientY - h - 10, 8, window.innerHeight - 48 - h - 8);
      this.giftCtxEl.style.left = `${Math.round(x)}px`;
      this.giftCtxEl.style.top = `${Math.round(y)}px`;
    }

    closeGiftCtx() {
      this.giftCtxEl.classList.add("hidden");
    }

    update(dt) {
      if (!this.isOpen) return;
      if (this.isClosing) {
        this.closeElapsed += dt;
        const cp = easeInCubic(clamp(this.closeElapsed / 0.14, 0, 1));
        const a = 1 - cp;
        const sc = lerp(1.0, 0.96, cp);
        this.rootEl.style.opacity = String(a);
        this.rootEl.style.transform = `translate3d(0, ${3 * cp}px, 0) scale(${sc})`;
        this.subEl.style.opacity = String(a);
        this.subEl.style.transform = `translate3d(0, ${3 * cp}px, 0) scale(${sc})`;
        if (this.closeElapsed >= 0.14) {
          this.isOpen = false;
          this.isClosing = false;
          this.rootEl.classList.add("hidden");
          this.subEl.classList.add("hidden");
        }
        return;
      }

      if (this.armedKey) {
        const rem = (this.armedUntil - performance.now()) / 3500;
        if (rem <= 0) {
          this._clearArmed();
          this.refresh();
        } else if (this.armedBarEl) {
          this.armedBarEl.style.transform = `scaleX(${clamp(rem, 0, 1).toFixed(3)})`;
        }
      }

      this.openSpring.step(dt);
      const op = this.openSpring.value;
      this.rootEl.style.opacity = String(clamp(op * 1.8, 0, 1));
      this.rootEl.style.transform = `translate3d(0, ${8 * (1 - op)}px, 0) scale(${lerp(0.94, 1.0, op)})`;

      this.rootHiSpan.step(dt);
      this.rootHiA.step(dt);
      const [rs0, rs1] = this.rootHiSpan.span;
      const rTop = Math.min(rs0, rs1);
      const rH = Math.max(20, Math.abs(rs1 - rs0));
      this.rootSliderEl.style.transform = `translate3d(0, ${rTop.toFixed(2)}px, 0)`;
      this.rootSliderEl.style.height = `${rH.toFixed(1)}px`;
      this.rootSliderEl.style.opacity = String(clamp(this.rootHiA.value, 0, 1));

      if (!this.subEl.classList.contains("hidden")) {
        this.subOpenSpring.step(dt);
        const sop = this.subOpenSpring.value;
        this.subEl.style.opacity = String(clamp(sop * 1.8, 0, 1));
        this.subEl.style.transform = `translate3d(${6 * (1 - sop)}px, 0, 0) scale(${lerp(0.95, 1.0, sop)})`;

        this.subHiSpan.step(dt);
        this.subHiA.step(dt);
        const [ss0, ss1] = this.subHiSpan.span;
        const sTop = Math.min(ss0, ss1);
        const sH = Math.max(20, Math.abs(ss1 - ss0));
        this.subSliderEl.style.transform = `translate3d(0, ${sTop.toFixed(2)}px, 0)`;
        this.subSliderEl.style.height = `${sH.toFixed(1)}px`;
        this.subSliderEl.style.opacity = String(clamp(this.subHiA.value, 0, 1));
      }
    }
  }

  // =========================================================================
  // 9. App Orchestrator, Mock Window Dragging, Toast & Main 60fps Loop
  // =========================================================================
  let toastTimer = null;
  function showToast(msg) {
    const el = document.getElementById("demo-toast");
    el.textContent = msg;
    el.classList.add("visible");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("visible"), 2600);
  }

  class DemoApp {
    constructor() {
      this.canvas = document.getElementById("overlay-canvas");
      this.ctx = this.canvas.getContext("2d");
      this.sfx = new WebAudioSfx();
      this.soundscape = new WebAudioSoundscape(this.sfx);
      this.sfx.soundscape = this.soundscape;
      this.daylight = new DaylightAtmosphere(true);
      this.sleigh = new ReindeerSleigh(true);
      this.cornerFrost = new CornerFrost(true);
      this.snoozeUntilMs = 0;
      this.snoozeOpacity = new SpringPhysics(1, 1, 120, 18);
      this.debugMode = false;
      this.altDown = false;
      this.topZ = 14;
      this.prevCursor = null;
      this.cursorVx = 0;
      this.cursorVy = 0;

      const w = window.innerWidth;
      const h = window.innerHeight;
      const tbY = h - 48;

      this.snow = new SnowEngine(w, h);
      this.physics = new SnowPhysicsEngine(w, tbY);
      this.decor = new SceneDecorations(this.sfx, this.physics);
      this.pomo = new PomodoroController(this.decor, this.sfx, () => this.tray.refresh());
      this.snoozeCtrl = new SnoozePickerController(this);
      this.hotkeyCtrl = new HotkeyRecorderController(this);
      this.tray = new TrayMenuController(this);
      this.syncGuideKbdLabels();

      this.windows = [
        { id: "win1", title: "Explorer · 桌面积雪实验室", el: document.getElementById("win-preview"), z: 12, minimized: false },
        { id: "win2", title: "Notes · 冬夜清单", el: document.getElementById("win-notes"), z: 14, minimized: false },
      ];

      this._initMockWindows();
      this._initDemoGuideAndIcons();
      this._initIntentTooltipAndShortcuts();
      this._initCanvasPointer();
      this._updateClock();
      setInterval(() => this._updateClock(), 15000);

      window.addEventListener("resize", () => this._onResize());
      this._onResize();

      this.lastTime = performance.now();
      requestAnimationFrame((ts) => this._frame(ts));
    }

    _onResize() {
      const w = window.innerWidth;
      const h = window.innerHeight;
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      this.canvas.width = Math.round(w * dpr);
      this.canvas.height = Math.round(h * dpr);
      this.snow.resize(w, h);
      this.physics.setDimensions(w, h - 48);
      this.decor.resize(w, h - 48);
      this.pomo.onViewportResize();
    }

    _updateClock() {
      const d = new Date();
      document.getElementById("tb-time").textContent = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
      document.getElementById("tb-date").textContent = `${d.getFullYear()}/${d.getMonth() + 1}/${d.getDate()}`;
    }

    isSnoozed() {
      return this.snoozeUntilMs > Date.now();
    }

    snoozeRemainingSecs() {
      return Math.max(0, (this.snoozeUntilMs - Date.now()) / 1000);
    }

    startSnooze(secs) {
      this.snoozeUntilMs = Date.now() + Math.max(5, secs) * 1000;
      this.snoozeOpacity.setTarget(0);
      if (this.pomo.visible) this.pomo.root.style.opacity = "0";
      this.tray.refresh();
      showToast(`🌙 已开启免打扰休眠（${Math.max(1, Math.round(secs / 60))} 分钟）`);
    }

    cancelSnooze() {
      this.snoozeUntilMs = 0;
      this.snoozeOpacity.setTarget(1);
      if (this.pomo.visible) this.pomo.root.style.opacity = "";
      this.tray.refresh();
      showToast("❄️ 已恢复圣诞雪景与白噪音");
    }

    triggerSleighFlyby() {
      this.sleigh.enabled = true;
      this.sleigh.triggerFlyby();
      showToast("🦌 驯鹿雪橇正掠过冬夜天际~");
    }

    syncGuideKbdLabels() {
      if (!this.hotkeyCtrl) return;
      const b = this.hotkeyCtrl.bindings;
      const sb = document.getElementById("btn-demo-snowman");
      const db = document.getElementById("btn-demo-debug");
      if (sb) {
        sb.dataset.kbd = b.snowman || "未绑定";
        const cap = sb.querySelector(".kbd-reveal-cap");
        if (cap) cap.textContent = sb.dataset.kbd;
      }
      if (db) {
        db.dataset.kbd = b.debug || "未绑定";
        const cap = db.querySelector(".kbd-reveal-cap");
        if (cap) cap.textContent = db.dataset.kbd;
      }
    }

    _matchCombo(e, combo) {
      if (!combo) return false;
      const parts = combo.split("+").map((p) => p.trim().toLowerCase());
      const main = parts.pop();
      const wantCtrl = parts.includes("ctrl");
      const wantShift = parts.includes("shift");
      const wantAlt = parts.includes("alt");
      if (e.ctrlKey !== wantCtrl || e.shiftKey !== wantShift || e.altKey !== wantAlt) return false;
      const key = e.key === " " ? "space" : e.key.toLowerCase();
      return key === main;
    }

    toggleDebug() {
      this.debugMode = !this.debugMode;
      document.getElementById("btn-demo-debug").classList.toggle("active", this.debugMode);
      this.tray.refresh();
    }

    resetDemoLayout() {
      const [w1, w2] = this.windows;
      w1.minimized = false;
      w1.el.classList.remove("minimized");
      w1.el.style.left = "9%";
      w1.el.style.top = "14%";
      w1.z = 12;
      w1.el.style.zIndex = "12";

      w2.minimized = false;
      w2.el.classList.remove("minimized");
      w2.el.style.left = "31%";
      w2.el.style.top = "27%";
      w2.z = 14;
      w2.el.style.zIndex = "14";
      this.topZ = 14;
      document.querySelectorAll(".tb-app").forEach((b) => b.classList.add("active"));
      this.pomo.customAnchor = null;
      this.pomo.onViewportResize();
      this.pomo.showWidget(false);
      showToast("✨ 已重置窗口与挂件位置");
    }

    _focusWin(win) {
      if (win.z < this.topZ) {
        this.topZ += 1;
        win.z = this.topZ;
        win.el.style.zIndex = String(win.z);
      }
    }

    _initMockWindows() {
      for (const win of this.windows) {
        win.el.addEventListener("pointerdown", () => this._focusWin(win));
        const bar = win.el.querySelector(`[data-drag-win="${win.id}"]`);
        bar.addEventListener("pointerdown", (e) => {
          if (e.button !== 0 || e.target.closest("button")) return;
          this._focusWin(win);
          const rect = win.el.getBoundingClientRect();
          const startX = e.clientX;
          const startY = e.clientY;
          bar.setPointerCapture(e.pointerId);
          const onMove = (ev) => {
            const nx = clamp(rect.left + (ev.clientX - startX), 8, window.innerWidth - rect.width - 8);
            const ny = clamp(rect.top + (ev.clientY - startY), 54, window.innerHeight - 48 - 44);
            win.el.style.left = `${nx}px`;
            win.el.style.top = `${ny}px`;
          };
          const onUp = () => {
            bar.removeEventListener("pointermove", onMove);
            bar.removeEventListener("pointerup", onUp);
            bar.removeEventListener("pointercancel", onUp);
          };
          bar.addEventListener("pointermove", onMove);
          bar.addEventListener("pointerup", onUp);
          bar.addEventListener("pointercancel", onUp);
        });

        win.el.querySelector(`[data-min-win="${win.id}"]`).addEventListener("click", () => {
          win.minimized = true;
          win.el.classList.add("minimized");
          document.querySelector(`[data-tb-win="${win.id}"]`).classList.remove("active");
          showToast("❄️ 窗口最小化：窗顶积雪已断裂砸落！");
        });
      }

      document.querySelectorAll(".tb-app").forEach((btn) => {
        btn.addEventListener("click", () => {
          const win = this.windows.find((w) => w.id === btn.dataset.tbWin);
          if (!win) return;
          if (win.minimized) {
            win.minimized = false;
            win.el.classList.remove("minimized");
            btn.classList.add("active");
            this._focusWin(win);
          } else {
            win.minimized = true;
            win.el.classList.add("minimized");
            btn.classList.remove("active");
          }
        });
      });
    }

    _initDemoGuideAndIcons() {
      document.querySelectorAll(".pill-mini").forEach((btn) => {
        btn.addEventListener("click", () => {
          document.querySelectorAll(".pill-mini").forEach((b) => b.classList.remove("active"));
          btn.classList.add("active");
          document.body.className = `theme-${btn.dataset.theme}`;
        });
      });

      document.getElementById("btn-demo-pomo5").addEventListener("click", () => {
        this.pomo.startSecondsTest(5);
        showToast("⏱️ 已开启 5 秒专注倒计时，结束后树下掉落礼盒！");
      });
      document.getElementById("btn-demo-snowman").addEventListener("click", () => {
        this.decor.startSnowballBuilder();
        showToast("⛄ 按住底部白色雪球左右拖动即可滚雪球堆雪人！");
      });
      const sleighBtn = document.getElementById("btn-demo-sleigh");
      if (sleighBtn) sleighBtn.addEventListener("click", () => this.triggerSleighFlyby());
      document.getElementById("btn-demo-debug").addEventListener("click", () => this.toggleDebug());
      document.getElementById("btn-guide-close").addEventListener("click", () => {
        document.getElementById("demo-guide").classList.add("hidden");
      });

      document.querySelectorAll("[data-icon-action]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const act = btn.dataset.iconAction;
          if (act === "restore-win1" || act === "restore-win2") {
            const id = act === "restore-win1" ? "win1" : "win2";
            const win = this.windows.find((w) => w.id === id);
            if (win) {
              win.minimized = false;
              win.el.classList.remove("minimized");
              document.querySelector(`[data-tb-win="${id}"]`).classList.add("active");
              this._focusWin(win);
            }
          } else if (act === "behind-tree") {
            showToast(`✨ 已穿透点击桌面图标「${btn.dataset.iconName}」`);
          }
        });
      });

      window.addEventListener("keydown", (e) => {
        if (e.key === "Alt") this.altDown = true;
        if (e.key === "Escape" && this.snoozeCtrl && this.snoozeCtrl.isOpen) {
          this.snoozeCtrl.close();
          return;
        }
        if ((this.hotkeyCtrl && this.hotkeyCtrl.isOpen) || e.target.closest("input, textarea")) return;
        const b = this.hotkeyCtrl ? this.hotkeyCtrl.bindings : { debug: "Ctrl+Shift+D", snowman: "Ctrl+Shift+S", pomodoro: "Ctrl+Shift+P" };
        if (this._matchCombo(e, b.debug)) {
          e.preventDefault();
          this.toggleDebug();
        } else if (this._matchCombo(e, b.snowman)) {
          e.preventDefault();
          this.decor.startSnowballBuilder();
          showToast("⛄ 已激活滚雪球小游戏，按住雪球左右拖动吧！");
        } else if (this._matchCombo(e, b.pomodoro)) {
          e.preventDefault();
          this.pomo.visible ? this.pomo.hideWidget() : this.pomo.showWidget(false);
        }
      });
      window.addEventListener("keyup", (e) => {
        if (e.key === "Alt") this.altDown = false;
      });
      window.addEventListener("blur", () => { this.altDown = false; });
    }

    _initIntentTooltipAndShortcuts() {
      this.intentTracker = new IntentTooltipTracker();
      this.intentEl = document.getElementById("dawn-intent-tip");
      this.intentTxtEl = document.getElementById("dawn-intent-text");
      this.intentKbdEl = document.getElementById("dawn-intent-kbd");
      this.intentTargetEl = null;
      this.intentPointer = [0, 0];

      document.addEventListener("mousemove", (e) => {
        this.intentPointer = [e.clientX, e.clientY];
        const hit = e.target.closest("[data-tip]");
        if (hit && (hit.closest("#demo-guide") || (hit.closest("#pomo-hover-actions") && this.pomo.hovered && !this.pomo.expanded))) {
          this.intentTargetEl = hit;
        } else {
          this.intentTargetEl = null;
        }
      });

      document.querySelectorAll("#demo-guide .btn-guide[data-kbd]").forEach((btn) => {
        const cap = document.createElement("span");
        cap.className = "kbd-reveal-cap" + (btn.dataset.needShift === "1" ? " match-shift" : "");
        cap.textContent = btn.dataset.kbd;
        btn.appendChild(cap);
      });

      let ctrlHoldTimer = null;
      const clearReveal = () => {
        clearTimeout(ctrlHoldTimer);
        ctrlHoldTimer = null;
        document.body.classList.remove("ctrl-reveal", "shift-held");
      };
      window.addEventListener("keydown", (e) => {
        document.body.classList.toggle("shift-held", e.shiftKey);
        if (e.key === "Control" && !e.repeat && !ctrlHoldTimer) {
          ctrlHoldTimer = setTimeout(() => {
            document.body.classList.add("ctrl-reveal");
          }, 350);
        } else if (e.key !== "Control" && e.key !== "Shift") {
          clearTimeout(ctrlHoldTimer);
          ctrlHoldTimer = null;
        }
      });
      window.addEventListener("keyup", (e) => {
        document.body.classList.toggle("shift-held", e.shiftKey);
        if (e.key === "Control") clearReveal();
      });
      window.addEventListener("blur", clearReveal);
    }

    _initCanvasPointer() {
      document.addEventListener("mousemove", (e) => {
        const lx = e.clientX;
        const ly = e.clientY;
        const dt = 0.016;
        if (this.prevCursor) {
          const instVx = (lx - this.prevCursor[0]) / dt;
          const instVy = (ly - this.prevCursor[1]) / dt;
          this.cursorVx = 0.55 * instVx + 0.45 * this.cursorVx;
          this.cursorVy = 0.55 * instVy + 0.45 * this.cursorVy;
          if (!this.decor.activeDrag) {
            this.physics.applyMouseSweep(this.prevCursor[0], this.prevCursor[1], lx, ly, this.cursorVx, this.cursorVy);
            this.snow.applyMouseWind(lx, ly, this.cursorVx, this.cursorVy, dt);
          }
        }
        this.prevCursor = [lx, ly];

        // Dynamic click-through toggling matching Win32 WS_EX_TRANSPARENT
        const overUi = Boolean(e.target.closest("#pomodoro-root, #tray-menu-root, #tray-submenu-root, #gift-ctx-menu, #demo-guide, #snooze-modal, #hotkey-modal"));
        if ((overUi && !this.decor.activeDrag) || this.isSnoozed()) {
          this.decor.hoverTarget = null;
          this.decor.hoveredGiftId = null;
          this.canvas.style.pointerEvents = "none";
          return;
        }
        const hit = this.decor.hitTest(lx, ly, this.altDown);
        this.decor.hoverTarget = hit;
        if (hit || this.decor.activeDrag) {
          this.canvas.style.pointerEvents = "auto";
          if (this.decor.activeDrag === "snowball" || (this.decor.activeDrag === "tree" && this.decor.treePosMode === "draggable")) {
            this.canvas.style.cursor = "grabbing";
          } else if (hit === "snowball" || (hit === "tree" && this.decor.treePosMode === "draggable")) {
            this.canvas.style.cursor = "grab";
          } else {
            this.canvas.style.cursor = "pointer";
          }
        } else {
          this.canvas.style.pointerEvents = "none";
          this.canvas.style.cursor = "default";
        }
      });

      this.canvas.addEventListener("contextmenu", (e) => {
        if (this.decor.hoverTarget === "gift") e.preventDefault();
      });

      this.canvas.addEventListener("pointerdown", (e) => {
        const res = this.decor.onMouseDown(e.clientX, e.clientY, e.button);
        if (!res) return;
        if (res.action === "gift_ctx") {
          this.tray.openGiftCtx(res.giftId, e.clientX, e.clientY);
          return;
        }
        if (res.action === "captured") {
          this.canvas.setPointerCapture(e.pointerId);
        }
      });

      this.canvas.addEventListener("pointermove", (e) => {
        if (this.decor.activeDrag) {
          this.decor.onMouseMoveDrag(e.clientX, e.clientY);
        }
      });

      const endDrag = (e) => {
        if (this.decor.activeDrag) {
          this.decor.onMouseUp(e.clientX, e.clientY);
        }
      };
      this.canvas.addEventListener("pointerup", endDrag);
      this.canvas.addEventListener("pointercancel", endDrag);
    }

    _frame(ts) {
      const dt = clamp((ts - this.lastTime) / 1000, 0.001, 0.05);
      this.lastTime = ts;

      if (this.snoozeUntilMs > 0 && Date.now() >= this.snoozeUntilMs) {
        this.cancelSnooze();
      }
      this.snoozeOpacity.step(dt);
      const snoozed = this.isSnoozed();
      this.soundscape.update(dt, this.pomo.state === "running", snoozed);
      this.sleigh.update(dt, window.innerWidth, window.innerHeight);
      const curPt = this.prevCursor || [-10000, -10000];
      if (!snoozed) {
        this.cornerFrost.update(dt, curPt[0], curPt[1], window.innerWidth, window.innerHeight);
      }

      const winRects = [...this.windows]
        .sort((a, b) => b.z - a.z)
        .map((w) => {
          const r = w.el.getBoundingClientRect();
          return { id: w.id, title: w.title, left: r.left, top: r.top, right: r.right, bottom: r.bottom, minimized: w.minimized };
        });

      this.decor.update(dt);
      this.physics.syncWindows(winRects, dt);
      this.snow.update(dt, (x, py, cy, sz) => this.physics.tryCatchFlake(x, py, cy, sz));
      this.physics.update(dt, this.snow.currentWind);
      this.pomo.update(dt);
      this.tray.update(dt);

      if (this.intentTracker && this.intentEl) {
        let tKey = null;
        let tCx = 0;
        let tY = 0;
        let placeBelow = false;
        let tipText = "";
        let tipKbd = "";
        if (this.intentTargetEl && document.contains(this.intentTargetEl)) {
          const r = this.intentTargetEl.getBoundingClientRect();
          if (r.width > 0 && r.height > 0) {
            tKey = this.intentTargetEl.id || this.intentTargetEl.dataset.tip;
            tCx = r.left + r.width * 0.5;
            placeBelow = r.top < 72;
            tY = placeBelow ? r.bottom + 8 : r.top - 8;
            tipText = this.intentTargetEl.dataset.tip || "";
            tipKbd = this.intentTargetEl.dataset.kbd || "";
          }
        }
        const st = this.intentTracker.update(tKey, tCx, tY, this.intentPointer[0], this.intentPointer[1], dt);
        if (st.key && st.opacity > 0.02) {
          this.intentEl.style.opacity = String(st.opacity.toFixed(3));
          this.intentEl.style.left = `${clamp(st.cx, 56, window.innerWidth - 56).toFixed(1)}px`;
          this.intentEl.style.top = `${st.y.toFixed(1)}px`;
          this.intentEl.classList.toggle("below", placeBelow);
          if (tipText) this.intentTxtEl.textContent = tipText;
          this.intentKbdEl.textContent = tipKbd;
          this.intentKbdEl.classList.toggle("has-kbd", Boolean(tipKbd));
        } else {
          this.intentEl.style.opacity = "0";
        }
      }

      const dpr = Math.min(2, window.devicePixelRatio || 1);
      const snoozeAlpha = clamp(this.snoozeOpacity.value, 0, 1);
      const { glowMult, warmMult, snowAlpha } = this.daylight.evaluate();
      this.ctx.save();
      this.ctx.scale(dpr, dpr);
      this.ctx.clearRect(0, 0, window.innerWidth, window.innerHeight);
      if (snoozeAlpha > 0.01) {
        this.ctx.globalAlpha = snoozeAlpha;
        this.snow.paint(this.ctx, snowAlpha);
        this.sleigh.paint(this.ctx, glowMult);
        this.physics.paint(this.ctx, this.debugMode);
        this.decor.paintBase(this.ctx, glowMult, warmMult);
        this.decor.paintForeground(this.ctx);
        this.cornerFrost.paint(this.ctx, window.innerWidth, window.innerHeight);
      }
      this.ctx.restore();

      this.pomo.paint();
      requestAnimationFrame((next) => this._frame(next));
    }
  }

  window.addEventListener("DOMContentLoaded", () => {
    window.__CHRISTMAS_DEMO__ = new DemoApp();
  });
})();
