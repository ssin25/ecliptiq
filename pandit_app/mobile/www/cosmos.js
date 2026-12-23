/* Living background: a nebula shader under one star field that can take any shape. */
const Cosmos = (() => {
  const calm = matchMedia('(prefers-reduced-motion: reduce)');
  const TAU = Math.PI * 2;
  const rad = d => d * Math.PI / 180;
  const nebula = document.getElementById('nebula'), sheet = document.getElementById('stars');
  const ctx = sheet.getContext('2d');
  let W = 0, H = 0, dpr = 1, stars = [], stage = null, box = {x:0, y:0, r:100};
  let figure = null, figureAge = 0, bright = 1, brightGoal = 1, heat = 0, heatGoal = 0;
  let tint = [.45,.27,.16], tintGoal = tint, day = -1, dayGoal = -1;
  let spin = 0, spinGoal = null, last = 0, frame = 0, lively = 0, queued = false;
  const finger = {x:0, y:0, down:false, power:0};
  const ripples = [];

  /* ---------- Nebula ---------- */
  const FRAG = `precision highp float;
    uniform vec2 size, touch; uniform float t, day, heat, press, glow; uniform vec3 tint;
    float h(vec2 p){ p=fract(p*vec2(123.34,456.21)); p+=dot(p,p+45.32); return fract(p.x*p.y); }
    float n(vec2 p){ vec2 i=floor(p),f=fract(p); f=f*f*(3.-2.*f);
      return mix(mix(h(i),h(i+vec2(1,0)),f.x),mix(h(i+vec2(0,1)),h(i+vec2(1,1)),f.x),f.y); }
    float fbm(vec2 p){ float v=0.,a=.5; for(int i=0;i<4;i++){ v+=a*n(p); p=p*2.03+vec2(1.7,9.2); a*=.5; } return v; }
    void main(){
      vec2 p=(gl_FragCoord.xy-.5*size)/size.y, d=p-touch;
      float near=exp(-14.*dot(d,d))*press;
      vec2 q=p*2.1-d*near*2.2;
      float a=fbm(q+vec2(t*.021,-t*.013));
      float b=fbm(q*1.7+a*1.9+vec2(-t*.017,t*.011));
      vec3 c=vec3(.016,.023,.042);
      c+=mix(vec3(.04,.085,.16),tint,smoothstep(.3,.75,b))*smoothstep(.34,.98,a+b*.42)*(1.25+heat*.6);
      float low=smoothstep(.32,-.62,p.y), noon=smoothstep(.0,1.,day), edge=exp(-7.*day*day);
      c+=vec3(.50,.20,.08)*edge*low*.75+vec3(.05,.14,.26)*noon*(.35+low*.55);
      c+=tint*near*.22;
      c*=glow*smoothstep(1.5,.15,length(p));
      gl_FragColor=vec4(c+(h(gl_FragCoord.xy+t)-.5)/160.,1.);
    }`;
  const gl = nebula.getContext('webgl', {antialias:false, alpha:false, powerPreference:'low-power'});
  let u = null;
  function buildNebula() {
    const make = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); return s; };
    const prog = gl.createProgram();
    gl.attachShader(prog, make(gl.VERTEX_SHADER, 'attribute vec2 p; void main(){ gl_Position=vec4(p,0.,1.); }'));
    gl.attachShader(prog, make(gl.FRAGMENT_SHADER, FRAG));
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) { nebula.hidden = true; return; }
    gl.useProgram(prog);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1,-1, 3,-1, -1,3]), gl.STATIC_DRAW);
    const corner = gl.getAttribLocation(prog, 'p');
    gl.enableVertexAttribArray(corner);
    gl.vertexAttribPointer(corner, 2, gl.FLOAT, false, 0, 0);
    u = Object.fromEntries(['size','touch','t','day','heat','press','glow','tint'].map(k => [k, gl.getUniformLocation(prog, k)]));
  }
  if (gl) {
    buildNebula();
    nebula.addEventListener('webglcontextlost', e => { e.preventDefault(); u = null; });
    nebula.addEventListener('webglcontextrestored', () => { buildNebula(); resize(); });
  } else nebula.hidden = true;

  function drawNebula(time) {
    if (!u) return;
    gl.uniform2f(u.size, nebula.width, nebula.height);
    gl.uniform2f(u.touch, (finger.x - W / 2) / H, (H / 2 - finger.y) / H);
    gl.uniform1f(u.t, time / 1000 % 4000);
    gl.uniform1f(u.day, day);
    gl.uniform1f(u.heat, heat);
    gl.uniform1f(u.press, finger.power);
    gl.uniform1f(u.glow, .35 + bright * .75);
    gl.uniform3f(u.tint, ...tint);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }

  /* ---------- Stars ---------- */
  function sprite(color, core) {
    const c = document.createElement('canvas'); c.width = c.height = 48;
    const g = c.getContext('2d'), fill = g.createRadialGradient(24,24,0,24,24,24);
    fill.addColorStop(0, core); fill.addColorStop(.12, core); fill.addColorStop(.3, color + '55'); fill.addColorStop(1, color + '00');
    g.fillStyle = fill; g.fillRect(0,0,48,48);
    return c;
  }
  const GOLD = sprite('#ffc884', '#fffaf0'), BLUE = sprite('#9cc8f5', '#f2f8ff');

  function resize() {
    W = innerWidth; H = innerHeight; dpr = Math.min(2, devicePixelRatio || 1);
    sheet.width = W * dpr; sheet.height = H * dpr;
    nebula.width = Math.max(1, Math.round(W * .5)); nebula.height = Math.max(1, Math.round(H * .5));
    if (gl) gl.viewport(0, 0, nebula.width, nebula.height);
    const count = Math.round(Math.min(820, 430 + W * H / 1500));
    while (stars.length < count) stars.push({
      hx:Math.random(), hy:Math.random(), z:.25 + Math.random() * .75, x:Math.random() * W, y:Math.random() * H,
      vx:0, vy:0, phase:Math.random() * TAU, r:.5 + Math.random() ** 3 * 1.5, gold:Math.random() < .45, mix:0
    });
    stars.length = count;
    wake();
  }

  function measure() {
    const rect = stage?.isConnected && stage.getClientRects().length ? stage.getBoundingClientRect() : null;
    if (rect) box = {x:rect.left + rect.width / 2, y:rect.top + rect.height / 2, r:Math.min(rect.width, rect.height) / 2, w:rect.width / 2};
  }

  /* ---------- Shapes. Points use the stage radius as one unit. ---------- */
  const spread = (list, n) => list.length <= n ? list : Array.from({length:n}, (_, i) => list[Math.floor(i * list.length / n)]);

  function wordShape(text) {
    const word = text.trim().split(/\s+/)[0];
    const c = document.createElement('canvas'); c.width = 900; c.height = 260;
    const g = c.getContext('2d', {willReadFrequently:true});
    let size = 210;
    const face = () => { g.font = `600 ${size}px Georgia, serif`; };
    face();
    size = Math.min(210, size * 860 / Math.max(1, g.measureText(word).width)); face();
    g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillStyle = '#fff'; g.fillText(word, 450, 130);
    const data = g.getImageData(0, 0, 900, 260).data, hits = [];
    const inside = (x, y) => data[(y * 900 + x) * 4 + 3] > 110;
    for (let y = 4; y < 256; y += 4) for (let x = 4; x < 896; x += 4) {
      if (!inside(x, y)) continue;
      const rim = !inside(x - 4, y) || !inside(x + 4, y) || !inside(x, y - 4) || !inside(x, y + 4);
      if (rim || (x + y) % 16 === 0) hits.push([x, y]);
    }
    const wide = Math.max(120, Math.min(430, g.measureText(word).width / 2 + 10));
    for (let i = hits.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [hits[i], hits[j]] = [hits[j], hits[i]]; }
    return {points:spread(hits, 520).map(([x, y]) => ({x:(x - 450) / wide, y:(y - 130) / wide, s:.95 + Math.random() ** 3 * 1.1})), fit:'width'};
  }

  function pathShape(selector) {
    const points = [], strokes = [];
    for (const path of document.querySelectorAll(`${selector} path`)) {
      const inner = path.getAttribute('fill') === 'none', long = path.getTotalLength();
      const step = inner ? 5 : 2.4;
      for (let d = 0; d < long; d += step) {
        const {x, y} = path.getPointAtLength(d);
        if (Math.hypot(x, y) < 53) points.push({x:x / 54, y:y / 54, s:inner ? .55 : .9});
      }
      strokes.push({path:new Path2D(path.getAttribute('d')), alpha:inner ? .28 : .6});
    }
    for (let i = 0; i < 96; i++) points.push({x:Math.cos(i / 96 * TAU), y:Math.sin(i / 96 * TAU), s:i % 8 ? .42 : 1});
    return {points:spread(points, 520), strokes, unit:54};
  }

  function compassShape() {
    const points = [];
    for (let i = 0; i < 150; i++) {
      const a = i / 150 * TAU, c = Math.cos(a), s = Math.sin(a);
      points.push({x:c ** 3 * .92, y:s ** 3 * .92, s:.8});
      if (i % 2) points.push({x:c, y:s, s:i % 25 === 1 ? 1.1 : .42});
      if (i % 3 === 0) points.push({x:(c ** 3 + s ** 3) * .34, y:(s ** 3 - c ** 3) * .34, s:.5});
    }
    return {points};
  }

  function signShape(index) {
    const raw = signs[index][1].split(' ').map(p => p.split(',').map(n => n / 40));
    const unique = [...new Map(raw.map(p => [p.join(), p])).values()];
    const points = unique.map(([x, y], i) => ({x, y, s:i % 3 ? 2.1 : 3.1, key:true}));
    for (let i = 1; i < raw.length; i++) for (let k = 1; k < 7; k++) {
      const a = raw[i - 1], b = raw[i], f = k / 7;
      points.push({x:a[0] + (b[0] - a[0]) * f, y:a[1] + (b[1] - a[1]) * f, s:.42});
    }
    // The line follows star indexes, so it stays attached while the stars move.
    return {points, line:raw.map(p => unique.findIndex(q => q[0] === p[0] && q[1] === p[1])), sway:true};
  }

  const onGlobe = (lat, lon, r = 1) => [Math.cos(rad(lat)) * Math.sin(rad(lon)) * r, -Math.sin(rad(lat)) * r, Math.cos(rad(lat)) * Math.cos(rad(lon)) * r];
  function globeShape(pins) {
    const points = [];
    for (let i = 0; i < 460; i++) {
      const y = 1 - 2 * (i + .5) / 460, w = Math.sqrt(1 - y * y), a = i * 2.39996;
      points.push({g:[Math.cos(a) * w, y, Math.sin(a) * w], s:.6});
    }
    const places = pins.map(p => onGlobe(p.lat, p.lon));
    places.forEach(g => points.push({g, s:3.4, key:true}));
    if (places.length === 2) {
      const [a, b] = places, angle = Math.acos(Math.max(-1, Math.min(1, a[0]*b[0] + a[1]*b[1] + a[2]*b[2])));
      if (angle > .02) for (let i = 1; i < 26; i++) {
        const f = i / 26, m = Math.sin((1 - f) * angle) / Math.sin(angle), k = Math.sin(f * angle) / Math.sin(angle);
        const lift = 1 + Math.sin(f * Math.PI) * .16 * Math.min(1, angle);
        points.push({g:[0,1,2].map(j => (a[j] * m + b[j] * k) * lift), s:.95, key:true});
      }
    }
    const middle = pins.length ? pins.reduce((sum, p) => sum + p.lat, 0) / pins.length : 20;
    return {points, globe:true, tip:rad(Math.max(-50, Math.min(50, middle * .8))), face:pins.length ? pins.reduce((sum, p) => sum + p.lon, 0) / pins.length : null};
  }

  const TINTS = [[.50,.20,.12],[.20,.34,.22],[.22,.32,.48],[.14,.36,.42]];
  function shape(kind, value) {
    const key = kind ? `${kind}:${JSON.stringify(value ?? '')}` : '';
    if (figure?.key === key || (!figure && !key)) return;
    const previous = figure;
    figure = !kind ? null : kind === 'word' ? wordShape(value) : kind === 'sign' ? signShape(value)
      : kind === 'globe' ? globeShape(value) : value === 'M' ? pathShape('#profileM') : value === 'F' ? pathShape('#profileF') : compassShape();
    if (figure) {
      figure.key = key;
      if (figure.globe) {
        if (!previous?.globe) spin = rad(-(figure.face ?? 0)) - 1.6;
        spinGoal = figure.face == null ? null : rad(-figure.face);
      }
    }
    tintGoal = kind === 'sign' ? TINTS[value % 4] : [.45,.27,.16];
    figureAge = 0;
    wake(2600);
  }

  /* ---------- Frame ---------- */
  function step(time) {
    queued = false;
    if (document.hidden) return;
    const busy = lively > time || finger.power > .02 || ripples.length || heatGoal > 0;
    if (!busy && !calm.matches && time - last < 30) { again(); return; }
    frame++;
    const dt = Math.min(2.5, last ? (time - last) / 16.7 : 1);
    last = time;
    const ease = calm.matches ? 1 : 1 - Math.pow(.94, dt);
    bright += (brightGoal - bright) * ease; heat += (heatGoal - heat) * ease; day += (dayGoal - day) * ease * .6;
    tint = tint.map((c, i) => c + (tintGoal[i] - c) * ease * .5);
    finger.power += ((finger.down ? 1 : 0) - finger.power) * (1 - Math.pow(.88, dt));
    figureAge += dt;
    measure();
    if (busy || frame % 2 === 0 || calm.matches) drawNebula(calm.matches ? 9000 : time);
    drawStars(calm.matches ? 9000 : time, dt);
    if (!calm.matches) again();
  }

  function drawStars(time, dt) {
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);
    ctx.globalCompositeOperation = 'lighter';
    const points = figure?.points || [], fit = figure?.fit === 'width' ? Math.min(box.w * .92, box.r * 2.6) : box.r * (figure?.sway ? .84 : .92);
    if (figure?.globe) {
      if (spinGoal == null || calm.matches) spin = calm.matches && spinGoal != null ? spinGoal : spin + .0035 * dt;
      else spin += (Math.atan2(Math.sin(spinGoal - spin), Math.cos(spinGoal - spin)) + Math.sin(time / 2600) * .05) * .035 * dt;
    }
    const sway = figure?.sway && !calm.matches ? Math.sin(time / 3400) * .05 : 0;
    const cs = Math.cos(sway), sn = Math.sin(sway), cg = Math.cos(spin), sg = Math.sin(spin), tip = figure?.tip || 0, ct = Math.cos(tip), st = Math.sin(tip);
    for (let i = ripples.length - 1; i >= 0; i--) { ripples[i].r += 7 * dt; if (ripples[i].r > 420) ripples.splice(i, 1); }
    const links = [];
    for (let i = 0; i < stars.length; i++) {
      const s = stars[i], p = points[i];
      let tx, ty, depth = 1;
      if (p) {
        let px = p.x, py = p.y;
        if (p.g) { const [a, b, c] = p.g; px = a * cg + c * sg; const front = c * cg - a * sg; py = b * ct + front * st; depth = (front * ct - b * st) * .5 + .5; }
        tx = box.x + (px * cs - py * sn) * fit; ty = box.y + (px * sn + py * cs) * fit;
      } else {
        const flow = heat * s.z * 1.9 * dt, cx = s.hx - .5, cy = s.hy - .45, far = Math.hypot(cx, cy) || .01;
        s.hx += (.000018 * s.z + cx / far * flow * .0022) * dt; s.hy += cy / far * flow * .0022 * dt;
        if (s.hx < -.03 || s.hx > 1.03 || s.hy < -.03 || s.hy > 1.03) {
          if (heat > .1) { s.hx = .5 + (Math.random() - .5) * .3; s.hy = .45 + (Math.random() - .5) * .3; s.x = s.hx * W; s.y = s.hy * H; s.mix = -.6; }
          else s.hx = (s.hx + 1.03) % 1.06 - .03;
        }
        tx = s.hx * W; ty = s.hy * H;
      }
      s.mix += ((p ? 1 : 0) - s.mix) * (1 - Math.pow(.95, dt));
      if (calm.matches) { s.x = tx; s.y = ty; s.mix = p ? 1 : 0; }
      else {
        const pull = p ? .035 + (i % 7) * .004 : .02;
        s.vx += (tx - s.x) * pull * dt; s.vy += (ty - s.y) * pull * dt;
        if (finger.power > .02) {
          const dx = s.x - finger.x, dy = s.y - finger.y, d2 = dx * dx + dy * dy;
          if (d2 < 12100) {
            const d = Math.sqrt(d2) || 1, f = (1 - d / 110) * finger.power;
            if (p) { s.vx += dx / d * f * 3.4 * dt; s.vy += dy / d * f * 3.4 * dt; }
            else { s.vx += (-dx * .018 - dy / d * .9) * f * dt; s.vy += (-dy * .018 + dx / d * .9) * f * dt; if (links.length < 14) links.push(s); }
          }
        }
        for (const w of ripples) {
          const dx = s.x - w.x, dy = s.y - w.y, d = Math.hypot(dx, dy) || 1, gap = Math.abs(d - w.r);
          if (gap < 26) { const f = (1 - gap / 26) * (1 - w.r / 420) * 1.5 * dt; s.vx += dx / d * f; s.vy += dy / d * f; }
        }
        const drag = Math.pow(.8, dt); s.vx *= drag; s.vy *= drag; s.x += s.vx * dt; s.y += s.vy * dt;
      }
      const wink = .62 + .38 * Math.sin(time / (900 + i % 9 * 160) + s.phase), m = Math.max(0, s.mix);
      const r = p ? p.s * (.5 + .5 * m) * (p.g && !p.key ? .45 + depth * .75 : 1) : s.r * s.z;
      const alpha = p ? (p.g ? (depth < .42 && !p.key ? .14 : .35 + depth * .6) : .5 + .5 * wink) : wink * (.25 + s.z * .5) * Math.min(1, 1 + s.mix);
      ctx.globalAlpha = Math.max(0, Math.min(1, alpha)) * bright;
      const d = r * (p?.key ? 7 : 5.4);
      ctx.drawImage(p?.key || s.gold ? GOLD : BLUE, s.x - d / 2, s.y - d / 2, d, d);
      if (p?.key && p.s > 2) {
        const k = r * (2.6 + wink * 1.4);
        ctx.fillStyle = '#fff1d6'; ctx.globalAlpha *= .5;
        ctx.fillRect(s.x - k, s.y - .35, k * 2, .7); ctx.fillRect(s.x - .35, s.y - k, .7, k * 2);
      }
      if (!p && heat > .12) {
        const cx = s.x - W / 2, cy = s.y - H * .45, far = Math.hypot(cx, cy) || 1, len = heat * s.z * 13 * Math.min(1, far / 180);
        ctx.globalAlpha *= .4; ctx.strokeStyle = '#ffe0b8'; ctx.lineWidth = .7;
        ctx.beginPath(); ctx.moveTo(s.x, s.y); ctx.lineTo(s.x - cx / far * len, s.y - cy / far * len); ctx.stroke();
      }
    }
    const settle = calm.matches ? 1 : Math.max(0, Math.min(1, (figureAge - 26) / 45));
    if (figure?.line && settle) {
      ctx.strokeStyle = '#ffdca6'; ctx.lineWidth = 1; ctx.globalAlpha = .55 * settle * bright;
      ctx.beginPath();
      const shown = 1 + (figure.line.length - 1) * settle;
      figure.line.slice(0, Math.ceil(shown)).forEach((n, i) => ctx[i ? 'lineTo' : 'moveTo'](stars[n].x, stars[n].y));
      ctx.stroke();
    }
    if (figure?.strokes && settle) {
      ctx.save(); ctx.translate(box.x, box.y); ctx.scale(fit / figure.unit, fit / figure.unit);
      ctx.beginPath(); ctx.arc(0, 0, 53, 0, TAU); ctx.clip();
      ctx.strokeStyle = '#ffe2b4'; ctx.lineWidth = .6;
      for (const s of figure.strokes) { ctx.globalAlpha = s.alpha * settle * bright; ctx.stroke(s.path); }
      ctx.restore();
    }
    if (links.length) {
      ctx.strokeStyle = '#ffdca6'; ctx.lineWidth = .7; ctx.globalAlpha = .3 * finger.power * bright; ctx.beginPath();
      links.sort((a, b) => Math.atan2(a.y - finger.y, a.x - finger.x) - Math.atan2(b.y - finger.y, b.x - finger.x))
        .forEach((s, i) => ctx[i ? 'lineTo' : 'moveTo'](s.x, s.y));
      ctx.stroke();
    }
    for (const w of ripples) {
      ctx.strokeStyle = '#ffe3bb'; ctx.lineWidth = 1; ctx.globalAlpha = Math.max(0, .2 * (1 - w.r / 260)) * bright;
      ctx.beginPath(); ctx.arc(w.x, w.y, w.r, 0, TAU); ctx.stroke();
    }
    ctx.globalAlpha = 1;
  }

  function again() { if (!queued) { queued = true; requestAnimationFrame(step); } }
  function wake(ms = 1200) { lively = Math.max(lively, performance.now() + ms); again(); }

  addEventListener('resize', resize);
  document.addEventListener('visibilitychange', () => { last = 0; wake(); });
  calm.addEventListener('change', () => wake());
  document.addEventListener('scroll', () => wake(300), {capture:true, passive:true});
  addEventListener('pointerdown', e => {
    if (calm.matches) return;
    Object.assign(finger, {x:e.clientX, y:e.clientY, down:true});
    if (ripples.length < 4) ripples.push({x:e.clientX, y:e.clientY, r:4});
    wake();
  }, {passive:true});
  addEventListener('pointermove', e => {
    if (calm.matches) return;
    if (finger.down || e.pointerType === 'mouse') Object.assign(finger, {x:e.clientX, y:e.clientY, down:finger.down || e.buttons > 0});
    if (finger.down) wake();
  }, {passive:true});
  for (const type of ['pointerup','pointercancel']) addEventListener(type, () => { finger.down = false; wake(); }, {passive:true});
  resize();

  return {
    shape,
    stage(el) { stage = el; wake(); },
    dim(value) { brightGoal = value; wake(); },
    think(on) { heatGoal = on ? 1 : 0; wake(); },
    clock(time) {
      const [h, m] = (time || '').split(':').map(Number);
      dayGoal = Number.isFinite(h) ? Math.cos((h + (m || 0) / 60 - 12) / 12 * Math.PI) : -1;
      wake(3000);
    },
    burst() { if (!calm.matches) ripples.push({x:box.x, y:box.y, r:4}); wake(); }
  };
})();
