// Аватарка каналов poker_io: tools/stream-avatar.html → assets/stream-avatar-<v>.png.
//
//   node tools/stream-avatar.mjs            # все варианты: caster, cohost, io
//   node tools/stream-avatar.mjs caster     # один
import { createRequire } from 'module';
import path from 'path';
import { fileURLToPath } from 'url';

const require = createRequire('/home/onlyalonery/payme-mcp/');
const { chromium } = require('playwright');

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const variants = process.argv.slice(2).length ? process.argv.slice(2) : ['caster', 'cohost', 'io'];

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 800, height: 800 } });
for (const v of variants) {
  await page.goto(`file://${root}/tools/stream-avatar.html?v=${v}`);
  await page.waitForSelector('body[data-ready]');
  const out = `${root}/assets/stream-avatar-${v}.png`;
  await page.locator('#art').screenshot({ path: out });
  console.log(out);
}
await browser.close();
