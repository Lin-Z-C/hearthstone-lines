/* Node 回归脚本：node tools/test_search.js
   用来验证检索打分与角色名映射效果（不依赖浏览器）。 */
const path = require('path');
const root = path.join(__dirname, '..');
global.window = global;
require(path.join(root, 'docs', 'data.js'));
require(path.join(root, 'docs', 'data-py.js'));
const S = require(path.join(root, 'docs', 'app.js'));

const t0 = Date.now();
const idx = S.buildIndex(window.HS_DATA);
console.log('index built:', idx.items.length, 'lines,', idx.items.filter(x => x.a).length, 'with audio in', Date.now() - t0, 'ms');

const cases = [
  ['面对加拉克苏斯吧', '命中'],
  ['打的不错', '命中'],
  ["Lok'tar", '命中'],
  ['加拉克苏思', '命中'],
  ['我带来了生命', '命中'],
  ['末日降临', '命中'],
  ['火球术', '命中'],
  ['我是火车王', '命中'],
  ['迅雷不及掩耳', '未找到'],
  ['完全不存在的一句话哈哈', '未找到']
];

for (const [q, expect] of cases) {
  const t = process.hrtime.bigint();
  const res = S.query(idx, q);
  const ms = Number(process.hrtime.bigint() - t) / 1e6;
  const top = res.hits.length ? res.hits[0].s : 0;
  const tier = top >= S.HIT_THRESHOLD ? '命中' : top >= S.MAYBE_THRESHOLD ? '疑似' : '未找到';
  const flag = tier === expect ? 'OK ' : 'BAD';
  console.log(`${flag} [${tier}] ${q} (${ms.toFixed(0)}ms, ${res.hits.length} hits)`);
  res.hits.slice(0, 3).forEach(h => {
    const it = idx.items[h.i];
    console.log('    ', Math.round(h.s * 100) + '%', '|', it.t.replace(/\n/g, ' ').slice(0, 26), '|', it.n, '|', it.k, '|', it.a ? '▶' + it.a.slice(0, 34) : '(无音频)');
  });
}

// 角色 / 卡牌名检索：精确名字应直接展开该角色的全部台词（含仅音效条目）
for (const q of ['哈斯·石酒', '调酒师鲍勃', '烈火飞鱼', '鱼人招潮者', '雷诺·杰克逊']) {
  const r = S.query(idx, q);
  const top = r.roles[0];
  const ok = top && top.n === q && top.ex && top.c > 0 && top.items.length >= top.c;
  console.log(`${ok ? 'OK ' : 'BAD'} [名字] ${q} → ${top ? top.n + '（' + top.c + ' 条，' + top.items.filter(i => !idx.items[i].t).length + ' 条仅音效）' : '无'}`);
}
