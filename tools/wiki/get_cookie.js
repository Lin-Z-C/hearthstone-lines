const puppeteer = require('puppeteer-core');
const fs = require('fs');
(async()=>{
  const browser = await puppeteer.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe', headless:'new', args:['--no-sandbox']});
  const page = await browser.newPage();
  await page.goto('https://wiki.ifindhs.com/index.php?title=' + encodeURIComponent('火车王里诺艾'), {waitUntil:'domcontentloaded', timeout:90000});
  await new Promise(r=>setTimeout(r,3500));
  console.log('title:', await page.title());
  const cookies = await page.cookies('https://wiki.ifindhs.com');
  fs.writeFileSync(__dirname + '/../../.tmp/wiki_cookie.txt', cookies.map(c=>c.name+'='+c.value).join('; '));
  console.log('cookies:', cookies.map(c=>c.name));
  // measure audio sizes in browser context
  const sizes = await page.evaluate(async () => {
    const urls = Array.from(document.querySelectorAll('audio')).map(a=>a.src);
    const out = [];
    for (const u of urls) {
      try { const b = await (await fetch(u)).arrayBuffer(); out.push({u: u.split('/').pop(), bytes: b.byteLength}); }
      catch(e) { out.push({u, err: String(e)}); }
    }
    // hero page sample later
    return out;
  });
  console.log(JSON.stringify(sizes));
  await browser.close();
})();
