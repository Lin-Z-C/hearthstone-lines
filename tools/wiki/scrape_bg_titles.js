const puppeteer = require('puppeteer-core');
const fs = require('fs');
const sleep = ms => new Promise(r => setTimeout(r, ms));
async function apiGet(page, url) {
  for (let i = 0; i < 5; i++) {
    const txt = await page.evaluate(async u => (await fetch(u)).text(), url).catch(e => 'ERR ' + e);
    if (txt && txt.trim().startsWith('{')) { try { return JSON.parse(txt); } catch (e) {} }
    await sleep(3000 + i * 2000);
  }
  return null;
}
(async () => {
  const browser = await puppeteer.launch({ executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: 'new', args: ['--no-sandbox'] });
  const page = await browser.newPage();
  await page.goto('https://wiki.ifindhs.com/index.php?title=' + encodeURIComponent('飞蛇'), { waitUntil: 'domcontentloaded', timeout: 90000 });
  await sleep(3000);
  const titles = new Set(); let cont = null; let pages = 0;
  for (let i = 0; i < 30; i++) {
    const u = '/api.php?action=query&list=allpages&apprefix=' + encodeURIComponent('酒馆战棋/') + '&apnamespace=0&aplimit=500&format=json&formatversion=2' + (cont ? '&apcontinue=' + encodeURIComponent(cont) : '');
    const j = await apiGet(page, u);
    if (!j || !j.query) { console.log('fail at', i, JSON.stringify(j).slice(0,120)); break; }
    for (const p of j.query.allpages) titles.add(p.title);
    pages++;
    if (!j.continue || !j.continue.apcontinue) break;
    cont = j.continue.apcontinue;
    await sleep(1100);
  }
  console.log('pages fetched', pages, '| titles', titles.size);
  fs.writeFileSync(require('path').join(__dirname, '../../.tmp/bg_titles.json'), JSON.stringify([...titles]));
  console.log('sample:', [...titles].slice(0, 10));
  await browser.close();
})();
