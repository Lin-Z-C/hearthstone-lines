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

  /* 通用打分：n=查询长度，L=目标长度，hit/nq=命中比例，contained=查询是否整体出现 */
  function composeScore(n, L, hits, total, contained) {
    if (!n || !L) return 0;
    if (n === 1) return contained ? 0.55 * Math.min(1, Math.sqrt(1.25 / L)) : 0;
    if (contained) return 1 / (1 + 0.15 * Math.max(0, L - n) / n); // 整体出现，目标越长略微降权
    var lf = Math.min(1, Math.sqrt(1.25 * n / L));
    return (hits / total) * lf * 0.95;
  }

  /* 把所有归一化台词拼成一个长字符串，用原生 String.indexOf 直接定位候选行。
     这比逐条扫描 5.9 万条快两个数量级，又不需要在浏览器里预先构建庞大的倒排表
     （旧方案建索引会卡主线程 ~0.7s、占 ~100MB 内存）。 */
  function buildIndex(data) {
    var src = data.lines, pyMap = (data.meta && data.meta.py) || {};
    var pyArr = global.HS_PY || null; // 拼音文件（data-py.js）到货后才有；没到时只做字面匹配
    var n = src.length;
    var items = new Array(n);
    var litParts = new Array(n), pyParts = new Array(n);
    var litOffsets = new Uint32Array(n + 1), pyOffsets = new Uint32Array(n + 1);
    var lpos = 0, ppos = 0;
    for (var i = 0; i < n; i++) {
      var r = src[i];
      var p = (pyArr && pyArr[i]) || r[5] || '';
      var pp = ' ' + p + ' ';
      var m = normalize(r[0]);
      items[i] = {
        t: r[0], n: r[1], k: r[2], g: r[3], s: r[4], a: r[6] || '',
        p: p, pp: pp, pl: p ? p.split(' ').length : 0, m: m
      };
      litParts[i] = m; litOffsets[i] = lpos; lpos += m.length + 1;
      pyParts[i] = pp; pyOffsets[i] = ppos; ppos += pp.length + 1;
    }
    litOffsets[n] = lpos;
    pyOffsets[n] = ppos;

    // 角色 / 卡牌名索引：搜名字时把该名字下的全部台词（含无文本的吼叫音）都列出来
    var nameMap = new Map();
    for (var q = 0; q < n; q++) {
      var nm = src[q][1];
      if (!nm || !CJK_RE.test(nm)) continue;
      var nk = normalize(nm);
      if (nk.length < 2) continue;
      var rec = nameMap.get(nk);
      if (!rec) nameMap.set(nk, rec = { n: nm, k: nk, items: [] });
      rec.items.push(q);
    }
    var names = [];
    nameMap.forEach(function (v) {
      var sy = toSyllables(v.k, pyMap);
      v.py = sy.join(' ');
      v.pl = sy.length;
      names.push(v);
    });

    return {
      items: items, pyMap: pyMap, meta: data.meta || {},
      litBlob: litParts.join('\u0001') + '\u0001',
      pyBlob: pyParts.join('\u0002') + '\u0002',
      litOffsets: litOffsets, pyOffsets: pyOffsets,
      names: names,
      cntL: new Uint16Array(n), cntP: new Uint16Array(n),
      best: new Float64Array(n), seen: new Int32Array(n), seenId: 0,
      hasPy: !!(pyArr && pyArr.length)
    };
  }

  /* 字符位置 → 行号（偏移表单调递增，二分即可） */
  function lineAt(off, pos, n) {
    var lo = 0, hi = n - 1;
    while (lo < hi) {
      var mid = (lo + hi + 1) >> 1;
      if (off[mid] <= pos) lo = mid; else hi = mid - 1;
    }
    return lo;
  }

  /* 在拼串里找出 pattern 出现的所有行（每行只回调一次，跳过同一行内的重复出现） */
  function scanPattern(idx, blob, off, pat, cb) {
    var n = idx.items.length, seen = idx.seen;
    var sid = ++idx.seenId;
    var pos = blob.indexOf(pat);
    while (pos !== -1) {
      var li = lineAt(off, pos, n);
      if (seen[li] !== sid) {
        seen[li] = sid;
        cb(li);
      }
      if (li + 1 >= n) break;
      pos = blob.indexOf(pat, off[li + 1]);
    }
  }

  /* 按「角色 / 卡牌名」匹配：查询本身是名字、名字包含查询、查询包含名字、或同音拼音
     （比如搜「雷诺」「雷诺·杰克逊」「鱼人招潮者」或打错字）。 */
  function findRoles(idx, qn, syl) {
    if (qn.length < 2 || !idx.names || !idx.names.length) return [];
    var joined = (syl && syl.length) ? syl.join(' ') : '';
    var qp = joined ? (' ' + joined + ' ') : '';
    var out = [];
    for (var x = 0; x < idx.names.length; x++) {
      var nm = idx.names[x], k = nm.k, s = 0, trust = 0;
      if (k === qn) { s = 1; trust = 3; }
      else if (qn.indexOf(k) !== -1) { s = 0.97; trust = 2; }
      else if (k.indexOf(qn) !== -1) { s = 0.88 + 0.07 * (qn.length / k.length); trust = 2; }
      else if (qp && nm.py) {
        var np = ' ' + nm.py + ' ';
        if (np === qp) { s = 0.96; trust = 1; }
        else if (np.indexOf(qp) !== -1) { s = 0.86 + 0.07 * (syl.length / nm.pl); trust = 1; }
        else if (qp.indexOf(np) !== -1) { s = 0.92; trust = 1; }
      }
      if (s > 0) {
        // 计数时去重：同一句简繁/版本重复的趣闻只算一条，吼叫音按各自音频算
        var seen = {}, cnt = 0;
        for (var y = 0; y < nm.items.length; y++) {
          var itx = idx.items[nm.items[y]];
          var ky = itx.t ? ('t|' + itx.k + '|' + itx.m) : ('a|' + itx.a);
          if (seen[ky]) continue;
          seen[ky] = 1; cnt++;
        }
        out.push({ n: nm.n, k: k, c: cnt, items: nm.items, s: s, ex: trust === 3 });
      }
    }
    out.sort(function (a, b) {
      return b.s - a.s || a.k.length - b.k.length || b.c - a.c || (a.k < b.k ? -1 : a.k > b.k ? 1 : 0);
    });
    return out;
  }

  function query(idx, raw) {
    var qn = normalize(raw);
    if (!qn) return { qn: '', hits: [], roles: [] };
    var items = idx.items;
    var syl = toSyllables(qn, idx.pyMap);
    var cntL = idx.cntL, cntP = idx.cntP, best = idx.best;
    var touchedL = [], touchedP = [], touchedAll = [];

    function addScore(i, s) {
      if (s >= MIN_SHOW && s > best[i]) {
        if (best[i] === 0) touchedAll.push(i);
        best[i] = s;
      }
    }

    /* ---- 字面通道 ---- */
    if (qn.length === 1) {
      scanPattern(idx, idx.litBlob, idx.litOffsets, qn, function (li) {
        addScore(li, composeScore(1, items[li].m.length, 0, 1, true));
      });
    } else {
      var qbg = bigrams(qn), totalL = qbg.length;
      var agg = new Map();
      for (var a = 0; a < qbg.length; a++) agg.set(qbg[a], (agg.get(qbg[a]) || 0) + 1);
      agg.forEach(function (w, bg) {
        scanPattern(idx, idx.litBlob, idx.litOffsets, bg, function (li) {
          if (cntL[li] === 0) touchedL.push(li);
          cntL[li] += w;
        });
      });
      for (var x = 0; x < touchedL.length; x++) {
        var i = touchedL[x], it = items[i], L = it.m.length, s;
        if (cntL[i] === totalL && it.m.indexOf(qn) !== -1) {
          s = composeScore(qn.length, L, 0, totalL, true);
        } else {
          s = composeScore(qn.length, L, cntL[i], totalL, false);
        }
        cntL[i] = 0;
        addScore(i, s);
      }
    }

    /* ---- 拼音通道 ---- */
    if (syl.length) {
      var joined = syl.join(' ');
      if (syl.length === 1) {
        scanPattern(idx, idx.pyBlob, idx.pyOffsets, ' ' + joined + ' ', function (li) {
          var pl = items[li].pl;
          if (pl) addScore(li, composeScore(1, pl, 0, 1, true) * 0.97);
        });
      } else {
        var totalP = syl.length - 1, sylBg = [];
        for (var b = 0; b < totalP; b++) sylBg.push(syl[b] + ' ' + syl[b + 1]);
        var aggP = new Map();
        for (var c = 0; c < sylBg.length; c++) aggP.set(sylBg[c], (aggP.get(sylBg[c]) || 0) + 1);
        aggP.forEach(function (w, bg) {
          scanPattern(idx, idx.pyBlob, idx.pyOffsets, ' ' + bg + ' ', function (li) {
            if (cntP[li] === 0) touchedP.push(li);
            cntP[li] += w;
          });
        });
        for (var y = 0; y < touchedP.length; y++) {
          var j = touchedP[y], jt = items[j], pl2 = jt.pl, ps;
          if (!pl2) { cntP[j] = 0; continue; }
          if (cntP[j] === totalP && jt.pp.indexOf(' ' + joined + ' ') !== -1) {
            ps = composeScore(syl.length, pl2, 0, totalP, true);
          } else {
            ps = composeScore(syl.length, pl2, cntP[j], totalP, false);
          }
          cntP[j] = 0;
          addScore(j, ps * 0.97);
        }
      }
    }

    var out = [];
    for (var z = 0; z < touchedAll.length; z++) {
      var ii = touchedAll[z];
      out.push({ i: ii, s: best[ii], m: items[ii].m.length });
      best[ii] = 0;
    }
    out.sort(function (p1, p2) { return p2.s - p1.s || p1.m - p2.m || p1.i - p2.i; });
    return { qn: qn, hits: out.slice(0, 8), roles: findRoles(idx, qn, syl) };
  }

  var api = {
    normalize: normalize,
    toSyllables: toSyllables,
    buildIndex: buildIndex,
    findRoles: findRoles,
    query: query,
    HIT_THRESHOLD: HIT_THRESHOLD,
    MAYBE_THRESHOLD: MAYBE_THRESHOLD
  };

  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  global.HSSearch = api;

  if (typeof document === 'undefined') return;

  /* ================= UI ================= */
  var EXAMPLES = ['面对加拉克苏斯吧', '让火焰净化一切', '打得不错', '拉格纳罗斯', '我是火车王', 'Lok\'tar', '哈斯·石酒'];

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
    var meta = data.meta || {};

    var $q = document.getElementById('q');
    var $clear = document.getElementById('clear');
    var $hint = document.getElementById('hint');
    var $loading = document.getElementById('loading');
    var $pynote = document.getElementById('pynote');
    var $verdict = document.getElementById('verdict');
    var $verdictText = document.getElementById('verdictText');
    var $list = document.getElementById('list');
    var $examples = document.getElementById('examples');
    var $roles = document.getElementById('roles');
    var $stats = document.getElementById('stats');

    if ($loading) $loading.hidden = true;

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

    var ROLE_LINES_FIRST = 12;

    /* 角色卡块里的台词按类型排序：登场 → 攻击 → 死亡 → 闲聊，卡牌趣闻放最后 */
    var KIND_ORDER = ['游戏开始', '选择英雄', '开场白', '问候', '登场', '选中', '招揽随从', '招募', '升级酒馆', '冻结', '出售', '三连', '攻击', '英雄技能', '战斗开始', '进入战斗', '战斗胜利', '战斗失利', '战斗返回酒馆', '淘汰', '第八名', '吃鸡', '胜利', '失败', '称赞', '感谢', '抱歉', '威胁', '失误', '惊叹', '认输', '闲聊', '回应', '表情'];
    function kindRank(k) {
      if (!k) return 70;
      if (k === '卡牌趣闻') return 99;
      if (k === '其他' || k === '杂项') return 90;
      for (var x = 0; x < KIND_ORDER.length; x++) if (k.indexOf(KIND_ORDER[x]) === 0) return x;
      return 60;
    }

    function makePlay(it) {
      var btn = el('button', 'play');
      btn.type = 'button';
      btn.title = '播放语音';
      btn.setAttribute('aria-label', '播放语音');
      btn.innerHTML = ICON_PLAY + ICON_PAUSE;
      btn.addEventListener('click', function () { togglePlay(btn, it); });
      return btn;
    }

    function roleRow(it) {
      var li = el('li', 'rline');
      if (it.k) li.appendChild(el('span', 'rkind', it.k));
      li.appendChild(el('span', 'rtext' + (it.t ? '' : ' note'), it.t || '（仅音效）'));
      if (it.a) li.appendChild(makePlay(it));
      return li;
    }

    function buildRoleCard(role, shown) {
      var card = el('div', 'role-card');
      var head = el('div', 'role-head');
      head.appendChild(el('span', 'role-name', role.n));
      head.appendChild(el('span', 'role-sub', '共 ' + role.c + ' 条台词'));
      card.appendChild(head);
      var ul = el('ul', 'role-lines');
      card.appendChild(ul);
      var order = role.items.slice().sort(function (a, b) {
        var r = kindRank(idx.items[a].k) - kindRank(idx.items[b].k);
        return r || (a - b);
      });
      var rows = [], seenT = {};
      for (var oi = 0; oi < order.length; oi++) {
        var cand = idx.items[order[oi]];
        if (cand.t) {
          var tk = cand.k + '|' + cand.m;
          if (seenT[tk]) continue;
          seenT[tk] = 1;
        }
        rows.push(cand);
      }
      var rendered = 0;
      function append(count) {
        var end = Math.min(rows.length, rendered + count);
        for (var x = rendered; x < end; x++) {
          shown.push(rows[x]);
          ul.appendChild(roleRow(rows[x]));
        }
        rendered = end;
      }
      append(ROLE_LINES_FIRST);
      if (rows.length > rendered) {
        var more = el('button', 'role-more', '展开全部 ' + rows.length + ' 条');
        more.type = 'button';
        more.addEventListener('click', function () {
          append(order.length);
          if (more.parentNode) more.parentNode.removeChild(more);
        });
        card.appendChild(more);
      }
      return card;
    }

    /* 搜到角色 / 卡牌名时：名字完全对得上的直接展开它的台词；其余名字做成可点的标签 */
    function renderRoles(roles, shown) {
      if (!$roles) return;
      $roles.textContent = '';
      if (!roles.length) { $roles.hidden = true; return; }
      $roles.hidden = false;
      var main = [], rest = [];
      for (var x = 0; x < roles.length; x++) (roles[x].s >= 0.95 ? main : rest).push(roles[x]);
      if (main.length > 3) { rest = main.slice(3).concat(rest); main = main.slice(0, 3); }
      var chips = main.length ? rest : roles;
      $roles.appendChild(el('div', 'roles-head', main.length ? '角色 / 卡牌' : '按角色 / 卡牌名匹配到以下台词（点名字查看对应角色）'));
      if (chips.length) {
        var box = el('div', 'role-chips');
        if (main.length) box.appendChild(el('span', 'role-chiplabel', '其它相关：'));
        var cap = main.length ? 16 : 24;
        chips.slice(0, cap).forEach(function (r) {
          var b = el('button', 'chip role-chip', r.n + '（' + r.c + '）');
          b.type = 'button';
          b.addEventListener('click', function () {
            $q.value = r.n;
            run();
            $q.focus();
          });
          box.appendChild(b);
        });
        if (chips.length > cap) box.appendChild(el('span', 'role-chiplabel', '等 ' + chips.length + ' 个'));
        $roles.appendChild(box);
      }
      main.forEach(function (r) { $roles.appendChild(buildRoleCard(r, shown)); });
    }

    function render() {
      var res = query(idx, $q.value);
      $list.textContent = '';
      $clear.hidden = !$q.value;
      if ($pynote) $pynote.hidden = !res.qn || idx.hasPy;

      if (!res.qn) {
        $hint.hidden = false;
        $verdict.hidden = true;
        if ($roles) $roles.hidden = true;
        return;
      }
      $hint.hidden = true;
      $verdict.hidden = false;
      $verdict.className = 'verdict';

      var shown = [];
      var roles = res.roles || [];
      renderRoles(roles, shown);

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
        verdictText = roles.length
          ? '台词文本没有完全吻合的；上面按名字匹配到角色 / 卡牌，下面是文字接近的台词'
          : '没找到完全吻合的，以下是疑似台词（按相似度排序）';
        showN = hits.length;
      } else if (roles.length) {
        // 台词文本没找到，但名字对上了：角色卡块已经是答案，不再显示「未找到」
        verdictText = '';
        showN = 0;
      } else {
        tier = 'none';
        verdictText = hits.length ? '未找到匹配的台词 —— 下面是库里最接近的几条，仅供参考' : '未找到匹配的台词';
        showN = Math.min(hits.length, 3);
      }

      if (showN === 0 && roles.length) {
        // 仅按名字匹配：角色卡块（#roles）已说明结果，隐藏台词区的 verdict
        $verdict.hidden = true;
        prefetchAudio(shown);
        return;
      }
      $verdict.hidden = false;
      $verdict.classList.add(tier);
      $verdictText.textContent = verdictText;

      if (!hits.length) {
        var empty = el('div', 'empty', '换个说法试试：只打记得的那几个字，或者只打你念得出来的音；也可以直接输入角色或卡牌的名字，查看它的全部台词。');
        $list.appendChild(empty);
        prefetchAudio(shown);
        return;
      }

      for (var j = 0; j < showN; j++) {
        var h = hits[j];
        var it = idx.items[h.i];
        shown.push(it);
        var li = el('li', 'item ' + (h.s >= HIT_THRESHOLD ? 'hit' : h.s >= MAYBE_THRESHOLD ? 'maybe' : 'low'));

        var score = el('div', 'score');
        score.appendChild(document.createTextNode(String(Math.round(h.s * 100))));
        score.appendChild(el('small', null, '%'));
        li.appendChild(score);

        var body = el('div', 'body');
        var lineRow = el('div', 'line-row');
        lineRow.appendChild(el('p', 'line', it.t));
        if (it.a) lineRow.appendChild(makePlay(it));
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
      prefetchAudio(shown);
    }

    /* ---------- 音频播放（同一时间只播一条；音频打包在 audio/pack-NN.bin，用 HTTP Range 按需取）---------- */
    var audioEl = new Audio();
    audioEl.preload = 'none';
    var curBtn = null, curToken = 0;
    var audioCache = {}; // "包:偏移:长度" → Promise<blobURL>

    /* 语音分片来源：先试国内更快的 GitHub 镜像，失败 / 超时 / 返回内容不对就回退到同源（GitHub Pages）。
       只想用同源时，把数组前两项删掉即可。 */
    var AUDIO_BASES = [
      'https://gh-proxy.com/https://raw.githubusercontent.com/Lin-Z-C/hearthstone-lines/main/docs/',
      'https://ghfast.top/https://raw.githubusercontent.com/Lin-Z-C/hearthstone-lines/main/docs/',
      ''
    ];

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

    function fetchSlice(url, start, len) {
      var ctrl = (typeof AbortController === 'function') ? new AbortController() : null;
      var opt = { headers: { Range: 'bytes=' + start + '-' + (start + len - 1) } };
      if (ctrl) opt.signal = ctrl.signal;
      var timer = setTimeout(function () { try { if (ctrl) ctrl.abort(); } catch (e) {} }, 6000);
      return fetch(url, opt).then(function (r) {
        if (r.status !== 206) throw new Error('http ' + r.status);
        return r.arrayBuffer();
      }).then(function (buf) {
        clearTimeout(timer);
        if (buf.byteLength !== len) throw new Error('bad length');
        return buf;
      }, function (e) { clearTimeout(timer); throw e; });
    }

    function loadAudio(loc) {
      if (audioCache[loc]) return audioCache[loc];
      var parts = String(loc).split(':');
      var pack = ('0' + parts[0]).slice(-2), start = +parts[1], len = +parts[2];
      var i = 0;
      function attempt() {
        if (i >= AUDIO_BASES.length) return Promise.reject(new Error('audio failed'));
        var base = AUDIO_BASES[i++];
        return fetchSlice(base + 'audio/pack-' + pack + '.bin', start, len).catch(attempt);
      }
      var p = attempt().then(function (buf) {
        return URL.createObjectURL(new Blob([buf], { type: 'audio/mpeg' }));
      });
      p.catch(function () { if (audioCache[loc] === p) delete audioCache[loc]; });
      audioCache[loc] = p;
      return p;
    }

    /* 结果出来后把前几条的语音提前取回来（每条只有十几 KB），点 ▶ 基本就是秒播 */
    var prefetchTimer = null;
    function prefetchAudio(items) {
      clearTimeout(prefetchTimer);
      prefetchTimer = setTimeout(function () {
        var n = 0;
        for (var k = 0; k < items.length && n < 3; k++) {
          var a = items[k].a;
          if (!a || audioCache[a]) continue;
          n++;
          loadAudio(a).catch(function () {});
        }
      }, 350);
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
      loadAudio(it.a).then(function (u) {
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

    var composing = false;
    function schedule() {
      clearTimeout(timer);
      timer = setTimeout(run, 30);
    }
    $q.addEventListener('compositionstart', function () { composing = true; });
    $q.addEventListener('compositionend', function () { composing = false; schedule(); });
    $q.addEventListener('input', function () {
      $clear.hidden = !$q.value;
      if (!composing) schedule();
    });
    $q.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && !composing) { $q.value = ''; run(); }
    });
    $clear.addEventListener('click', function () {
      $q.value = '';
      run();
      $q.focus();
    });

    // 拼音文件（data-py.js）到货后重建索引并重跑当前查询
    global.__HS_ON_PY = function () {
      idx = buildIndex(data);
      if ($pynote) $pynote.hidden = true;
      render();
    };
    if (!idx.hasPy && typeof global.__HS_PY_LOAD === 'function') global.__HS_PY_LOAD();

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
