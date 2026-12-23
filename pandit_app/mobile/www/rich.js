/* Rich answers: sanitized Markdown, plus the interactive blocks described in backend/visuals.py. */
const Rich = (() => {
  const SVG = 'http://www.w3.org/2000/svg';
  const buzz = (ms = 8) => { try { navigator.vibrate?.(ms); } catch (_) {} };

  function el(tag, props = {}, ...kids) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(props)) {
      if (v == null || v === false) continue;
      if (k === 'class') node.className = v;
      else if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
      else if (k in node && k !== 'list' && k !== 'style') node[k] = v;
      else node.setAttribute(k, v === true ? '' : v);
    }
    node.append(...kids.filter(kid => kid != null && kid !== false));
    return node;
  }
  function draw(tag, attrs = {}, ...kids) {
    const node = document.createElementNS(SVG, tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    node.append(...kids);
    return node;
  }
  const icon = d => { const s = draw('svg', {viewBox:'0 0 24 24', 'aria-hidden':'true', class:'ico'}); d.split('|').forEach(p => s.append(draw('path', {d:p}))); return s; };
  const ICONS = {
    copy:'M9 9h11v11H9z|M5 15H4V4h11v1', check:'M5 12.5l4.5 4.5L19 7.5', retry:'M20 11a8 8 0 1 0-2.3 6.2|M20 5v6h-6', share:'M12 15V4|M8 7.5L12 4l4 3.5|M5 13v6h14v-6',
    flag:'M6 21V4|M6 4.5h11l-2.2 4 2.2 4H6', shape:'M4 6h16|M4 12h10|M4 18h7|M17 14l4 4-4 4', grow:'M9 4H4v5|M15 20h5v-5|M4 4l6 6|M20 20l-6-6', close:'M6 6l12 12|M18 6L6 18',
    tip:'M9 18h6|M10 21h4|M12 3a6 6 0 0 0-3.5 10.9V15h7v-1.1A6 6 0 0 0 12 3z', note:'M12 11v6|M12 7.5v.01|M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z',
    watch:'M12 4l9 16H3z|M12 10v4.5|M12 17.3v.01', key:'M12 3l2.6 6 6.4.6-4.8 4.3 1.4 6.4L12 17l-5.6 3.3 1.4-6.4L3 9.6 9.4 9z'
  };

  async function copy(text, button) {
    try { await navigator.clipboard.writeText(text); }
    catch (_) {
      const area = el('textarea', {value:text, style:'position:fixed;opacity:0'});
      document.body.append(area); area.select(); document.execCommand('copy'); area.remove();
    }
    buzz();
    button.classList.add('did');
    const old = [...button.childNodes];
    button.replaceChildren(icon(ICONS.check));
    setTimeout(() => { button.classList.remove('did'); button.replaceChildren(...old); }, 1300);
  }

  /* ---------- Markdown ---------- */
  const md = new marked.Marked({gfm:true, extensions:[
    {name:'mark', level:'inline', start:s => s.indexOf('=='),
      tokenizer(src) { const m = /^==(?=\S)([^\n]+?)==(?!=)/.exec(src); if (m) return {type:'mark', raw:m[0], tokens:this.lexer.inlineTokens(m[1])}; },
      renderer(t) { return `<mark>${this.parser.parseInline(t.tokens)}</mark>`; }},
    {name:'visual', level:'block', start:s => s.match(/^ *\{\{/m)?.index,
      tokenizer(src) { const m = /^ *\{\{\s*(\w+)\s*(?::\s*([^}\n]*?))?\s*\}\} *(?:\n+|$)/.exec(src); if (m) return {type:'visual', raw:m[0], kind:m[1], arg:m[2] || ''}; },
      renderer() { return ''; }}
  ]});
  const clean = html => DOMPurify.sanitize(html, {
    FORBID_TAGS:['style','form','iframe','img','video','audio','svg','math','button','textarea','select'], FORBID_ATTR:['style','id','name'], RETURN_DOM_FRAGMENT:true
  });

  function blocksOf(text) {
    const out = [];
    let open = null, depth = 0;
    for (const token of md.lexer(text)) {
      if (token.type === 'html' || open) {
        if (token.type === 'html') depth += (token.raw.match(/<details/gi) || []).length - (token.raw.match(/<\/details>/gi) || []).length;
        if (depth < 0) depth = 0;
        if (open) { open.raw += token.raw; open.tokens.push(token); }
        else if (depth > 0) { open = {type:'group', raw:token.raw, tokens:[token]}; out.push(open); continue; }
        if (open) { if (depth <= 0) { open = null; depth = 0; } continue; }
      }
      if (token.type !== 'space') out.push(token);
    }
    return out;
  }

  const drawn = {timeline, compare, chart, followups, mermaid:diagram};
  const sources = {pulse, outlook, chart:birthChart};

  function render(token, ctx, open) {
    const block = el('div', {class:'blk'});
    if (token.type === 'visual') {
      const data = sources[token.kind]?.(ctx, token.arg);
      if (data) block.append(data);
      else block.hidden = true;
      return block;
    }
    if (token.type === 'code') {
      const kind = (token.lang || '').trim().split(/\s/)[0].toLowerCase();
      if (drawn[kind]) {
        // Charts wait for the server's number check, so an unverified one never flashes up.
        if (open || (kind === 'chart' && !ctx.done)) { block.append(el('div', {class:'viz ghost'}, kind === 'followups' ? '' : `Drawing ${kind === 'mermaid' ? 'diagram' : kind}…`)); return block; }
        try { block.append(drawn[kind](token.text, ctx)); return block; } catch (_) {}
      }
      const button = el('button', {type:'button', class:'mini', 'aria-label':'Copy code', onclick:() => copy(token.text, button)}, icon(ICONS.copy));
      block.append(el('div', {class:'code'}, el('header', {}, el('span', {}, kind || 'text'), button), el('pre', {}, el('code', {}, token.text))));
      return block;
    }
    block.append(clean(md.parser(token.type === 'group' ? token.tokens : [token])));
    polish(block, ctx);
    return block;
  }

  /* Only blocks whose source changed are replaced, so open panels and selections survive streaming. */
  function update(host, text, ctx) {
    const tokens = blocksOf(text || '');
    tokens.forEach((token, i) => {
      const open = !ctx.done && i === tokens.length - 1;
      const unfinished = open && token.type === 'code' && !/\n\s*(```|~~~)\s*$/.test(token.raw);
      const key = `${token.raw}|${unfinished}|${token.type === 'code' && /chart/.test(token.lang) ? ctx.done : ''}`;
      const now = host.children[i];
      if (now?.source === key) return;
      const next = render(token, ctx, unfinished);
      next.source = key;
      if (now) { next.classList.add('still'); now.replaceWith(next); } else host.append(next);
    });
    while (host.children.length > tokens.length) host.lastElementChild.remove();
  }

  const CALLOUTS = {tip:['tip','Try this'], note:['note','Good to know'], watch:['watch','Watch for'], warning:['watch','Watch for'], caution:['watch','Watch for'], key:['key','Key point'], important:['key','Key point']};
  function polish(root, ctx) {
    root.querySelectorAll('a[href]').forEach(a => { a.target = '_blank'; a.rel = 'noopener noreferrer'; });
    root.querySelectorAll('blockquote').forEach(quote => {
      const first = quote.querySelector('p'), found = /^\s*\[!(\w+)\]\s*/.exec(first?.textContent || '');
      const type = CALLOUTS[found?.[1].toLowerCase()];
      if (!type) return;
      const lead = first.firstChild;
      lead.textContent = lead.textContent.replace(/^\s*\[!\w+\][ \t]*\n?/, '');
      const box = el('aside', {class:`callout ${type[0]}`}, el('div', {class:'callout-h'}, icon(ICONS[type[0]]), type[1]));
      if (!first.textContent.trim()) first.remove();
      box.append(...quote.childNodes);
      quote.replaceWith(box);
    });
    root.querySelectorAll('li > input[type=checkbox], li > p > input[type=checkbox]').forEach(box => {
      const item = box.closest('li'), words = item.textContent.trim(), key = `ecliptiq_done:${ctx.user || ''}:${words.slice(0, 120)}`;
      box.disabled = false;
      box.checked = localStorage.getItem(key) === '1' || box.checked;
      item.classList.add('task');
      item.parentElement.classList.add('tasks');
      const label = el('label', {}); label.append(...item.childNodes); item.append(label);
      box.addEventListener('change', () => { buzz(12); box.checked ? localStorage.setItem(key, '1') : localStorage.removeItem(key); });
    });
    root.querySelectorAll('table').forEach(table => {
      const heads = [...table.querySelectorAll('thead th')], body = table.tBodies[0];
      const button = el('button', {type:'button', class:'mini', title:'Copy table', 'aria-label':'Copy table', onclick:() => copy([...table.rows].map(r => [...r.cells].map(c => c.textContent.trim()).join('\t')).join('\n'), button)}, icon(ICONS.copy));
      const wrap = el('div', {class:'sheet'});
      table.replaceWith(wrap);
      wrap.append(el('div', {class:'scroll', tabIndex:0}, table), button);
      if (!body || body.rows.length < 3) return;
      heads.forEach((head, i) => {
        const sorter = el('button', {type:'button', onclick:() => {
          const up = head.getAttribute('aria-sort') !== 'ascending';
          const value = row => row.cells[i]?.textContent.trim() || '';
          const number = t => { const m = /^[^\d-]{0,2}(-?\d[\d,]*(?:\.\d+)?)(?:\s*(?:%|\/\s*\d+))?$/.exec(t); return m ? Number(m[1].replace(/,/g, '')) : NaN; };
          const numeric = [...body.rows].every(row => Number.isFinite(number(value(row))));
          [...body.rows].sort((a, b) => (numeric ? number(value(a)) - number(value(b)) : value(a).localeCompare(value(b), undefined, {numeric:true})) * (up ? 1 : -1)).forEach(row => body.append(row));
          heads.forEach(h => h.removeAttribute('aria-sort'));
          head.setAttribute('aria-sort', up ? 'ascending' : 'descending');
          buzz();
        }});
        sorter.append(...head.childNodes); head.append(sorter);
      });
    });
  }

  /* ---------- Written blocks ---------- */
  const lines = text => text.split('\n').map(l => l.trim()).filter(Boolean);
  const frame = (title, ...kids) => el('figure', {class:'viz'}, title ? el('figcaption', {}, title) : null, ...kids);

  function timeline(text, ctx) {
    let title = '';
    const items = [];
    for (const line of lines(text)) {
      if (/^title\s*:/i.test(line)) { title = line.replace(/^title\s*:\s*/i, ''); continue; }
      const cells = line.replace(/^[-|]\s*/, '').split('|').map(c => c.trim());
      if (cells.length < 2) continue;
      const tone = /^(good|care|neutral)$/i.test(cells.at(-1)) ? cells.pop().toLowerCase() : 'neutral';
      items.push({when:cells[0], what:cells[1], more:cells.slice(2).join(' · '), tone});
    }
    if (!items.length) throw new Error('empty');
    const list = el('ol', {class:'timeline'});
    items.forEach(item => {
      const row = el('li', {class:item.tone},
        el('button', {type:'button', 'aria-expanded':'false', onclick:() => {
          const on = !row.classList.contains('on');
          list.querySelectorAll('.on').forEach(o => { o.classList.remove('on'); o.firstChild.setAttribute('aria-expanded', 'false'); });
          row.classList.toggle('on', on); row.firstChild.setAttribute('aria-expanded', String(on)); buzz();
        }}, el('time', {}, item.when), el('b', {}, item.what), item.more ? el('span', {}, item.more) : null),
        ctx.ask ? el('button', {type:'button', class:'ask-this', onclick:() => ctx.ask(`Tell me more about ${item.when}: ${item.what}`)}, 'Ask about this') : null);
      list.append(row);
    });
    return frame(title, list);
  }

  function compare(text, ctx) {
    const options = [];
    for (const line of lines(text)) {
      if (/^#+\s*/.test(line)) options.push({name:line.replace(/^#+\s*/, ''), points:[]});
      else if (options.length && /^[+\-–]\s*/.test(line)) options.at(-1).points.push({plus:line[0] === '+', text:line.replace(/^[+\-–]\s*/, '')});
    }
    if (options.length < 2) throw new Error('needs two');
    const row = el('div', {class:'compare'});
    options.forEach(option => {
      const card = el('section', {}, el('h4', {}, option.name),
        el('ul', {}, ...option.points.map(p => el('li', {class:p.plus ? 'plus' : 'minus'}, p.text))),
        ctx.ask ? el('button', {type:'button', onclick:() => { row.querySelectorAll('.picked').forEach(c => c.classList.remove('picked')); card.classList.add('picked'); ctx.ask(`I'm leaning towards "${option.name}". What should I do next?`); }}, 'Choose this') : null);
      row.append(card);
    });
    return frame('', row);
  }

  function followups(text, ctx) {
    const box = el('div', {class:'followups'});
    lines(text).slice(0, 3).forEach(line => {
      const q = line.replace(/^([-*•]|\d+[.)])\s*/, '').replace(/^["“]|["”]$/g, '');
      box.append(el('button', {type:'button', onclick:() => ctx.ask?.(q)}, el('span', {}, q), icon('M7 17L17 7|M9 7h8v8')));
    });
    return box;
  }

  const HUES = ['#f3c48d','#8fc6ef','#e79aa6','#9bd8b4'];
  function chart(text) {
    const spec = {type:'line', title:'', unit:'', x:[]}, series = [];
    for (const line of lines(text)) {
      const at = line.indexOf(':');
      if (at < 1) continue;
      const key = line.slice(0, at).trim(), value = line.slice(at + 1).trim();
      if (['type','title','unit'].includes(key.toLowerCase())) spec[key.toLowerCase()] = value;
      else if (key.toLowerCase() === 'x') spec.x = value.split(',').map(v => v.trim());
      else series.push({name:key, values:value.split(',').map(Number)});
    }
    if (!spec.x.length || !series.length || series.some(s => s.values.length !== spec.x.length || s.values.some(v => !Number.isFinite(v)))) throw new Error('bad chart');
    return plot(spec, series);
  }

  /* Drag across the plot to read values; tap a legend entry to hide a series. */
  function plot(spec, series, detail) {
    const w = 340, h = 168, left = 26, right = 10, top = 12, bottom = 24, n = spec.x.length;
    const peak = Math.max(...series.flatMap(s => s.values)), floor = Math.min(0, ...series.flatMap(s => s.values));
    const max = spec.max || (peak <= 10 ? 10 : peak <= 100 ? 100 : peak * 1.1) || 1;
    const bar = spec.type.toLowerCase() === 'bar';
    const x = i => bar ? left + (i + .5) * (w - left - right) / n : left + (n === 1 ? .5 : i / (n - 1)) * (w - left - right);
    const y = v => top + (1 - (v - floor) / (max - floor)) * (h - top - bottom);
    const svg = draw('svg', {viewBox:`0 0 ${w} ${h}`, role:'img', 'aria-label':`${spec.title || 'Chart'}. ${series.map(s => `${s.name}: ${s.values.map((v, i) => `${spec.x[i]} ${v}`).join(', ')}`).join('. ')}`});
    for (const f of [0, .5, 1]) {
      const v = floor + (max - floor) * f;
      svg.append(draw('line', {x1:left, x2:w - right, y1:y(v), y2:y(v), class:'grid'}), draw('text', {x:left - 6, y:y(v) + 3, class:'tick', 'text-anchor':'end'}, String(Math.round(v * 10) / 10)));
    }
    const every = Math.ceil(n / 6);
    spec.x.forEach((label, i) => { if (i % every === 0) svg.append(draw('text', {x:x(i), y:h - 6, class:'tick', 'text-anchor':'middle'}, label)); });
    const groups = series.map((s, k) => {
      const color = HUES[k % HUES.length], g = draw('g', {style:`--c:${color}`});
      if (bar) {
        const slot = (w - left - right) / n * .68 / series.length;
        s.values.forEach((v, i) => g.append(draw('rect', {x:x(i) - slot * series.length / 2 + k * slot + 1, y:Math.min(y(v), y(0)), width:Math.max(1, slot - 2), height:Math.abs(y(v) - y(0)), rx:Math.min(4, slot / 3), class:'bar'})));
      } else {
        const path = s.values.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)} ${y(v).toFixed(1)}`).join('');
        if (k === 0) g.append(draw('path', {d:`${path}L${x(n - 1)} ${y(floor)}L${x(0)} ${y(floor)}Z`, class:'area'}));
        g.append(draw('path', {d:path, class:'curve', pathLength:1}));
      }
      g.append(draw('circle', {r:4.5, class:'dot'}));
      svg.append(g);
      return g;
    });
    const rule = draw('line', {y1:top, y2:h - bottom, class:'rule'}); svg.prepend(rule);
    const when = el('b', {}), note = el('p', {class:'why'});
    const keys = series.map((s, k) => el('button', {type:'button', class:'legend', 'aria-pressed':'true', style:`--c:${HUES[k % HUES.length]}`, onclick:e => {
      const off = groups[k].classList.toggle('off'); e.currentTarget.setAttribute('aria-pressed', String(!off)); buzz();
    }}, el('i', {}), s.name, el('em', {})));
    let at = -1;
    function read(i) {
      if (i === at) return;
      if (at >= 0) buzz(4);
      at = i;
      rule.setAttribute('x1', x(i)); rule.setAttribute('x2', x(i));
      when.textContent = spec.x[i];
      series.forEach((s, k) => {
        keys[k].querySelector('em').textContent = `${s.values[i]}${spec.unit || ''}`;
        const dot = groups[k].querySelector('.dot'); dot.setAttribute('cx', x(i)); dot.setAttribute('cy', y(s.values[i]));
        groups[k].querySelectorAll('.bar').forEach((b, j) => b.classList.toggle('lit', j === i));
      });
      if (detail) note.textContent = detail(i);
      surface.setAttribute('aria-valuenow', i); surface.setAttribute('aria-valuetext', `${spec.x[i]}: ${series.map(s => `${s.name} ${s.values[i]}`).join(', ')}`);
    }
    const seek = e => { const r = svg.getBoundingClientRect(), px = (e.clientX - r.left) / r.width * w; let best = 0; for (let i = 1; i < n; i++) if (Math.abs(x(i) - px) < Math.abs(x(best) - px)) best = i; read(best); };
    const surface = el('div', {class:'plot', tabIndex:0, role:'slider', 'aria-label':`Read values: ${spec.title || 'chart'}`, 'aria-valuemin':0, 'aria-valuemax':n - 1,
      onpointerdown:seek, onpointermove:e => { if (e.pointerType === 'mouse' || e.buttons) seek(e); },
      onkeydown:e => { const d = {ArrowRight:1, ArrowLeft:-1}[e.key]; if (d) { e.preventDefault(); read(Math.max(0, Math.min(n - 1, at + d))); } }}, svg);
    read(0);
    return frame(spec.title, el('div', {class:'readout'}, when, ...keys), surface, detail ? note : null, spec.foot ? el('small', {}, spec.foot) : null);
  }

  /* ---------- Diagram ---------- */
  let mermaidReady, diagramId = 0;
  function loadMermaid() {
    return mermaidReady ||= new Promise((resolve, reject) => {
      const tag = el('script', {src:'vendor/mermaid.js', onload:resolve, onerror:() => { mermaidReady = null; reject(new Error('Diagram engine unavailable')); }});
      document.head.append(tag);
    }).then(() => mermaid.initialize({startOnLoad:false, securityLevel:'strict', theme:'base', fontFamily:'inherit', suppressErrorRendering:true,
      flowchart:{curve:'basis', padding:14, nodeSpacing:34, rankSpacing:42},
      themeVariables:{darkMode:true, background:'transparent', primaryColor:'#1a2333', primaryTextColor:'#f7f1e6', primaryBorderColor:'#d9ab76', lineColor:'#a98d6c', secondaryColor:'#22293a', tertiaryColor:'#141b28', edgeLabelBackground:'#0d131e', fontSize:'15px'}}));
  }
  function diagram(text) {
    const stage = el('div', {class:'diagram'}, 'Drawing diagram…');
    const grow = el('button', {type:'button', class:'mini', 'aria-label':'Open diagram full screen', hidden:true, onclick:() => zoom(stage.firstElementChild)}, icon(ICONS.grow));
    loadMermaid().then(() => mermaid.render(`dgm${++diagramId}`, text)).then(({svg}) => {
      stage.innerHTML = svg; // Mermaid sanitizes labels in strict mode.
      stage.firstElementChild.removeAttribute('height');
      stage.onclick = () => zoom(stage.firstElementChild);
      grow.hidden = false;
    }).catch(() => { stage.replaceChildren(el('pre', {}, text)); });
    return frame('', stage, grow);
  }

  function zoom(svg) {
    const view = svg.cloneNode(true), pad = el('div', {class:'pad'}, view), points = new Map();
    let scale = 1, x = 0, y = 0, gap = 0;
    const place = () => { view.style.transform = `translate(${x}px,${y}px) scale(${scale})`; };
    const by = (f, cx = 0, cy = 0) => { const next = Math.max(.5, Math.min(6, scale * f)); x = cx - (cx - x) * next / scale; y = cy - (cy - y) * next / scale; scale = next; place(); };
    const spot = e => { const r = pad.getBoundingClientRect(); return [e.clientX - r.left - r.width / 2, e.clientY - r.top - r.height / 2]; };
    const dialog = el('dialog', {class:'zoom', onclose:() => dialog.remove()}, pad,
      el('div', {class:'zoom-bar'},
        el('button', {type:'button', 'aria-label':'Zoom out', onclick:() => by(.75)}, '−'),
        el('button', {type:'button', 'aria-label':'Zoom in', onclick:() => by(1.35)}, '+'),
        el('button', {type:'button', 'aria-label':'Close', onclick:() => dialog.close()}, icon(ICONS.close))));
    pad.onpointerdown = e => { pad.setPointerCapture(e.pointerId); points.set(e.pointerId, e); gap = 0; };
    pad.onpointermove = e => {
      const old = points.get(e.pointerId);
      if (!old) return;
      points.set(e.pointerId, e);
      if (points.size === 1) { x += e.clientX - old.clientX; y += e.clientY - old.clientY; place(); return; }
      const [a, b] = [...points.values()], now = Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY), [ax, ay] = spot(a), [bx, by2] = spot(b);
      if (gap) by(now / gap, (ax + bx) / 2, (ay + by2) / 2);
      gap = now;
    };
    pad.onpointerup = pad.onpointercancel = e => { points.delete(e.pointerId); gap = 0; };
    pad.onwheel = e => { e.preventDefault(); by(e.deltaY < 0 ? 1.12 : .89, ...spot(e)); };
    document.body.append(dialog);
    dialog.showModal();
  }

  /* ---------- Calculated visuals ---------- */
  const mood = v => v >= 60 ? 'good' : v >= 35 ? 'neutral' : 'care';
  function pulse(ctx) {
    const days = ctx.visuals?.pulse?.days;
    if (!days?.length) return null;
    const bars = el('div', {class:'days'}), info = el('div', {class:'day-info', 'aria-live':'polite'});
    function pick(i) {
      const d = days[i];
      [...bars.children].forEach((b, k) => b.setAttribute('aria-pressed', String(k === i)));
      info.replaceChildren(
        el('div', {class:'parts'}, ...['Morning','Midday','Evening'].map((name, k) => el('div', {class:mood(d.slices[k])}, el('span', {}, name), el('b', {}, String(d.slices[k])), el('i', {style:`--v:${d.slices[k]}%`})))),
        el('dl', {}, el('dt', {}, 'Rahu Kaal'), el('dd', {}, d.pause.replace('-', '–')), el('dt', {}, 'Moon'), el('dd', {}, d.moon), el('dt', {}, 'Tara'), el('dd', {}, d.tara.replace(/([a-z])([A-Z])/g, '$1 $2'))),
        el('div', {class:'loads'}, ...Object.entries(d.load).map(([k, v]) => el('span', {class:v.toLowerCase()}, `${k} · ${{HIGH:'high', MOD:'some', LOW:'low'}[v] || v.toLowerCase()} pressure`))));
    }
    days.forEach((d, i) => {
      const [name, date] = d.day.split(' ');
      bars.append(el('button', {type:'button', class:mood(d.score), 'aria-label':`${d.day}, index ${d.score}`, onclick:() => { pick(i); buzz(); }},
        el('em', {}, String(d.score)), el('i', {style:`--v:${Math.max(4, d.score)}%`}), el('span', {}, name), el('b', {}, date)));
    });
    pick(0);
    return frame('Day by day', bars, info, el('small', {}, 'Traditional index, 50 is a typical day. Tap a day.'));
  }

  const shortDate = (iso, year) => new Date(iso + 'T00:00:00').toLocaleDateString(undefined, year ? {month:'short'} : {day:'numeric', month:'short'});
  function outlook(ctx) {
    const data = ctx.visuals?.outlook;
    if (!data?.rows?.length) return null;
    const long = (new Date(data.rows.at(-1).start) - new Date(data.rows[0].start)) / 864e5 > 150;
    const names = data.rows.map(r => shortDate(r.start, long));
    const foot = 'Traditional scores out of 10, not probabilities.';
    if (!data.areas) return plot({type:'line', title:data.title, x:names, max:10, foot}, [
      {name:'Support', values:data.rows.map(r => r.gain)}, {name:'Pressure', values:data.rows.map(r => r.risk)}], i => (data.rows[i].why || '').replace(/^Active (\w+) activates (.+)$/, '$1 period supports $2'));
    const says = el('p', {class:'why', 'aria-live':'polite'}, 'Brighter means more support. Tap a square.');
    const grid = el('div', {class:'heat', style:`--n:${names.length}`}, el('span', {}), ...names.map(n => el('span', {class:'top'}, n)));
    data.areas.forEach((area, a) => {
      grid.append(el('span', {class:'side'}, area));
      data.rows.forEach((row, i) => {
        const [gain, risk] = row.areas[a];
        grid.append(el('button', {type:'button', style:`--g:${gain / 10}`, 'aria-label':`${area}, ${names[i]}: support ${gain}, pressure ${risk}`, onclick:e => {
          grid.querySelector('.on')?.classList.remove('on'); e.currentTarget.classList.add('on'); buzz();
          says.textContent = `${area}, from ${names[i]}: support ${gain}, pressure ${risk}`;
        }}, gain.toFixed(0)));
      });
    });
    return frame('Outlook by area', el('div', {class:'scroll'}, grid), says, el('small', {}, foot));
  }

  /* North Indian chart. House numbers run anticlockwise from the top diamond. */
  const HOUSES = [
    ['50,0 75,25 50,50 25,25', 50, 25, 'Self, body and direction'], ['0,0 50,0 25,25', 25, 9, 'Money, speech and family'], ['0,0 25,25 0,50', 9, 25, 'Effort, skills and siblings'],
    ['0,50 25,25 50,50 25,75', 25, 50, 'Home, mother and inner peace'], ['0,50 25,75 0,100', 9, 75, 'Children, creativity and learning'], ['0,100 25,75 50,100', 25, 91, 'Work routine, obstacles and health'],
    ['50,100 25,75 50,50 75,75', 50, 75, 'Marriage and partnerships'], ['50,100 75,75 100,100', 75, 91, 'Change, shared resources and depth'], ['100,100 75,75 100,50', 91, 75, 'Fortune, father, belief and travel'],
    ['100,50 75,75 50,50 75,25', 75, 50, 'Career and public role'], ['100,50 75,25 100,0', 91, 25, 'Gains, friends and networks'], ['100,0 75,25 50,0', 75, 9, 'Rest, expenses and distant places']];
  const SHORT = {Sun:'Su', Moon:'Mo', Mars:'Ma', Mercury:'Me', Jupiter:'Ju', Venus:'Ve', Saturn:'Sa', Rahu:'Ra', Ketu:'Ke'};
  function wheel(summary, title, ctx = {}) {
    const planets = summary?.planets, first = signs.findIndex(s => s[0] === (summary?.lagna_sign || planets?.Ascendant?.sign));
    if (!planets || first < 0) return null;
    const svg = draw('svg', {viewBox:'-1 -1 102 102', class:'kundli'}), info = el('div', {class:'house-info', 'aria-live':'polite'});
    const inside = Array.from({length:12}, () => []);
    for (const [name, p] of Object.entries(planets)) if (SHORT[name] && p.house) inside[p.house - 1].push([name, p]);
    const cells = HOUSES.map(([shape, cx, cy, about], i) => {
      const sign = signs[(first + i) % 12][0], here = inside[i], g = draw('g', {tabindex:0, role:'button', 'aria-label':`House ${i + 1}, ${sign}. ${here.map(p => p[0]).join(', ') || 'No planets'}`});
      g.append(draw('polygon', {points:shape}), draw('text', {x:cx, y:cy + (here.length ? -4 : 1.4), class:'rashi'}, String((first + i) % 12 + 1)));
      const per = i % 3 ? 2 : 3;
      for (let k = 0; k < here.length; k += per) g.append(draw('text', {x:cx, y:cy + 1.6 + k / per * 5, class:'graha'}, here.slice(k, k + per).map(p => SHORT[p[0]]).join(' ')));
      const pick = () => {
        cells.forEach(c => c.classList.toggle('on', c === g));
        info.replaceChildren(el('b', {}, `House ${i + 1} · ${sign}`), el('span', {}, about),
          ...here.map(([name, p]) => el('div', {}, el('strong', {}, name), ` ${p.degree}° · ${mansion(p.nakshatra)}${p.dignity && p.dignity !== 'Neutral' ? ` · ${p.dignity.replace(/([a-z])([A-Z])/g, '$1 $2').toLowerCase()}` : ''}`)),
          here.length ? '' : el('div', {}, 'No planets here'),
          ctx.ask ? el('button', {type:'button', class:'ask-this', onclick:() => ctx.ask(`What does house ${i + 1} in ${sign}${here.length ? ` with ${here.map(p => p[0]).join(' and ')}` : ''} mean in ${title ? `${title}'s` : 'my'} chart?`)}, 'Ask about this') : '');
      };
      g.addEventListener('click', () => { pick(); buzz(); });
      g.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(); } });
      g.pick = pick;
      return g;
    });
    svg.append(...cells);
    cells[0].pick();
    return frame(title ? `${title}’s chart` : 'Your birth chart', el('div', {class:'kundli-row'}, svg, info));
  }
  function birthChart(ctx, name) {
    if (!name) return wheel(ctx.profile?.natal_summary, '', ctx);
    const person = (ctx.people || []).find(p => p.name.toLowerCase() === name.toLowerCase());
    return person?.time_known ? wheel(person.natal_summary, person.name, ctx) : null;
  }

  const words = text => (text || '').replace(/^\s*\{\{[^}]*\}\}\s*$/gm, '').replace(/```followups[\s\S]*?```/g, '').replace(/```\w*\n?|<\/?(details|summary)>/g, '')
    .replace(/^> ?\[!\w+\]\s*$/gm, '').replace(/^> ?/gm, '').replace(/==|\*\*|^#+ /gm, '').replace(/\n{3,}/g, '\n\n').trim();

  return {update, wheel, el, icon, ICONS, copy, words, buzz};
})();
