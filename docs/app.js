/* 炉石台词查询 —— 纯前端：归一化 + 字面/拼音双通道模糊匹配 + 分档展示 */
(function (global) {
  'use strict';

  var CJK_RE = /[\u4e00-\u9fff]/;
  var HIT_THRESHOLD = 0.78;   // 很可能就是这句
  var MAYBE_THRESHOLD = 0.42; // 疑似
  var MIN_SHOW = 0.30;        // 低于这个分不进入候选

  function normalize(s) {
    return String(s == null ? '' : s).toLowerCase().replace(/[^a-z0-9\u4e00-\u9fff]/g, '');
  }

  /* 查询串 → 拼音音节数组；英文/数字连续段算一个音节 */
  function toSyllables(qn, pyMap) {
    var out = [], buf = '';
    for (var i = 0; i < qn.length; i++) {
      var ch = qn.charAt(i);
      if (CJK_RE.test(ch)) {
        if (buf) { out.push(buf); buf = ''; }
        var v = pyMap[ch];
        if (v) out.push(v);
      } else {
        buf += ch;
      }
    }
    if (buf) out.push(buf);
    return out;
  }

  function bigrams(s) {
    var arr = [];
    for (var i = 0; i < s.length - 1; i++) arr.push(s.slice(i, i + 2));
    return arr;
  }

  /* 通用打分：n=查询长度，L=目标长度，hit/nq=命中比例，contain=查询是否整体出现 */
  function composeScore(n, L, hits, total, contained) {
    if (!n || !L) return 0;
    if (n === 1) return contained ? 0.55 * Math.min(1, Math.sqrt(1.25 / L)) : 0;
    if (contained) return 1 / (1 + 0.15 * Math.max(0, L - n) / n); // 整体出现，目标越长略微降权
    var lf = Math.min(1, Math.sqrt(1.25 * n / L));
    return (hits / total) * lf * 0.95;
  }

  /* 字面字段打分（T 为归一化后的台词） */
  function fieldScore(q, qb, T) {
    if (T.indexOf(q) !== -1) return composeScore(q.length, T.length, 0, 1, true);
    if (q.length === 1) return 0;
    var hit = 0;
    for (var i = 0; i < qb.length; i++) if (T.indexOf(qb[i]) !== -1) hit++;
    return composeScore(q.length, T.length, hit, qb.length, false);
  }

  /* 拼音字段打分（按音节 bigram，避免字母级 bigram 的误命中） */
  function pinyinScore(syl, sylBg, it) {
    var n = syl.length, L = it.pl;
    if (!n || !L) return 0;
    var joined = syl.join(' ');
    if (it.pp.indexOf(' ' + joined + ' ') !== -1) return composeScore(n, L, 0, 1, true);
    if (n === 1) return 0;
    var hit = 0;
    for (var i = 0; i < sylBg.length; i++) if (it.pp.indexOf(' ' + sylBg[i] + ' ') !== -1) hit++;
    return composeScore(n, L, hit, sylBg.length, false);
  }

  function buildIndex(data) {
    var src = data.lines, pyMap = (data.meta && data.meta.py) || {};
    var items = new Array(src.length);
    for (var i = 0; i < src.length; i++) {
      var r = src[i];
      var p = r[5] || '';
      items[i] = {
        t: r[0], n: r[1], k: r[2], g: r[3], s: r[4], a: r[6] || '',
        p: p, pp: ' ' + p + ' ', pl: p ? p.split(' ').length : 0,
        m: normalize(r[0])
      };
    }
    return { items: items, pyMap: pyMap, meta: data.meta || {}, postings: null };
  }

  /* 倒排索引：字面 2-gram → 条目号；拼音音节 2-gram → 条目号。
     异步分块构建，构建完成前 query 自动走全量扫描的旧路径。 */
  function buildPostings(idx, sync) {
    var items = idx.items, n = items.length;
    var litMap = new Map(), pyBgMap = new Map();
    var done = 0, CHUNK = 4000;

    function run() {
      var end = Math.min(done + CHUNK, n);
      for (var i = done; i < end; i++) {
        var m = items[i].m;
        for (var j = 0; j < m.length - 1; j++) {
          var bg = m.slice(j, j + 2);
          var a = litMap.get(bg);
          if (!a) { a = []; litMap.set(bg, a); }
          if (a[a.length - 1] !== i) a.push(i);
        }
        var p = items[i].p;
        if (p) {
          var syl = p.split(' ');
          for (var k = 0; k < syl.length - 1; k++) {
            var sb = syl[k] + ' ' + syl[k + 1];
            var b = pyBgMap.get(sb);
            if (!b) { b = []; pyBgMap.set(sb, b); }
            if (b[b.length - 1] !== i) b.push(i);
          }
        }
      }
      done = end;
      if (done < n) {
        if (sync) run(); else setTimeout(run, 0);
      } else {
        idx.postings = {
          litMap: litMap, pyBgMap: pyBgMap,
          cntL: new Uint16Array(n), cntP: new Uint16Array(n), best: new Float64Array(n)
        };
      }
    }
    run();
  }

  function schedulePostings(idx) {
    if (typeof setTimeout !== 'function' || idx.postings || idx._building) return;
    idx._building = true;
    var start = function () {
      idx._building = false;
      if (!idx.postings) buildPostings(idx, false);
    };
    if (typeof requestIdleCallback === 'function') {
      requestIdleCallback(start, { timeout: 900 });
    } else {
      setTimeout(start, 80);
    }
  }

  /* 旧的全量扫描：用于倒排索引尚未构建完成时 */
  function querySlow(idx, raw) {
    var qn = normalize(raw);
    if (!qn) return { qn: '', hits: [] };
    var syl = toSyllables(qn, idx.pyMap);
    var sylBg = [];
    for (var k = 0; k < syl.length - 1; k++) sylBg.push(syl[k] + ' ' + syl[k + 1]);
    var qbg = bigrams(qn);
    var joined = syl.join(' ');
    var items = idx.items, out = [];
    for (var i = 0; i < items.length; i++) {
      var it = items[i];
      var a = fieldScore(qn, qbg, it.m);
      var b = 0;
      if (syl.length) {
        if (it.pp.indexOf(' ' + joined + ' ') !== -1) {
          b = composeScore(syl.length, it.pl, 0, 1, true);
        } else if (syl.length > 1 && it.pl) {
          var hit = 0;
          for (var h = 0; h < sylBg.length; h++) if (it.pp.indexOf(' ' + sylBg[h] + ' ') !== -1) hit++;
          b = composeScore(syl.length, it.pl, hit, sylBg.length, false);
        }
        b *= 0.97;
      }
      var s = a > b ? a : b;
      if (s >= MIN_SHOW) out.push({ i: i, s: s, m: it.m.length });
    }
    out.sort(function (x, y) { return y.s - x.s || x.m - y.m || x.i - y.i; });
    return { qn: qn, hits: out.slice(0, 8) };
  }

  /* 走倒排索引的查询 */
  function queryFast(idx, raw) {
    var qn = normalize(raw);
    if (!qn) return { qn: '', hits: [] };
    var items = idx.items, n = items.length;
    var syl = toSyllables(qn, idx.pyMap);

    // 单字（或单音节拼音）无法用 2-gram 倒排，退回扫描
    if (qn.length === 1 || syl.length === 1) return querySlow(idx, raw);

    var P = idx.postings;
    var cntL = P.cntL, cntP = P.cntP, best = P.best;
    var touchedL = [], touchedP = [], touchedAll = [];

    // 字面 2-gram 聚合（查询里重复的 bigram 记权重）
    var qbg = bigrams(qn), totalL = qbg.length;
    var agg = new Map();
    for (var a = 0; a < qbg.length; a++) agg.set(qbg[a], (agg.get(qbg[a]) || 0) + 1);
    agg.forEach(function (w, bg) {
      var post = P.litMap.get(bg);
      if (!post) return;
      for (var k = 0; k < post.length; k++) {
        var i = post[k];
        if (cntL[i] === 0) touchedL.push(i);
        cntL[i] += w;
      }
    });

    // 拼音音节 2-gram
    var sylBg = [], totalP = syl.length - 1;
    for (var b = 0; b < totalP; b++) sylBg.push(syl[b] + ' ' + syl[b + 1]);
    var aggP = new Map();
    for (var c = 0; c < sylBg.length; c++) aggP.set(sylBg[c], (aggP.get(sylBg[c]) || 0) + 1);
    aggP.forEach(function (w, bg) {
      var post = P.pyBgMap.get(bg);
      if (!post) return;
      for (var k = 0; k < post.length; k++) {
        var i = post[k];
        if (cntP[i] === 0) touchedP.push(i);
        cntP[i] += w;
      }
    });

    var joined = syl.join(' ');
    for (var x = 0; x < touchedL.length; x++) {
      var i = touchedL[x], it = items[i], L = it.m.length, s;
      if (cntL[i] === totalL && it.m.indexOf(qn) !== -1) {
        s = composeScore(qn.length, L, 0, totalL, true);
      } else {
        s = composeScore(qn.length, L, cntL[i], totalL, false);
      }
      if (s >= MIN_SHOW) { best[i] = s; touchedAll.push(i); }
    }
    for (var y = 0; y < touchedP.length; y++) {
      var j = touchedP[y], jt = items[j], pl = jt.pl;
      if (!pl) continue;
      var ps;
      if (cntP[j] === totalP && jt.pp.indexOf(' ' + joined + ' ') !== -1) {
        ps = composeScore(syl.length, pl, 0, totalP, true);
      } else {
        ps = composeScore(syl.length, pl, cntP[j], totalP, false);
      }
      ps *= 0.97;
      if (ps >= MIN_SHOW && ps > best[j]) {
        if (best[j] === 0) touchedAll.push(j);
        best[j] = ps;
      }
    }

    var out = [];
    for (var z = 0; z < touchedAll.length; z++) {
      var ii = touchedAll[z];
      out.push({ i: ii, s: best[ii], m: items[ii].m.length });
      best[ii] = 0;
    }
    for (var r1 = 0; r1 < touchedL.length; r1++) cntL[touchedL[r1]] = 0;
    for (var r2 = 0; r2 < touchedP.length; r2++) cntP[touchedP[r2]] = 0;
    out.sort(function (p1, p2) { return p2.s - p1.s || p1.m - p2.m || p1.i - p2.i; });
    return { qn: qn, hits: out.slice(0, 8) };
  }

  function query(idx, raw) {
    return idx.postings ? queryFast(idx, raw) : querySlow(idx, raw);
  }

  var api = {
    normalize: normalize,
    toSyllables: toSyllables,
    buildIndex: buildIndex,
    buildPostings: buildPostings,
    schedulePostings: schedulePostings,
    query: query,
    HIT_THRESHOLD: HIT_THRESHOLD,
    MAYBE_THRESHOLD: MAYBE_THRESHOLD
  };

  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  global.HSSearch = api;

  if (typeof document === 'undefined') return;

  /* ================= UI ================= */
  var EXAMPLES = ['面对加拉克苏斯吧', '让火焰净化一切', '打得不错', '拉格纳罗斯', '我是火车王', 'Lok\'tar'];

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  var ICON_PLAY = '<svg class="ic-play" viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M8 5v14l11-7z"/></svg>';
  var ICON_PAUSE = '<svg class="ic-pause" viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M6 5h4v14H6zM14 5h4v14h-4z"/></svg>';

  function initUI() {
    var data = global.HS_DATA;
    if (!data) return;
    var idx = buildIndex(data);
    schedulePostings(idx);
    var meta = data.meta || {};

    var $q = document.getElementById('q');
    var $clear = document.getElementById('clear');
    var $hint = document.getElementById('hint');
    var $verdict = document.getElementById('verdict');
    var $verdictText = document.getElementById('verdictText');
    var $list = document.getElementById('list');
    var $examples = document.getElementById('examples');
    var $stats = document.getElementById('stats');

    if ($stats) {
      var audioNote = meta.audioLines ? (' · ' + meta.audioLines.toLocaleString() + ' 条带语音') : '';
      $stats.textContent = '已收录 ' + (meta.total || data.lines.length).toLocaleString() +
        ' 条台词' + audioNote + ' · 英雄皮肤 / 表情 / 冒险首领 / 随从 / 卡牌趣闻 / 教程 · 数据生成于 ' + (meta.builtAt || '');
    }

    EXAMPLES.forEach(function (ex) {
      var b = el('button', 'chip', ex);
      b.type = 'button';
      b.addEventListener('click', function () {
        $q.value = ex;
        run();
        $q.focus();
      });
      $examples.appendChild(b);
    });

    function render(prevRaw) {
      var res = query(idx, $q.value);
      $list.textContent = '';
      $clear.hidden = !$q.value;

      if (!res.qn) {
        $hint.hidden = false;
        $verdict.hidden = true;
        return;
      }
      $hint.hidden = true;
      $verdict.hidden = false;
      $verdict.className = 'verdict';

      var hits = res.hits;
      var top = hits.length ? hits[0].s : 0;
      var tier, verdictText, showN;

      if (top >= HIT_THRESHOLD) {
        tier = 'hit';
        verdictText = '很可能就是这句（相似度 ' + Math.round(top * 100) + '%）';
        // 命中时只展示还算靠谱的候选（至少保留第一条）
        var strong = 0;
        for (var k = 0; k < hits.length; k++) if (hits[k].s >= MAYBE_THRESHOLD) strong++;
        showN = Math.max(1, Math.min(strong, 6));
      } else if (top >= MAYBE_THRESHOLD) {
        tier = 'maybe';
        verdictText = '没找到完全吻合的，以下是疑似台词（按相似度排序）';
        showN = hits.length;
      } else {
        tier = 'none';
        verdictText = hits.length ? '未找到匹配的台词 —— 下面是库里最接近的几条，仅供参考' : '未找到匹配的台词';
        showN = Math.min(hits.length, 3);
      }
      $verdict.classList.add(tier);
      $verdictText.textContent = verdictText;

      if (!hits.length) {
        var empty = el('div', 'empty', '换个说法试试：只打记得的那几个字，或者只打你念得出来的音。');
        $list.appendChild(empty);
        return;
      }

      for (var j = 0; j < showN; j++) {
        var h = hits[j];
        var it = idx.items[h.i];
        var li = el('li', 'item ' + (h.s >= HIT_THRESHOLD ? 'hit' : h.s >= MAYBE_THRESHOLD ? 'maybe' : 'low'));

        var score = el('div', 'score');
        score.appendChild(document.createTextNode(String(Math.round(h.s * 100))));
        score.appendChild(el('small', null, '%'));
        li.appendChild(score);

        var body = el('div', 'body');
        var lineRow = el('div', 'line-row');
        lineRow.appendChild(el('p', 'line', it.t));
        if (it.a) {
          var playBtn = el('button', 'play');
          playBtn.type = 'button';
          playBtn.title = '播放语音';
          playBtn.setAttribute('aria-label', '播放语音');
          playBtn.innerHTML = ICON_PLAY + ICON_PAUSE;
          (function (b, item) {
            b.addEventListener('click', function () { togglePlay(b, item); });
          })(playBtn, it);
          lineRow.appendChild(playBtn);
        }
        body.appendChild(lineRow);

        var metaRow = el('div', 'meta');
        var who = el('span', 'who' + (it.n ? '' : ' unknown'), it.n || '未知角色');
        metaRow.appendChild(who);
        if (it.k) metaRow.appendChild(el('span', 'kind', it.k));
        metaRow.appendChild(el('span', 'src', (meta.srcLabels && meta.srcLabels[it.s]) || ''));
        metaRow.appendChild(el('span', 'tag', it.g));
        body.appendChild(metaRow);

        li.appendChild(body);
        $list.appendChild(li);
      }
    }

    /* ---------- 音频播放（同一时间只播一条；音频打包在 audio/pack-NN.bin，用 HTTP Range 按需取）---------- */
    var audioEl = new Audio();
    audioEl.preload = 'none';
    var curBtn = null, curToken = 0, audioUrlCache = {};

    function resetBtn() {
      if (curBtn) {
        curBtn.classList.remove('playing', 'loading');
        curBtn.setAttribute('aria-label', '播放语音');
        curBtn.title = '播放语音';
        curBtn = null;
      }
    }
    audioEl.addEventListener('ended', resetBtn);
    audioEl.addEventListener('error', function () {
      if (curBtn) {
        curBtn.classList.remove('playing', 'loading');
        curBtn.classList.add('failed');
        curBtn.title = '语音加载失败';
        curBtn = null;
      }
    });

    var audioIdxLoading = null;
    function ensureAudioIndex() {
      if (global.HS_AUDIO) return Promise.resolve(global.HS_AUDIO);
      if (audioIdxLoading) return audioIdxLoading;
      if (location.protocol === 'file:') return Promise.reject(new Error('audio unavailable on file://'));
      audioIdxLoading = new Promise(function (resolve, reject) {
        var sc = document.createElement('script');
        sc.src = 'audio/packidx.js';
        sc.onload = function () { if (global.HS_AUDIO) resolve(global.HS_AUDIO); else reject(new Error('bad audio idx')); };
        sc.onerror = function () { audioIdxLoading = null; reject(new Error('audio idx load failed')); };
        document.head.appendChild(sc);
      });
      return audioIdxLoading;
    }

    function fetchAudioUrl(id) {
      if (audioUrlCache[id]) return Promise.resolve(audioUrlCache[id]);
      return ensureAudioIndex().then(function () {
        return fetchAudioUrlReady(id);
      });
    }

    function fetchAudioUrlReady(id) {
      var meta = (global.HS_AUDIO || {})[id];
      if (!meta) return Promise.reject(new Error('no audio meta'));
      var url = 'audio/pack-' + ('0' + meta[0]).slice(-2) + '.bin';
      var start = meta[1], len = meta[2];
      return fetch(url, { headers: { Range: 'bytes=' + start + '-' + (start + len - 1) } }).then(function (r) {
        if (r.status === 206) return r.arrayBuffer();
        if (r.ok) return r.arrayBuffer().then(function (b) { return b.slice(start, start + len); });
        throw new Error('http ' + r.status);
      }).then(function (buf) {
        var u = URL.createObjectURL(new Blob([buf], { type: 'audio/mpeg' }));
        audioUrlCache[id] = u;
        return u;
      });
    }

    function togglePlay(btn, it) {
      // 再点同一条正在播的：暂停
      if (curBtn === btn && !audioEl.paused) {
        audioEl.pause();
        btn.classList.remove('playing');
        btn.setAttribute('aria-label', '播放语音');
        btn.title = '播放语音';
        return;
      }
      // 同一条暂停后继续
      if (curBtn === btn && audioEl.src) {
        btn.classList.add('playing');
        btn.setAttribute('aria-label', '暂停语音');
        btn.title = '暂停语音';
        audioEl.play().catch(function () {});
        return;
      }
      if (curBtn && curBtn !== btn) { audioEl.pause(); resetBtn(); }
      curBtn = btn;
      btn.classList.remove('failed');
      btn.classList.add('loading', 'playing');
      btn.setAttribute('aria-label', '暂停语音');
      btn.title = '暂停语音';
      var token = ++curToken;
      fetchAudioUrl(it.a).then(function (u) {
        if (token !== curToken || !curBtn) return;
        audioEl.src = u;
        return audioEl.play();
      }).then(function () {
        if (token === curToken) btn.classList.remove('loading');
      }).catch(function () {
        if (token !== curToken) return;
        btn.classList.remove('loading', 'playing');
        btn.classList.add('failed');
        btn.title = location.protocol === 'file:' ? '本地双击模式无法加载音频，请用线上链接或本地服务器' : '语音加载失败';
        curBtn = null;
      });
    }

    var timer = null;
    function run() {
      render();
      syncUrl();
    }

    function syncUrl() {
      try {
        if (location.protocol === 'file:') return;
        var v = $q.value.trim();
        var url = v ? ('?q=' + encodeURIComponent(v)) : location.pathname;
        history.replaceState(null, '', url);
      } catch (e) { /* ignore */ }
    }

    $q.addEventListener('input', function () {
      clearTimeout(timer);
      $clear.hidden = !$q.value;
      timer = setTimeout(run, 80);
    });
    $q.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') { $q.value = ''; run(); }
    });
    $clear.addEventListener('click', function () {
      $q.value = '';
      run();
      $q.focus();
    });

    // 预填 ?q= 参数
    var m = /[?&]q=([^&]*)/.exec(location.search);
    if (m) {
      try { $q.value = decodeURIComponent(m[1].replace(/\+/g, ' ')); } catch (e) { $q.value = m[1]; }
    }
    render();
  }

  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', initUI);
    } else {
      initUI();
    }
  }
})(typeof window !== 'undefined' ? window : globalThis);
