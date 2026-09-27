// Renders pages at desktop (light) and phone (dark) sizes and reports console errors and horizontal overflow.
// Usage: node tests/screens.cjs <out-dir> <base-url> <route>...
const { chromium } = require('playwright');
(async () => {
  const [out, base, ...routes] = process.argv.slice(2);
  const browser = await chromium.launch();
  for (const [w, hgt, scheme] of [[1280, 900, 'light'], [390, 844, 'dark']]) {
    const page = await browser.newPage({ viewport: { width: w, height: hgt }, colorScheme: scheme });
    const errors = [];
    page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
    page.on('pageerror', e => errors.push(String(e)));
    for (const r of routes) {
      await page.goto(base + r, { waitUntil: 'networkidle' });
      await page.waitForTimeout(1200);
      const name = `${out}/${r.replace(/[^a-z0-9]+/gi, '_') || 'home'}_${w}.png`;
      await page.screenshot({ path: name, fullPage: true });
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
      console.log(name, overflow ? 'HORIZONTAL-OVERFLOW' : 'ok', errors.splice(0).join(' | ').slice(0, 300));
    }
  }
  await browser.close();
})();
