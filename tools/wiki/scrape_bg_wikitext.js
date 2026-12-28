const puppeteer = require('puppeteer-core');
const fs = require('fs');
const path = require('path');
const sleep = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  const titles = JSON.parse(fs.readFileSync(path.join(__dirname, '../../.tmp/bg_titles.json'), 'utf8'));
  const OUT = path.join(__dirname, '../../.tmp/wiki_bg_raw.jsonl');
  const done = new Set();
  if (fs.existsSync(OUT)) for (const line of fs.readFileSync(OUT, 'utf8').split('\n')) { if (!line.trim()) continue; try { done.add(JSON.parse(line).title); } catch (e) {} }
  const todo = titles.filter(t => !done.has(t));
  console.log('total', titles.length, 'done', done.size, 'todo', todo.length);
  if (!todo.length) return;
  const browser = await puppeteer.launch({ executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: 'new', args: ['--no-sandbox'] });
  const page = await browser.newPage();
  await page.goto('https://wiki.ifindhs.com/index.php?title=' + encodeURIComponent('飞蛇'), { waitUntil: 'domcontentloaded', timeout: 90000 });
  await sleep(2500);
  async function apiGet(url) {
    for (let attempt = 0; attempt < 5; attempt++) {
      const txt = await page.evaluate(async u => (await fetch(u)).text(), url).catch(e => 'ERR ' + e);
      if (txt && txt.trim().startsWith('{')) { try { return JSON.parse(txt); } catch (e) {} }
      console.log('non-json retry', attempt, (txt || '').slice(0, 60).replace(/\n/g, ' '));
      await sleep(4000 + attempt * 4000);
    }
    return null;
  }
  const out = fs.createWriteStream(OUT, { flags: 'a' });
  let ok = 0, fail = 0;
  for (let i = 0; i < todo.length; i += 50) {
    const batch = todo.slice(i, i + 50);
    const url = '/api.php?action=query&prop=revisions&rvprop=content&rvslots=main&titles=' + encodeURIComponent(batch.join('|')) + '&format=json&formatversion=2&redirects=1';
    const j = await apiGet(url);
    if (!j || !j.query) { fail += batch.length; console.log('batch fail', i); await sleep(3000); continue; }
    for (const p of j.query.pages) {
      if (p.missing) { out.write(JSON.stringify({ title: p.title, missing: true }) + '\n'); continue; }
      const content = p.revisions && p.revisions[0] && p.revisions[0].slots && p.revisions[0].slots.main ? p.revisions[0].slots.main.content : '';
      out.write(JSON.stringify({ title: p.title, content }) + '\n');
      ok++;
    }
    if ((i / 50) % 15 === 0) console.log('progress', Math.min(i + 50, todo.length), '/', todo.length, 'ok', ok, 'fail', fail);
    await sleep(1000);
  }
  out.end();
  console.log('DONE ok', ok, 'fail', fail);
  await browser.close();
})();
