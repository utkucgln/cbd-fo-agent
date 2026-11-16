// Usage: node html-to-pdf.js <input.html> <output.pdf> [--scale 0.75] [--figure-width 88%] [--landscape] [--playwright <dir containing node_modules/playwright>]
const path = require('path');

function option(name, fallback) {
  const index = process.argv.indexOf(name);
  return index > -1 ? process.argv[index + 1] : fallback;
}

function loadPlaywright() {
  const candidates = [option('--playwright'), process.env.PLAYWRIGHT_DIR, process.cwd()].filter(Boolean);
  for (const directory of candidates) {
    try { return require(require.resolve('playwright', { paths: [path.resolve(directory)] })); } catch { /* try next */ }
  }
  try { return require('playwright'); } catch { /* fall through */ }
  console.error('Playwright not found. Run "npm i playwright" in a temp folder and pass --playwright <that folder>.');
  process.exit(2);
}

(async () => {
  const [input, output] = process.argv.slice(2, 4);
  if (!input || !output) { console.error('Usage: node html-to-pdf.js <input.html> <output.pdf>'); process.exit(2); }
  const { chromium } = loadPlaywright();
  const html = path.resolve(input);
  const pdf = path.resolve(output);
  // Installed Edge avoids a browser download; fall back to bundled Chromium.
  const browser = await chromium.launch({ channel: 'msedge' }).catch(() => chromium.launch());
  const page = await browser.newPage({ viewport: { width: 1060, height: 1400 } });
  await page.goto('file:///' + html.replace(/\\/g, '/'), { waitUntil: 'networkidle' });
  await page.emulateMedia({ media: 'screen' });
  // PDF-only layout rules; the HTML file is not modified.
  await page.addStyleTag({ content: `
    html { scroll-behavior: auto; }
    nav.toc { position: static; box-shadow: none; }
    figure, .guard, .svc, .callout, tr, h2, h3, .res, .residency, .decisions li { break-inside: avoid; }
    h2, h3 { break-after: avoid; }
    section.card { box-shadow: none; }
    figure .canvas svg { width: ${option('--figure-width', '88%')}; min-width: 0; margin: 0 auto; }
  ` });
  await page.evaluate(() => Promise.all(Array.from(document.images)
    .map(image => image.complete ? null : new Promise(resolve => { image.onload = image.onerror = resolve; }))));
  const title = (await page.title()).replace(/[<>&]/g, '');
  await page.pdf({
    path: pdf, format: 'A4', landscape: process.argv.includes('--landscape'), printBackground: true,
    scale: Number(option('--scale', '0.75')),
    margin: { top: '10mm', bottom: '12mm', left: '8mm', right: '8mm' },
    displayHeaderFooter: true,
    headerTemplate: '<span></span>',
    footerTemplate: `<div style="font-size:8px;color:#605E5C;width:100%;text-align:center;font-family:Segoe UI,sans-serif;">${title} · page <span class="pageNumber"></span> of <span class="totalPages"></span></div>`,
  });
  await browser.close();
  console.log('saved', pdf);
})().catch(error => { console.error(error); process.exit(1); });
