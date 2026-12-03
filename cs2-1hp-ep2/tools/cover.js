// Рендер обложек: node cover.js <outdir>
const { chromium } = require('playwright'); const path = require('path'); const fs = require('fs');
(async () => {
  const out = process.argv[2]; fs.mkdirSync(out, { recursive: true });
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1080, height: 1920 } });
  p.on('pageerror', e => console.error('ERR', e.message));
  await p.goto('file://' + path.resolve(__dirname, '../cover.html') + '?render');
  await p.evaluate(() => document.fonts.ready);
  for (const v of ['A', 'B']) {
    const d = await p.evaluate(v => { renderCover(v); return document.getElementById('c').toDataURL('image/png'); }, v);
    fs.writeFileSync(path.join(out, `cover_${v}.png`), Buffer.from(d.split(',')[1], 'base64'));
  }
  await b.close();
})();
