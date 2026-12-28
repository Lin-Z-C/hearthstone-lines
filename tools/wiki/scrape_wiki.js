/* 抓取炉石传说中文维基（wiki.ifindhs.com）卡牌页 wikitext → data_src/wiki_raw.jsonl
 *
 * 维基有 Anubis 反爬（需浏览器通过 JS 挑战后才能取数据），所以用真实 Chrome 打开页面后再在页面内 fetch API。
 * 依赖：Node + puppeteer-core（npm i puppeteer-core）+ 本机 Chrome
 * 用法：node tools/wiki/scrape_wiki.js        （可中断，重跑会跳过已抓页面）
 */
const puppeteer = require('puppeteer-core');
const fs = require('fs');
const path = require('path');

const ROOT = path.resolve(__dirname, '..', '..');
const TITLES_FILE = path.join(ROOT, '.tmp', 'wiki_titles.json');
const RAW_FILE = path.join(ROOT, 'data_src', 'wiki_raw.jsonl');
const CHROME = process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const CATS = ['随从', '法术', '英雄', '武器', '地标', '任务'];
const sleep = ms => new Promise(r => setTimeout(r, ms));

(async () => {
  fs.mkdirSync(path.dirname(RAW_FILE), { recursive: true });
  const browser = await puppeteer.launch({ executablePath: CHROME, headless: 'new', args: ['--no-sandbox'] });
  const page = await browser.newPage();
  await page.goto('https://wiki.ifindhs.com/index.php?title=' + encodeURIComponent('火车王里诺艾'), { waitUntil: 'domcontentloaded', timeout: 90000 });
  await sleep(3000);

  async function apiGet(url) {
    for (let attempt = 0; attempt < 5; attempt++) {
      const txt = await page.evaluate(async u => (await fetch(u)).text(), url).catch(e => 'ERR ' + e);
      if (txt && txt.trim().startsWith('{')) { try { return JSON.parse(txt); } catch (e) {} }
      console.log('non-json, retry', 4 + attempt * 4, 's |', (txt || '').slice(0, 70).replace(/\n/g, ' '));
      await sleep(4000 + attempt * 4000);
    }
    return null;
  }

  // 1) 分类成员 → 页面标题
  let titles;
  if (fs.existsSync(TITLES_FILE)) {
    titles = JSON.parse(fs.readFileSync(TITLES_FILE, 'utf8'));
  } else {
    const set = new Set();
    for (const c of CATS) {
      let cont = null;
      for (let i = 0; i < 40; i++) {
        const url = '/api.php?action=query&list=categorymembers&cmtitle=' + encodeURIComponent('分类:' + c) +
          '&cmnamespace=0&cmlimit=500&format=json&formatversion=2' + (cont ? '&cmcontinue=' + encodeURIComponent(cont) : '');
        const j = await apiGet(url);
        if (!j) break;
        ((j.query && j.query.categorymembers) || []).forEach(m => set.add(m.title));
        if (!j.continue || !j.continue.cmcontinue) break;
        cont = j.continue.cmcontinue;
        await sleep(1100);
      }
      console.log('category', c, '-> total unique', set.size);
    }
    titles = [...set];
    fs.writeFileSync(TITLES_FILE, JSON.stringify(titles));
  }

  // 2) 批量取 wikitext（每批 50 个标题）
  const done = new Set();
  if (fs.existsSync(RAW_FILE)) {
    for (const line of fs.readFileSync(RAW_FILE, 'utf8').split('\n')) {
      if (!line.trim()) continue;
      try { done.add(JSON.parse(line).title); } catch (e) {}
    }
  }
  const todo = titles.filter(t => !done.has(t));
  console.log('total', titles.length, 'done', done.size, 'todo', todo.length);
  const out = fs.createWriteStream(RAW_FILE, { flags: 'a' });
  let ok = 0, fail = 0, batchNo = 0;
  for (let i = 0; i < todo.length; i += 50) {
    const batch = todo.slice(i, i + 50);
    const url = '/api.php?action=query&prop=revisions&rvprop=content&rvslots=main&titles=' +
      encodeURIComponent(batch.join('|')) + '&format=json&formatversion=2&redirects=1';
    const j = await apiGet(url);
    if (!j || !j.query) { fail += batch.length; await sleep(3000); continue; }
    for (const p of j.query.pages) {
      if (p.missing) { out.write(JSON.stringify({ title: p.title, missing: true }) + '\n'); continue; }
      const content = p.revisions && p.revisions[0] && p.revisions[0].slots && p.revisions[0].slots.main ? p.revisions[0].slots.main.content : '';
      out.write(JSON.stringify({ title: p.title, content }) + '\n');
      ok++;
    }
    batchNo++;
    if (batchNo % 15 === 0) console.log('progress', Math.min(i + 50, todo.length), '/', todo.length, 'ok', ok, 'fail', fail);
    await sleep(1100);
  }
  out.end();
  console.log('DONE ok', ok, 'fail', fail);
  await browser.close();
})();
