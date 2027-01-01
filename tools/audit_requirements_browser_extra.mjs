import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import fs from 'node:fs';
const require = createRequire(new URL('../preparation/dashboard/web/package.json', import.meta.url));
const { chromium } = require('playwright-core');
const browser = await chromium.launch({ channel: 'msedge', headless: true });
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
page.setDefaultTimeout(15000);
const out = new URL('../delivery/requirements-audit/', import.meta.url);
const results = [];
async function check(name, fn) {
  try { const detail = await fn(); results.push({ name, status: 'passed', detail }); console.log('PASS', name); }
  catch (e) { results.push({ name, status: 'failed', error: String(e) }); console.log('FAIL', name, String(e)); }
}
const base = 'http://127.0.0.1:8197';
try {
  await check('URL focus street slot grid applies and detail opens', async () => {
    await page.goto(base + '/?focus=普陀区&street=桃浦镇&slot=72&grid=92_131');
    await page.locator('.detail .link').waitFor();
    const detail = await page.locator('.detail').innerText();
    assert.ok(detail.includes('92_131') && detail.includes('桃浦镇'));
    assert.equal(await page.locator('[data-map]').getAttribute('data-count'), '5000');
    return { url: page.url(), detail };
  });
  await check('P1 mini module omitted fields recorded', async () => {
    await page.goto(base);
    await page.locator('.forecast .scores').waitFor();
    const live = await page.locator('.realtime').innerText();
    const forecast = await page.locator('.forecast').innerText();
    return { live, forecast, four_cards: await page.locator('.forecast .windows button').count(),
      note: 'Inventory only. This check records available content and does not assert task compliance.' };
  });
  await check('chat q parameter and at least three shortcuts', async () => {
    const r = page.waitForResponse(r => r.url().includes('/ask') && r.request().method() === 'POST');
    await page.goto(base + '/chat?q=' + encodeURIComponent('2026-09-07 全市日充电量'));
    const payload = await (await r).json();
    assert.equal(payload.status, 'ok');
    await page.getByRole('button', { name: '发送', exact: true }).waitFor();
    const chips = await page.locator('button[aria-label^="填入"]').count();
    assert.ok(chips >= 3);
    return { chips, answer: payload.answer };
  });
  await check('twelve actual UI turns, SQL, favorite, refresh and location link', async () => {
    const questions = ['其中杨浦区呢', '其中长海路街道呢', '换成浦东新区呢', '换成杨浦区呢',
      '换成徐汇区呢', '换成闵行区呢', '换成普陀区呢', '换成宝山区呢', '换成静安区呢',
      '换成虹口区呢', '换成长宁区呢'];
    for (const q of questions) {
      await page.getByRole('button', { name: '发送', exact: true }).isEnabled();
      await page.getByRole('textbox', { name: '输入问题', exact: true }).fill(q);
      const r = page.waitForResponse(r => r.url().includes('/ask') && r.request().method() === 'POST');
      await page.getByRole('button', { name: '发送', exact: true }).click();
      const payload = await (await r).json();
      assert.equal(payload.status, 'ok', JSON.stringify(payload));
      await page.waitForFunction(() => JSON.parse(localStorage.cpwHistory || '[]').every(t => !t.pending));
    }
    await page.getByRole('button', { name: '收藏', exact: true }).click();
    await page.waitForFunction(() => JSON.parse(localStorage.cpwHistory || '[]').some(t => t.star));
    const before = await page.evaluate(() => JSON.parse(localStorage.cpwHistory));
    assert.ok(before.length >= 12);
    await page.reload();
    await page.getByRole('button', { name: '已收藏', exact: true }).waitFor();
    const after = await page.evaluate(() => JSON.parse(localStorage.cpwHistory));
    assert.equal(after.length, before.length);
    await page.locator('.activeTurn .executedSQL').waitFor({ state: 'attached' });
    const sql = await page.locator('.activeTurn .executedSQL').allTextContents();
    assert.ok(sql.some(s => /SELECT/i.test(s)));
    await page.getByRole('button', { name: '定位到大屏', exact: true }).click();
    await page.locator('[data-map]').waitFor();
    assert.equal(new URL(page.url()).searchParams.get('focus'), '长宁区');
    return { turns: after.length, favorite: after.some(t => t.star), sql, url: page.url() };
  });
  await check('chat narrow viewport readable', async () => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(base + '/chat');
    await page.getByRole('textbox', { name: '输入问题', exact: true }).waitFor();
    const rect = await page.getByRole('textbox', { name: '输入问题', exact: true }).boundingBox();
    assert.ok(rect && rect.width > 100 && rect.x >= 0 && rect.x + rect.width <= 392);
    return rect;
  });
} finally {
  fs.writeFileSync(new URL('browser-extra.json', out), JSON.stringify({ checked_at: new Date().toISOString(),
    scope: 'Independent headless browser, actual read-only Agent queries, browser-local favorite state only', results }, null, 2));
  await browser.close();
}
