/* Surge: "On the water" at a glance (Good / Fair / Rough), the next 24 hours and a 7-day outlook.
   Uses the app's own location, wind unit and height unit (state.location, state.windUnit, state.tideUnit).
   Data: Open-Meteo forecast + marine APIs, fetched in knots and metres and converted for display. */
{
const $ = id => document.getElementById(id);
const DIRS = ['N','NNE','NE','ENE','E','ESE','SE','SSE','S','SSW','SW','WSW','W','WNW','NW','NNW'];
const card = d => d == null ? '' : DIRS[Math.round(((d % 360) + 360) % 360 / 22.5) % 16];
const ok = v => v != null && !Number.isNaN(v);
const KN = { kn:1, mph:1.150779, kmh:1.852, ms:0.514444 };
const ULAB = { kn:'kn', mph:'mph', kmh:'km/h', ms:'m/s' };
const wu = () => (state.windUnit in KN ? state.windUnit : 'kn');
const wind = v => { if(!ok(v)) return '–'; const x = v * KN[wu()]; return wu() === 'ms' ? x.toFixed(1) : String(Math.round(x)); };
const uLab = () => ULAB[wu()];
const hLab = () => (state.tideUnit === 'ft' ? 'ft' : 'm');
const hgt = v => ok(v) ? (state.tideUnit === 'ft' ? v * 3.28084 : +v).toFixed(1) : '–';
const esc = s => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const WX = c => c == null ? '' : c === 0 ? 'Clear' : c <= 2 ? 'Partly cloudy' : c === 3 ? 'Cloudy' : c <= 48 ? 'Fog' : c <= 57 ? 'Drizzle' : c <= 67 ? 'Rain' : c <= 77 ? 'Snow' : c <= 82 ? 'Showers' : 'Storms';
const clock = (h, m) => { const ap = h < 12 ? 'am' : 'pm', hh = h % 12 || 12; return m ? `${hh}:${String(m).padStart(2,'0')} ${ap}` : `${hh} ${ap}`; };
const tstr = s => clock(+s.slice(11,13), +s.slice(14,16));
const dateOf = s => new Date(Date.UTC(+s.slice(0,4), +s.slice(5,7) - 1, +s.slice(8,10)));
const wday = s => dateOf(s).toLocaleDateString('en-AU', { weekday:'short', timeZone:'UTC' });
const dmon = s => dateOf(s).toLocaleDateString('en-AU', { day:'numeric', month:'short', timeZone:'UTC' });
const HEX = { good:'#63D4C8', fair:'#E3A94F', rough:'#E85C50' };
const WORD = { good:'Good', fair:'Fair', rough:'Rough' };

// Good = wind up to 12 kn, gusts up to 18 kn, waves up to 1.2 m. Rough = wind over 20 kn, gusts over 28 kn or waves over 2 m.
function rate(w, g, h){
  const r = []; let lvl = 'good';
  if(ok(w) && w > 20 || ok(g) && g > 28 || ok(h) && h > 2) lvl = 'rough';
  else if(ok(w) && w > 12 || ok(g) && g > 18 || ok(h) && h > 1.2) lvl = 'fair';
  if(ok(w) && w > 12) r.push(`wind ${wind(w)} ${uLab()}`);
  if(ok(g) && g > 18) r.push(`gusts to ${wind(g)} ${uLab()}`);
  if(ok(h) && h > 1.2) r.push(`${hgt(h)} ${hLab()} waves`);
  return { lvl, r };
}
const arrow = (deg, col) => ok(deg) ? `<svg class="g-arr" viewBox="0 0 16 16" aria-hidden="true"><g transform="rotate(${deg + 180} 8 8)"><path d="M8 1.5 12.5 13 8 10.5 3.5 13Z" fill="${col}"/></g></svg>` : '';

/* ---------- data ---------- */
const FQ = 'current=temperature_2m,wind_speed_10m,wind_gusts_10m,wind_direction_10m,weather_code&hourly=temperature_2m,wind_speed_10m,wind_gusts_10m,wind_direction_10m,weather_code,precipitation_probability&daily=weather_code,temperature_2m_max,wind_speed_10m_max,wind_gusts_10m_max,wind_direction_10m_dominant,sunrise,sunset,uv_index_max&wind_speed_unit=kn&timezone=auto&forecast_days=7&past_hours=6&forecast_hours=42';
const MQ = 'current=wave_height,swell_wave_height,swell_wave_period,swell_wave_direction,sea_surface_temperature&hourly=wave_height,swell_wave_height,swell_wave_period,swell_wave_direction,sea_level_height_msl&daily=wave_height_max,swell_wave_height_max,swell_wave_period_max&timezone=auto&forecast_days=7&past_hours=6&forecast_hours=42&cell_selection=sea';
const CACHE_KEY = 'surge:glance';
const G = { d:null, req:0 };

async function get(url){
  const ac = new AbortController(), t = setTimeout(() => ac.abort(), 12000);
  try{ const r = await fetch(url, { signal: ac.signal }); if(!r.ok) throw new Error('HTTP ' + r.status); return await r.json(); }
  finally{ clearTimeout(t); }
}
const keyOf = L => `${(+L.lat).toFixed(3)},${(+L.lon).toFixed(3)}`;

async function load(){
  const L = state.location; if(!L) return;
  const req = ++G.req, key = keyOf(L);
  if(!G.d || G.d.key !== key){ G.d = null; $('gRating').textContent = '…'; $('gRating').style.color = ''; $('gWhy').textContent = 'Getting the latest forecast…'; }
  note('');
  try{
    const ll = `latitude=${L.lat}&longitude=${L.lon}`;
    const [f, m] = await Promise.all([get(`https://api.open-meteo.com/v1/forecast?${ll}&${FQ}`), get(`https://marine-api.open-meteo.com/v1/marine?${ll}&${MQ}`)]);
    if(req !== G.req) return;
    if(!f || !f.hourly || !f.current || !f.daily || !m || !m.hourly || !m.current || !m.daily) throw new Error('Unexpected data');
    const d = { key, at: Date.now(), f, m };
    try{ localStorage.setItem(CACHE_KEY, JSON.stringify(d)); }catch(e){}
    render(d, 'live');
  }catch(e){
    if(req !== G.req) return;
    let c = null; try{ c = JSON.parse(localStorage.getItem(CACHE_KEY)); }catch(_){}
    if(c && c.key === key && c.f && c.m){
      render(c, 'saved');
      note(`Couldn't reach the forecast just now, so this shows the one from ${new Date(c.at).toLocaleString('en-AU', { weekday:'short', hour:'numeric', minute:'2-digit' })}.`);
    }else if(!G.d){
      $('gRating').textContent = '–'; $('gWhy').textContent = 'No data yet.';
      note("Couldn't load the forecast right now. Check your connection and tap Refresh.");
    }
  }
}
function note(t){ const n = $('gNote'); n.textContent = t; n.hidden = !t; }

/* ---------- render ---------- */
function render(d, mode){
  G.d = d; G.mode = mode;
  const { f, m } = d, fh = f.hourly, mh = m.hourly, fc = f.current, mc = m.current;
  const ht = fh.time, nowKey = fc.time.slice(0,13);
  let ni = ht.findIndex(t => t.slice(0,13) === nowKey); if(ni < 0) ni = 0;
  const mIdx = t => mh.time.indexOf(t);
  const wave = i => { const j = mIdx(ht[i]); return j < 0 ? null : mh.wave_height[j]; };
  const waveNow = ok(mc.wave_height) ? mc.wave_height : wave(ni);
  const r = rate(fc.wind_speed_10m, fc.wind_gusts_10m, waveNow);
  $('gRating').textContent = WORD[r.lvl]; $('gRating').style.color = HEX[r.lvl];
  $('glancePanel').dataset.lvl = r.lvl;
  const wx = `${WX(fc.weather_code)}, ${Math.round(fc.temperature_2m)}°.`;
  $('gWhy').textContent = r.lvl === 'good' ? `Light wind and small waves right now. ${wx}` : `${r.r.join(', ').replace(/^./, c => c.toUpperCase())}. ${wx}`;
  $('gWind').innerHTML = `${wind(fc.wind_speed_10m)}<small>${uLab()}</small>`; $('gWindD').textContent = ok(fc.wind_direction_10m) ? `Wind from ${card(fc.wind_direction_10m)}` : 'Wind';
  $('gGust').innerHTML = `${wind(fc.wind_gusts_10m)}<small>${uLab()}</small>`;
  $('gWave').innerHTML = `${hgt(waveNow)}<small>${hLab()}</small>`;
  $('gWaveD').textContent = ok(mc.swell_wave_period) ? `Swell ${hgt(mc.swell_wave_height)} ${hLab()} · ${Math.round(mc.swell_wave_period)} s ${card(mc.swell_wave_direction)}` : 'Waves';
  $('gSea').innerHTML = ok(mc.sea_surface_temperature) ? `${(+mc.sea_surface_temperature).toFixed(1)}<small>°C</small>` : '–';
  const today = f.daily, facts = [];
  // Where "now" falls on the hourly sea-level series, to the minute (times are the spot's local time).
  const tide = tideExtremes(mh);
  const nowX = mh.time.length ? (Date.now() + (m.utc_offset_seconds || 0) * 1000 - Date.parse(mh.time[0] + ':00Z')) / 3600e3 : -1;
  if(tide.length && nowX >= 0 && nowX <= mh.time.length - 1){
    const nx = tide.find(e => e.x > nowX);
    const todayLocal = new Date(Date.now() + (m.utc_offset_seconds || 0) * 1000).toISOString().slice(0,10);
    if(nx) facts.push(`<li>Tide <b>${nx.type === 'High' ? 'rising' : 'falling'}</b>, ${nx.type.toLowerCase()} at ${esc(nx.label)}${nx.day > todayLocal ? ' tomorrow' : ''}</li>`);
  }
  if(today.sunrise && today.sunrise[0]) facts.push(`<li>Sunrise <b>${tstr(today.sunrise[0])}</b> · sunset <b>${tstr(today.sunset[0])}</b></li>`);
  if(today.uv_index_max && ok(today.uv_index_max[0])) facts.push(`<li>UV peak <b>${Math.round(today.uv_index_max[0])}</b></li>`);
  facts.push(`<li>${bestWindow(d, ni, wave)}</li>`);
  $('gFacts').innerHTML = facts.join('');
  const L = state.location || {};
  window.surgeNow = () => `${L.name || 'Here'}: ${WORD[r.lvl]}. Wind ${wind(fc.wind_speed_10m)} ${uLab()} ${card(fc.wind_direction_10m)}, gusts ${wind(fc.wind_gusts_10m)}. Waves ${hgt(waveNow)} ${hLab()}${ok(mc.sea_surface_temperature) ? `, water ${(+mc.sea_surface_temperature).toFixed(1)}°C` : ''}.`;
  dial(fc.wind_direction_10m, mc.swell_wave_direction, r.lvl);
  strip(ni, wave);
  days();
  $('gWhen').textContent = mode === 'live' ? `Updated ${new Date(d.at).toLocaleTimeString('en-AU', { hour:'numeric', minute:'2-digit' })}` : `Saved forecast`;
}

function bestWindow(d, ni, wave){
  const fh = d.f.hourly, dl = d.f.daily;
  const light = t => { const k = dl.time.indexOf(t.slice(0,10)); return k >= 0 && t >= dl.sunrise[k].slice(0,13) && t < dl.sunset[k].slice(0,13); };
  let s = -1;
  for(let i = ni; i < fh.time.length; i++){
    const good = light(fh.time[i]) && rate(fh.wind_speed_10m[i], fh.wind_gusts_10m[i], wave(i)).lvl === 'good';
    if(good && s < 0) s = i;
    if((!good || i === fh.time.length - 1) && s >= 0){
      const e = good ? i + 1 : i;
      if(e - s >= 2){
        const t0 = fh.time[s], same = t0.slice(0,10) === fh.time[ni].slice(0,10);
        return `Best window <b>${s === ni ? 'now' : tstr(t0)}</b> to <b>${clock((+fh.time[e - 1].slice(11,13) + 1) % 24, 0)}</b>${same ? '' : ' ' + wday(t0)}`;
      }
      s = -1;
    }
  }
  return 'No calm daylight window in the next day and a half';
}

function tideExtremes(mh){
  const h = mh.sea_level_height_msl || [], ex = [];
  for(let i = 1; i < h.length - 1; i++){
    if(!ok(h[i-1]) || !ok(h[i]) || !ok(h[i+1])) continue;
    const hi = h[i] > h[i-1] && h[i] >= h[i+1], lo = h[i] < h[i-1] && h[i] <= h[i+1];
    if(!hi && !lo) continue;
    const den = h[i-1] - 2*h[i] + h[i+1], off = den ? Math.max(-.5, Math.min(.5, (h[i-1] - h[i+1]) / (2*den))) : 0;
    const base = mh.time[i], mins = Math.round(off * 60 / 5) * 5;
    let hh = +base.slice(11,13), mm = mins; if(mm < 0){ mm += 60; hh = (hh + 23) % 24; } if(mm >= 60){ mm -= 60; hh = (hh + 1) % 24; }
    ex.push({ x: i + off, type: hi ? 'High' : 'Low', label: clock(hh, mm), day: base.slice(0,10) });
  }
  return ex;
}

function dial(wd, sd, lvl){
  const c = 150, R = 118;
  const ticks = DIRS.map((d, i) => { const a = i*22.5*Math.PI/180, big = i % 4 === 0, r1 = big ? R - 16 : R - 8;
    return `<line x1="${c + Math.sin(a)*r1}" y1="${c - Math.cos(a)*r1}" x2="${c + Math.sin(a)*R}" y2="${c - Math.cos(a)*R}" stroke="#9FB8C8" stroke-width="${big ? 3 : 1.5}" opacity="${big ? .9 : .5}"/>`; }).join('');
  const lab = ['N','E','S','W'].map((t, i) => { const a = i*Math.PI/2; return `<text x="${c + Math.sin(a)*(R + 18)}" y="${c - Math.cos(a)*(R + 18) + 7}" text-anchor="middle" font-size="20" font-weight="600" fill="#EDEBDF">${t}</text>`; }).join('');
  const arm = (deg, col, len, w, dash) => ok(deg) ? `<g transform="rotate(${deg + 180} ${c} ${c})"><line x1="${c}" y1="${c + len}" x2="${c}" y2="${c - len + 20}" stroke="${col}" stroke-width="${w}" stroke-linecap="round" ${dash ? 'stroke-dasharray="2 10"' : ''}/><path d="M${c} ${c - len} l${-w*1.8} ${w*3.4} l${w*3.6} 0Z" fill="${col}"/></g>` : '';
  $('gDial').innerHTML = `<defs><radialGradient id="gSeaGrad" cx="50%" cy="40%" r="60%"><stop offset="0" stop-color="#1B4A6B"/><stop offset="1" stop-color="#0A2233"/></radialGradient></defs>
  <circle cx="${c}" cy="${c}" r="${R + 34}" fill="#0A2233"/><circle cx="${c}" cy="${c}" r="${R}" fill="url(#gSeaGrad)"/>
  <path d="M60 175c20-14 40-14 60 0s40 14 60 0 40-14 60 0" fill="none" stroke="#63D4C8" stroke-width="3" opacity=".18"/><path d="M60 200c20-14 40-14 60 0s40 14 60 0 40-14 60 0" fill="none" stroke="#63D4C8" stroke-width="3" opacity=".12"/>
  ${ticks}${lab}${arm(sd, '#E3A94F', 86, 6, true)}${arm(wd, '#63D4C8', 100, 8, false)}
  <circle cx="${c}" cy="${c}" r="9" fill="${HEX[lvl]}" stroke="#0A2233" stroke-width="3"/>`;
  $('gDial').setAttribute('aria-label', `Wind from ${card(wd) || 'unknown'}, swell from ${card(sd) || 'unknown'}`);
  $('gKWind').textContent = ok(wd) ? `from ${card(wd)}` : '–'; $('gKSwell').textContent = ok(sd) ? `from ${card(sd)}` : '–';
}

function strip(ni, wave){
  const fh = G.d.f.hourly, out = [];
  for(let i = ni; i < Math.min(ni + 24, fh.time.length); i++){
    const wv = wave(i), r = rate(fh.wind_speed_10m[i], fh.wind_gusts_10m[i], wv);
    const t = fh.time[i], lab = i === ni ? 'Now' : (t.slice(11,13) === '00' ? wday(t) : tstr(t));
    const rain = fh.precipitation_probability && ok(fh.precipitation_probability[i]) && fh.precipitation_probability[i] >= 30 ? fh.precipitation_probability[i] + '% rain' : WX(fh.weather_code[i]);
    out.push(`<div class="g-hr${i === ni ? ' now' : ''}"><div class="t">${lab}</div><div><span class="g-dot" style="background:${HEX[r.lvl]}" title="${WORD[r.lvl]}"></span></div><div class="w">${arrow(fh.wind_direction_10m[i], '#63D4C8')} ${wind(fh.wind_speed_10m[i])}</div><div class="g">gust ${wind(fh.wind_gusts_10m[i])}</div><div class="v">${hgt(wv)} ${hLab()}</div><div class="s">${esc(rain)}</div></div>`);
  }
  $('gStrip').innerHTML = out.join('');
  $('gStripUnit').textContent = `Wind and gusts in ${uLab()}, then wave height`;
}

function days(){
  const { f, m } = G.d, fd = f.daily, md = m.daily, out = [];
  const top = Math.max(30, ...fd.wind_gusts_10m_max.filter(ok));
  for(let k = 0; k < fd.time.length; k++){
    const j = md.time.indexOf(fd.time[k]);
    const wh = j < 0 ? null : md.wave_height_max[j], sh = j < 0 ? null : md.swell_wave_height_max[j], sp = j < 0 ? null : md.swell_wave_period_max[j];
    const r = rate(fd.wind_speed_10m_max[k], fd.wind_gusts_10m_max[k], wh);
    const wpct = ok(fd.wind_speed_10m_max[k]) ? Math.min(100, fd.wind_speed_10m_max[k] / top * 100) : 0;
    const gpct = ok(fd.wind_gusts_10m_max[k]) ? Math.min(100, fd.wind_gusts_10m_max[k] / top * 100) : 0;
    const hpct = ok(wh) ? Math.min(100, wh / 3 * 100) : 0;
    out.push(`<div class="g-day"><div class="dn">${k === 0 ? 'Today' : wday(fd.time[k])}<small>${dmon(fd.time[k])}</small></div>
    <div><span class="g-chip" style="background:${HEX[r.lvl]}">${WORD[r.lvl]}</span></div>
    <div class="mv">${arrow(fd.wind_direction_10m_dominant[k], '#63D4C8')} <b>${wind(fd.wind_speed_10m_max[k])}</b> ${uLab()} ${card(fd.wind_direction_10m_dominant[k])}, gusts ${wind(fd.wind_gusts_10m_max[k])}<div class="g-bar"><i style="width:${gpct}%;background:rgba(99,212,200,.35);position:absolute"></i><i style="width:${wpct}%;background:#63D4C8;position:relative"></i></div></div>
    <div class="mv"><b>${hgt(wh)}</b> ${hLab()} waves${ok(sp) ? `, swell ${hgt(sh)} ${hLab()} ${Math.round(sp)} s` : ''}<div class="g-bar"><i style="width:${hpct}%;background:#E3A94F"></i></div></div>
    <div class="wx"><b>${ok(fd.temperature_2m_max[k]) ? Math.round(fd.temperature_2m_max[k]) + '°' : ''}</b>${WX(fd.weather_code[k])}</div></div>`);
  }
  $('gDays').innerHTML = out.join('');
}

/* ---------- quick beach picks (NSW) ---------- */
const BEACHES = [
  { name:'Bondi Beach', lat:-33.891, lon:151.277 }, { name:'Manly', lat:-33.797, lon:151.288 },
  { name:'Cronulla', lat:-34.056, lon:151.155 }, { name:'Palm Beach', lat:-33.597, lon:151.326 },
  { name:'Wollongong', lat:-34.425, lon:150.905 }, { name:'Newcastle', lat:-32.928, lon:151.79 },
  { name:'Port Stephens', lat:-32.717, lon:152.15 }, { name:'Jervis Bay', lat:-35.06, lon:150.75 }
];
$('quickPicks').innerHTML = '<span class="qp-label">Quick pick</span>' + BEACHES.map((b, i) => `<button type="button" class="qp" data-qp="${i}">${esc(b.name)}</button>`).join('');
$('quickPicks').addEventListener('click', e => {
  const b = e.target.closest('[data-qp]'); if(!b) return;
  const p = BEACHES[+b.dataset.qp];
  selectLocation({ name: p.name, admin: 'New South Wales, Australia', lat: p.lat, lon: p.lon });
});

/* ---------- wiring ---------- */
const rerender = () => { if(G.d) render(G.d, G.mode); };
$('windUnitSel').addEventListener('change', rerender);
$('tideUnitSel').addEventListener('change', rerender);
window.loadGlance = load;
if(state.location) load();
}
