/* 림버스 컴퍼니 인게임 편성 코드 (룰렛·플래너 공용)

   코드 구조: base64 → gzip 풀기 → base64 → 70바이트(560비트)
   = 수감자 12명 × 46비트 + 끝 8비트(0). 수감자 순서는 이상 → 그레고르(게임 편성 화면 순서).
   수감자 한 명(46비트): [빈 비트 1][인격 7][편성 순서 4][ZAYIN 7][TETH 7][HE 7][WAW 7][ALEPH 6]
   - 인격·E.G.O 번호는 그 수감자 안에서의 출시 순서(게임 id 1SSNN / 2SSNN의 NN). LCB 수감자 = 1, 기본 ZAYIN = 1
   - 편성 순서 1~7은 출전, 8~12는 예비. 0이면 E.G.O 칸은 비어 있음
   번호는 data/identity_skills.json 과 data/ego.json 의 "no"에 있습니다(scripts/sync_deck_data.py가 채움). */
(function(global){
  const SINNER_IDS = ['yisang','faust','donquixote','ryoshu','meursault','honglu',
                      'heathcliff','ishmael','rodion','sinclair','outis','gregor'];
  const TIERS = ['zayin','teth','he','waw','aleph'];
  const WIDTHS = [1, 7, 4, 7, 7, 7, 7, 6];   // 빈 비트, 인격, 순서, ZAYIN, TETH, HE, WAW, ALEPH
  const TAIL_BITS = 8;
  // 게임이 직접 만든 코드와 같은 gzip 머리(수정 시각 0, OS 255)
  const GZIP_HEAD = [0x1f, 0x8b, 0x08, 0x00, 0, 0, 0, 0, 0x00, 0xff];

  const key = s=>String(s||'').toLowerCase().replace(/[^0-9a-z가-힣]/g, '');
  const bare = t=>{ const m = String(t||'').match(/\|\s*(.+)$/); return (m ? m[1] : String(t||'')).trim(); };

  let dataPromise = null;
  function loadData(){
    const get = p=>fetch(p, {cache:'no-cache'}).then(r=>r.ok ? r.json() : {}).catch(()=>({}));
    dataPromise = dataPromise || Promise.all([get('data/identity_skills.json'), get('data/ego.json')])
      .then(([ids, egos])=>({ids: ids || {}, egos: egos || {}}));
    return dataPromise;
  }

  const toB64 = u8=>{ let s = ''; u8.forEach(b=>{ s += String.fromCharCode(b); }); return btoa(s); };
  const fromB64 = s=>Uint8Array.from(atob(s), c=>c.charCodeAt(0));
  async function through(u8, stream){
    return new Uint8Array(await new Response(new Blob([u8]).stream().pipeThrough(stream)).arrayBuffer());
  }

  function identityNo(data, sid, text){
    const k = key(bare(text));
    if(!k) return {no: 1};
    for(const [ko, e] of Object.entries(data.ids[sid] || {})){
      if(e && e.no && (key(ko) === k || key(e.en) === k)) return {no: e.no};
    }
    return {no: 1, unknown: true};
  }
  function egoNo(data, sid, tier, name){
    const n = String(name||'').trim(), k = key(n);
    if(!k) return {no: tier === 'zayin' ? 1 : 0};
    const e = (data.egos[sid] || []).find(x=>x && x.no && x.tier === tier && (x.name === n || key(x.name) === k || key(x.en) === k));
    return e ? {no: e.no} : {no: tier === 'zayin' ? 1 : 0, unknown: true};
  }

  /* deck: {party:{sid:{identity, ego:{zayin..aleph}}}, order:[sid, …]}
     반환: {code, unknown:[모르는 이름…]} — 번호를 모르는 인격은 LCB 수감자, E.G.O는 기본/빈 칸으로 넣습니다.
     순서를 정하지 않은 수감자는 정한 수감자 뒤에 기본 순서대로 붙입니다(게임은 12명 모두 순서가 있어야 함). */
  async function encode(deck){
    const data = await loadData();
    const party = (deck && deck.party) || {};
    const given = ((deck && deck.order) || []).filter((id,i,a)=>SINNER_IDS.includes(id) && a.indexOf(id) === i);
    const order = given.concat(SINNER_IDS.filter(id=>!given.includes(id)));
    const unknown = [];
    let bits = '';
    SINNER_IDS.forEach(sid=>{
      const row = party[sid] || {};
      const id = identityNo(data, sid, row.identity);
      if(id.unknown) unknown.push(bare(row.identity));
      const vals = [0, id.no, order.indexOf(sid) + 1];
      TIERS.forEach(t=>{
        const e = egoNo(data, sid, t, (row.ego || {})[t]);
        if(e.unknown) unknown.push(String(row.ego[t]).trim());
        vals.push(e.no);
      });
      vals.forEach((v,i)=>{ bits += Math.min(v, 2 ** WIDTHS[i] - 1).toString(2).padStart(WIDTHS[i], '0'); });
    });
    bits += '0'.repeat(TAIL_BITS);
    const raw = new Uint8Array(bits.length / 8);
    for(let i = 0; i < raw.length; i++) raw[i] = parseInt(bits.slice(i * 8, i * 8 + 8), 2);
    const inner = new TextEncoder().encode(toB64(raw));
    const gz = await through(inner, new CompressionStream('gzip'));
    GZIP_HEAD.forEach((b,i)=>{ gz[i] = b; });
    return {code: toB64(gz), unknown};
  }

  function isGameCode(text){ return /^H4sI/.test(String(text||'').trim()); }

  /* 반환: {party:{sid:{identity(한국어 인격명), ego:{…}}}, order:[sid…], unknown:[번호를 모르는 항목 설명…]} */
  async function decode(text){
    const data = await loadData();
    let gz;
    try{ gz = fromB64(String(text||'').replace(/\s+/g, '')); }catch(e){ throw new Error('base64'); }
    if(gz[0] !== 0x1f || gz[1] !== 0x8b) throw new Error('gzip');
    const inner = new TextDecoder().decode(await through(gz, new DecompressionStream('gzip')));
    const raw = fromB64(inner.trim());
    const per = WIDTHS.reduce((a,b)=>a + b, 0);
    if(raw.length * 8 < per * SINNER_IDS.length) throw new Error('length');
    let bits = '';
    raw.forEach(b=>{ bits += b.toString(2).padStart(8, '0'); });
    const party = {}, slots = [], unknown = [];
    SINNER_IDS.forEach((sid, si)=>{
      let p = si * per;
      const vals = WIDTHS.map(w=>{ const v = parseInt(bits.slice(p, p + w), 2); p += w; return v; });
      const idEntry = Object.entries(data.ids[sid] || {}).find(([, e])=>e && e.no === vals[1]);
      if(vals[1] && !idEntry) unknown.push(`${sid} 인격 ${vals[1]}번`);
      const ego = {};
      TIERS.forEach((t, ti)=>{
        const n = vals[3 + ti];
        if(!n) return;
        const e = (data.egos[sid] || []).find(x=>x && x.no === n);
        if(e) ego[t] = e.name; else unknown.push(`${sid} ${t.toUpperCase()} ${n}번`);
      });
      party[sid] = {identity: idEntry ? idEntry[0] : '', ego};
      if(vals[2]) slots.push([vals[2], sid]);
    });
    const order = slots.sort((a,b)=>a[0] - b[0]).map(x=>x[1]);
    return {party, order, unknown};
  }

  global.DeckCode = {encode, decode, isGameCode, loadData, SINNER_IDS};
})(window);
