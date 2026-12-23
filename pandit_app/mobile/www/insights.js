/* Week, month and year readings in Brief; portrait, timeline and chart notes in Matrix. */
const Insights = (() => {
  const {el, icon, ICONS} = Rich;
  const store = new Map(), jobs = new Map();
  let span = 'today', part = 'portrait', offset = {week:0, month:0, year:0}, turn = 0;

  const deviceKey = (kind, at) => `ecliptiq_insight:${currentUser?.id}:${kind}:${at}`;
  const nth = n => `${n}${n % 100 > 10 && n % 100 < 14 ? 'th' : ['th','st','nd','rd'][n % 10] || 'th'}`;
  const asDate = iso => new Date(`${iso}T00:00:00`);
  const monthYear = iso => asDate(iso).toLocaleDateString(undefined, {month:'short', year:'numeric'});
  const card = (title, ...kids) => el('section', {class:'glass'}, title ? el('h2', {class:'sec-t'}, title) : null, ...kids);
  const pill = (text, run, accent) => el('button', {type:'button', class:`pill-btn${accent ? ' accent' : ''}`, onclick:run}, text);
  const prose = (text, cls = '') => el('div', {class:`prose ${cls}`}, ...String(text || '').split(/\n+/).filter(Boolean).map(p => el('p', {}, p)));

  /* ---------- Data ---------- */
  async function load(kind, at = 0) {
    const key = `${kind}:${at}`, owner = currentUser?.id;
    if (store.has(key)) return store.get(key);
    try {
      const res = await api(`/api/insights/${kind}?offset=${at}`);
      if (!res.ok) throw new Error();
      const data = await res.json();
      if (currentUser?.id !== owner) return null;
      keep(kind, at, data);
      return data;
    } catch (_) {
      try { return JSON.parse(localStorage.getItem(deviceKey(kind, at))); } catch (_) { return null; }
    }
  }
  function keep(kind, at, data) {
    store.set(`${kind}:${at}`, data);
    try { localStorage.setItem(deviceKey(kind, at), JSON.stringify(data)); } catch (_) {}
  }

  /* The calculated reading shows at once. The written version replaces it when it arrives. */
  async function write(kind, at, data, show) {
    if (data.written) return;
    const key = `${kind}:${at}`, owner = currentUser?.id;
    if (!jobs.has(key)) jobs.set(key, api('/api/insights/write', {method:'POST', body:JSON.stringify({kind, offset:at})})
      .then(res => res.ok ? res.json() : null).catch(() => null));
    show('writing');
    const made = await jobs.get(key);
    if (currentUser?.id !== owner) return;
    if (made?.written) { Object.assign(data, {text:made.text, written:true}); keep(kind, at, data); }
    else jobs.delete(key);
    show(data.written ? 'written' : 'plain');
  }

  function report(source, content, period = '', after) {
    const reasons = ['Offensive or upsetting', 'Harmful advice', 'Wrong about my chart', 'Something else'];
    const dialog = el('dialog', {class:'sheet-box', 'aria-label':'Report this text', onclose:() => dialog.remove()},
      el('h2', {}, 'What is wrong with it?'),
      ...reasons.map(reason => el('button', {type:'button', class:'row-btn', onclick:async () => {
        const res = await api('/api/report', {method:'POST', body:JSON.stringify({source, content, reason, period})}).catch(() => null);
        dialog.replaceChildren(el('h2', {}, res?.ok ? 'Thank you. We have it.' : 'That did not send. Try again later.'), el('button', {type:'button', class:'btn-primary', onclick:() => dialog.close()}, 'Close'));
        if (res?.ok) after?.();
      }}, reason)),
      el('button', {type:'button', class:'btn-ghost', onclick:() => dialog.close()}, 'Cancel'));
    document.body.append(dialog);
    dialog.showModal();
  }

  function byline(kind, at, data, state, share) {
    const line = {writing:'Writing a fuller reading…', written:'Written by AI from your calculated chart', plain:'Summary of the calculations'}[state];
    const tool = (name, path, run) => el('button', {type:'button', title:name, 'aria-label':name, onclick:e => run(e.currentTarget)}, icon(path));
    return el('footer', {class:'byline'}, el('span', {class:state === 'writing' ? 'shine' : '', role:'status'}, line),
      tool('Copy', ICONS.copy, b => Rich.copy(share(), b)),
      state === 'written' ? tool('Report', ICONS.flag, () => report(kind, JSON.stringify(data.text), data.key, () => {
        store.delete(`${kind}:${at}`); jobs.delete(`${kind}:${at}`); localStorage.removeItem(deviceKey(kind, at));
        if (kind === 'portrait') matrix(); else openPeriod();
      })) : null);
  }

  function shell(host, message) {
    host.replaceChildren(el('div', {class:'glass wait', role:'status'}, message));
  }

  /* ---------- Brief ---------- */
  const TITLES = {week:'Your week', month:'Your month', year:'Your year'};
  const LABELS = {work:'Work', people:'People', rest:'Rest', money:'Money', love:'Love and home'};

  function pickTiles(data) {
    const ahead = data.picks_ahead?.length, picks = ahead ? data.picks_ahead : data.picks;
    if (!picks?.length) return null;
    return card(ahead ? `Still ahead this ${data.kind}` : 'Days to choose', el('div', {class:'tiles'}, ...picks.map(p =>
      el('div', {class:p.for === 'Keep it light' ? 'care' : ''}, el('span', {}, p.for), el('b', {}, p.day)))));
  }

  function weekDays(data) {
    const host = el('div', {class:'rich'});
    Rich.update(host, '{{pulse}}', {visuals:{pulse:{days:data.days}}, done:true});
    const today = data.days.findIndex(d => d.iso === data.today);
    if (today > 0) host.querySelectorAll('.days button')[today]?.click();
    return host;
  }

  function monthDays(data) {
    const info = el('p', {class:'why', 'aria-live':'polite'}, 'Tap a day.');
    const lead = asDate(data.days[0].iso).getDay();
    const grid = el('div', {class:'calendar'}, ...['S','M','T','W','T','F','S'].map(d => el('span', {'aria-hidden':'true'}, d)), ...Array.from({length:lead}, () => el('i', {})),
      ...data.days.map(d => el('button', {type:'button', class:`${d.pace}${d.iso === data.today ? ' today' : ''}`, 'aria-pressed':'false', 'aria-label':`${d.label}, ${d.pace} day`, onclick:e => {
        grid.querySelectorAll('[aria-pressed=true]').forEach(b => b.setAttribute('aria-pressed', 'false'));
        e.currentTarget.setAttribute('aria-pressed', 'true'); Rich.buzz();
        info.textContent = `${d.label}: ${/^[aeiou]/.test(d.pace) ? 'an' : 'a'} ${d.pace} day. Morning ${d.slices[0]}, midday ${d.slices[1]}, evening ${d.slices[2]}. Attention goes to ${d.theme}.`;
      }}, String(asDate(d.iso).getDate()))));
    return card('Day by day', grid, el('div', {class:'key', 'aria-hidden':'true'}, ...['strong','good','ordinary','slow','weak'].map(p => el('span', {class:p}, p))), info);
  }

  function areaBars(data) {
    return card('Areas of life', ...data.areas.map(a => el('div', {class:'life'},
      el('div', {}, el('b', {}, a.name), el('span', {}, Math.abs(a.change) >= .5 ? `${a.change > 0 ? 'Better' : 'Less'} supported than last month` : 'Much like last month')),
      ...[['Support', a.support, 'good'], ['Pressure', a.pressure, 'care']].map(([name, v, tone]) => el('div', {class:`meter ${tone}`, role:'img', 'aria-label':`${name} ${v} of 10`}, el('span', {}, name), el('i', {style:`--v:${v * 10}%`}), el('em', {}, v.toFixed(1)))),
      a.why.length ? el('small', {}, `Because ${a.why.join(', and ')}.`) : null)), el('small', {class:'fine'}, 'Traditional scores out of 10, not probabilities.'));
  }

  function yearView(data) {
    const host = el('div', {class:'rich'});
    Rich.update(host, '{{outlook}}', {visuals:{outlook:data.outlook}, done:true});
    return [host, card('Best and hardest months', ...data.highs.map(h => el('div', {class:'life'}, el('div', {}, el('b', {}, h.name), el('span', {class:'up'}, `Best: ${h.best}`)),
      el('small', {}, [h.why.length ? `Because ${h.why.join(', and ')}.` : '', h.care ? `Most care: ${h.care}.` : ''].filter(Boolean).join(' '))))),
      card('Your birthday year', prose(`From ${asDate(data.birthday.date).toLocaleDateString(undefined, {day:'numeric', month:'long'})}, the annual focus sits in your ${nth(data.birthday.house)} house: ${data.birthday.theme}.`))];
  }

  function shiftList(data) {
    if (!data.shifts.length) return null;
    const row = s => el('div', {class:'shift'}, el('time', {dateTime:s.date}, s.day), el('div', {}, el('b', {}, s.title), el('p', {}, s.meaning)),
      el('button', {type:'button', class:'dispatch-ask', 'aria-label':`Ask about ${s.title}`, onclick:() => sendQuick(`What does "${s.title}" on ${s.day} mean for me?`)}, 'Ask'));
    const rows = data.shifts.map(row);
    return card('What changes', ...rows.slice(0, 5), rows.length > 5 ? el('details', {class:'more'}, el('summary', {}, `${rows.length - 5} more`), ...rows.slice(5)) : null);
  }

  function drawPeriod(host, data) {
    const {kind} = data, at = offset[kind], top = el('div', {}), extra = el('div', {});
    const share = () => [TITLES[kind], data.label, '', data.text.headline, '', data.text.story, '', ...Object.keys(LABELS).filter(k => data.text[k]).map(k => `${LABELS[k]}: ${data.text[k]}`)].join('\n');
    const show = state => {
      top.replaceChildren(el('article', {class:`glass reading ${state}`}, el('h2', {}, data.text.headline), prose(data.text.story),
        el('dl', {}, ...Object.keys(LABELS).filter(k => data.text[k]).flatMap(k => [el('dt', {}, LABELS[k]), el('dd', {}, data.text[k])])), byline(kind, at, data, state, share)));
      extra.replaceChildren(card('A question to sit with', prose(data.text.question), pill('Think it through', () => { switchTab('Chat'); setQuote(data.text.question); byId('chatInput').focus(); }, true)));
    };
    show(data.written ? 'written' : 'plain');
    const step = by => { offset[kind] += by; Rich.buzz(); openPeriod(); };
    const range = {week:[-4, 12], month:[-4, 12], year:[0, 0]}[kind];
    host.replaceChildren(
      el('header', {class:'page-head span-head'}, el('div', {}, el('h1', {}, TITLES[kind]), el('p', {}, data.label)),
        kind === 'year' ? null : el('nav', {'aria-label':'Change period'},
          el('button', {type:'button', 'aria-label':`Previous ${kind}`, disabled:at <= range[0], onclick:() => step(-1)}, '‹'),
          el('button', {type:'button', 'aria-label':`Next ${kind}`, disabled:at >= range[1], onclick:() => step(1)}, '›'))),
      data.usual ? el('p', {class:'usual'}, `${data.usual.words[0].toUpperCase()}${data.usual.words.slice(1)}. Average ${data.average}, where 50 is typical.`) : '',
      top,
      ...[data.plans?.length ? card('Your plans', ...data.plans.map(p => el('div', {class:'shift'}, el('div', {}, el('b', {}, p.title)), el('button', {type:'button', class:'dispatch-ask', onclick:() => sendQuick(`Give me an updated sky check for "${p.title}".`)}, 'Check')))) : null,
        kind === 'year' ? null : pickTiles(data), ...(kind === 'week' ? [weekDays(data)] : kind === 'month' ? [monthDays(data), areaBars(data)] : yearView(data)), shiftList(data), extra].filter(Boolean));
    write(kind, at, data, state => { if (top.isConnected) show(state); });
  }

  async function openPeriod() {
    const host = byId('briefPeriod'), mine = ++turn, kind = span, at = offset[kind];
    if (!store.has(`${kind}:${at}`)) shell(host, 'Calculating…');
    const data = await load(kind, at);
    if (mine !== turn || span !== kind) return;
    if (data) drawPeriod(host, data); else shell(host, 'This needs a connection. Try again when you are online.');
  }

  function brief(to = span) {
    span = to;
    select('briefSpan', to);
    byId('briefToday').hidden = to !== 'today';
    byId('briefPeriod').hidden = to === 'today';
    if (to === 'today') turn++; else if (currentUser) openPeriod();
  }

  function almanac(a) {
    const box = byId('almanacCard');
    box.hidden = !a;
    if (!a) return;
    const USE = {best:'best for anything', good:'good for beginnings', gain:'good for gains', travel:'good for travel'};
    box.querySelector('small').textContent = `${a.limbs[0].value} · ${a.limbs[1].value}`;
    box.lastElementChild.replaceChildren(
      el('dl', {class:'limbs'}, ...[...a.limbs.map(l => [l.name, l.value, l.until && `until ${l.until}`]), ['Sun', `${a.sunrise} – ${a.sunset}`, 'rise and set'], ['Rahu Kaal', a.rahu_kaal, 'avoid beginnings'], a.abhijit && ['Abhijit', a.abhijit, 'good for beginnings']]
        .filter(Boolean).flatMap(([name, value, note]) => [el('dt', {}, name), el('dd', {}, value, note ? el('small', {}, note) : null)])),
      el('h3', {class:'sec-t'}, 'Favourable hours (choghadiya)'), el('ul', {class:'slots'}, ...a.choghadiya.map(c => el('li', {}, el('b', {}, c.name), el('span', {}, c.time), el('small', {}, USE[c.use])))));
  }

  /* ---------- Matrix ---------- */
  function drawPortrait(data) {
    const host = byId('mxPortrait'), now = data.chapters.main.find(c => c.state === 'now');
    const share = () => [data.title, '', data.text.headline, '', data.text.story].join('\n');
    const show = state => host.replaceChildren(
      el('header', {class:'page-head'}, el('h1', {}, data.title)),
      el('article', {class:`glass reading ${state}`}, el('h2', {}, data.text.headline), prose(data.text.story), byline('portrait', 0, data, state, share)),
      card('Who you are', ...data.traits.map(t => el('div', {class:'trait'}, el('h3', {}, t.name), el('p', {}, data.text[t.key]), el('small', {}, t.from), t.note ? el('p', {class:'edge'}, t.note) : null))),
      card('Areas of life', ...data.areas.map(a => el('details', {class:'more'}, el('summary', {}, a.name), el('p', {}, data.text[a.key]), el('small', {}, a.from),
        pill('Ask about this', () => sendQuick(`Tell me more about ${a.name.toLowerCase()} in my birth chart, in plain language.`))))),
      card('Where you are now', prose(`${now.planet} period, ${asDate(now.start).getFullYear()} to ${asDate(now.end).getFullYear()}. ${now.text}`), pill('See your timeline', () => matrix('timeline'), true)));
    show(data.written ? 'written' : 'plain');
    write('portrait', 0, data, state => show(state));
  }

  function drawTimeline(data) {
    const {main, parts} = data.chapters, now = main.find(c => c.state === 'now'), sub = parts.find(c => c.state === 'now'), saturn = data.checks[0];
    const row = c => el('li', {class:c.state}, el('details', {open:c.state === 'now'}, el('summary', {}, el('b', {}, c.planet), el('span', {}, `${monthYear(c.start)} – ${monthYear(c.end)}`)), el('p', {}, c.text)));
    byId('mxTimeline').replaceChildren(
      el('header', {class:'page-head'}, el('h1', {}, 'Your timeline'), el('p', {}, 'Vimshottari periods, from your Moon at birth')),
      card(`${now.planet} period`, el('div', {class:'progress', role:'progressbar', 'aria-valuenow':now.progress, 'aria-valuemin':0, 'aria-valuemax':100, 'aria-label':`${now.planet} period`}, el('i', {style:`--v:${now.progress}%`})),
        el('p', {class:'hint'}, `${monthYear(now.start)} to ${monthYear(now.end)}. Now in its ${sub.planet} part, until ${monthYear(sub.end)}.`), prose(sub.text),
        pill('Ask what this means', () => sendQuick(`What does my ${now.planet} period with its ${sub.planet} sub-period mean for me until ${monthYear(sub.end)}?`), true)),
      card(`Inside the ${now.planet} period`, el('ol', {class:'chapters'}, ...parts.map(row))),
      card('Your life in chapters', el('ol', {class:'chapters'}, ...main.map(row))),
      card(saturn.name, el('p', {class:'result'}, saturn.result), prose(saturn.detail)));
  }

  function drawChart(data) {
    byId('mxChart').replaceChildren(
      card('Strength of each planet', ...data.strengths.map(s => el('div', {class:'life'}, el('div', {class:`meter ${s.percent >= 100 ? 'good' : 'mid'}`, role:'img', 'aria-label':`${s.planet} ${s.percent} percent`}, el('span', {}, s.planet), el('i', {style:`--v:${Math.min(100, s.percent / 2)}%`}), el('em', {}, `${s.percent}%`)), el('small', {}, s.text))),
        el('small', {class:'fine'}, 'Shadbala. The line marks 100%, the traditional minimum for that planet.')),
      card('Combinations in your chart', ...(data.combinations.length ? data.combinations.map(c => el('div', {class:'trait'}, el('h3', {}, c.name), el('p', {}, c.meaning), el('small', {}, c.rule))) : [prose('None of the combinations this app checks are present. That is common and says nothing bad about a chart.')])),
      card('Checks people ask about', ...data.checks.map(c => el('details', {class:'more'}, el('summary', {}, c.name, el('span', {}, ` ${c.result}`)), prose(c.detail)))));
  }

  async function matrix(to = part) {
    part = to;
    select('matrixNav', to);
    document.querySelectorAll('#tabProfile [data-part]').forEach(p => { p.hidden = p.dataset.part !== to; });
    if (to === 'account' || !currentUser) return;
    const host = byId({portrait:'mxPortrait', timeline:'mxTimeline', chart:'mxChart'}[to]);
    if (!store.has('portrait:0')) shell(host, 'Reading your chart…');
    const data = await load('portrait');
    if (part !== to) return;
    if (data) ({portrait:drawPortrait, timeline:drawTimeline, chart:drawChart})[to](data);
    else shell(host, 'This needs a connection. Try again when you are online.');
  }

  /* ---------- Tabs ---------- */
  function select(id, to) {
    byId(id).querySelectorAll('button').forEach(b => { const on = b.dataset.to === to; b.setAttribute('aria-selected', String(on)); b.tabIndex = on ? 0 : -1; });
  }
  for (const [id, open] of [['briefSpan', brief], ['matrixNav', matrix]]) {
    const bar = document.getElementById(id);
    bar.addEventListener('click', e => { const b = e.target.closest('button'); if (b) { Rich.buzz(); open(b.dataset.to); bar.closest('.tab-pane').scrollTop = 0; } });
    bar.addEventListener('keydown', e => {
      const by = {ArrowRight:1, ArrowLeft:-1}[e.key];
      if (!by) return;
      e.preventDefault();
      const all = [...bar.children], next = all[(all.indexOf(document.activeElement) + by + all.length) % all.length];
      next.focus(); next.click();
    });
  }

  function back() {
    if (byId('tabBrief').classList.contains('active') && span !== 'today') { brief('today'); return true; }
    if (byId('tabProfile').classList.contains('active') && part !== 'portrait') { matrix('portrait'); return true; }
    return false;
  }
  function reset() {
    store.clear(); jobs.clear(); turn++;
    offset = {week:0, month:0, year:0};
    for (const id of ['briefPeriod', 'mxPortrait', 'mxTimeline', 'mxChart']) byId(id).replaceChildren();
    part = 'portrait'; select('matrixNav', part);
    document.querySelectorAll('#tabProfile [data-part]').forEach(p => { p.hidden = p.dataset.part !== part; });
    span = 'today'; brief('today');
  }
  function forget(uid) {
    Object.keys(localStorage).filter(k => k.startsWith(`ecliptiq_insight:${uid}:`)).forEach(k => localStorage.removeItem(k));
  }
  return {brief, matrix, almanac, report, back, reset, forget};
})();
