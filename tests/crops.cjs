// Viewport-sized crops down a page, for reviewing layout at real size. Usage: node tests/crops.cjs <out> <url> <width> <scheme> <count>
const { chromium } = require('playwright');
(async () => {
  const [out, url, width = '1280', scheme = 'light', count = '4'] = process.argv.slice(2);
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: +width, height: 900 }, colorScheme: scheme });
  await p.goto(url, { waitUntil: 'networkidle' }); await p.waitForTimeout(1500);
  for (let i = 0; i < +count; i++) {
    await p.evaluate(y => window.scrollTo(0, y), i * 880); await p.waitForTimeout(300);
    await p.screenshot({ path: `${out}/crop_${width}_${scheme}_${i}.png` });
  }
  await b.close();
})();
