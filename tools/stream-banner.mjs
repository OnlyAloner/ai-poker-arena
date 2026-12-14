// Баннер канала poker_io на Kick: tools/stream-banner.html → assets/stream-banner-kick.png.
// Кадр 1280×700 (минимум Kick), снимаем с плотностью ×2 → 2560×1400; Kick берёт до 4 МБ.
//
//   node tools/stream-banner.mjs
import { createRequire } from 'module';
import path from 'path';
import { fileURLToPath } from 'url';

const require = createRequire('/home/onlyalonery/payme-mcp/');
const { chromium } = require('playwright');

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1280, height: 700 }, deviceScaleFactor: 2 });
await page.goto(`file://${root}/tools/stream-banner.html`);
await page.waitForSelector('body[data-ready]');
const out = `${root}/assets/stream-banner-kick.png`;
await page.locator('#art').screenshot({ path: out });
console.log(out);
await browser.close();
