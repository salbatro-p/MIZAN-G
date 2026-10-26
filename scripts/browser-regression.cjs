/* Live retry integration plus explicit UI protocol fixtures for slow/stale states. */
const {chromium} = require('../web/node_modules/playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

async function main() {
  const target = process.env.MIZAN_QA_URL || 'http://127.0.0.1:8000';
  const output = process.env.MIZAN_QA_OUTPUT ? path.resolve(process.env.MIZAN_QA_OUTPUT) : path.resolve(__dirname, '../reports/ui');
  fs.mkdirSync(output, {recursive: true});
  const browser = await chromium.launch({channel: 'msedge', headless: true});
  const report = {checks: [], errors: [], distinction: 'Retry uses the live simulation engine. Readiness and long queue states use explicit browser API fixtures; they do not validate Docker or model inference.'};
  let page;
  try {
    const live = await browser.newContext({viewport: {width: 1440, height: 1000}});
    page = await live.newPage();
    page.on('pageerror', error => report.errors.push(error.message));
    assert.equal((await page.goto(target)).status(), 200);
    const created = page.waitForResponse(r => r.url().endsWith('/api/runs') && r.request().method() === 'POST');
    await page.getByRole('button', {name: 'Start repair', exact: true}).click();
    const original = await (await created).json();
    await page.locator('.run-heading .status-completed').waitFor({timeout: 30000});
    const retryResponse = page.waitForResponse(r => r.url().endsWith(`/api/runs/${original.id}/retry`));
    await page.getByRole('button', {name: 'Retry as new run', exact: true}).click();
    const retry = await (await retryResponse).json();
    assert.notEqual(retry.id, original.id);
    assert.equal(retry.parent_id, original.id);
    assert.deepEqual(retry.config, original.config);
    await page.locator('.run-heading .status-completed').waitFor({timeout: 30000});
    await page.getByRole('button', {name: `Original run ${original.id.slice(0, 8)}`}).click();
    assert.match(await page.locator('.run-heading .eyebrow').innerText(), new RegExp(original.id.slice(0, 8), 'i'));
    const savedOriginal = await (await live.request.get(`${target}/api/runs/${original.id}`)).json();
    assert.equal(savedOriginal.parent_id, null);
    assert.equal(savedOriginal.status, 'completed');
    const diffRows = await page.locator('.diff code > span').evaluateAll(rows => rows.map(row => ({top: row.getBoundingClientRect().top, left: row.getBoundingClientRect().left})));
    assert.ok(diffRows.length >= 7 && diffRows[1].top > diffRows[0].top && diffRows[1].left === diffRows[0].left, 'Diff lines must be visible as vertical rows');
    await page.screenshot({path: path.join(output, 'retry-regression.png'), fullPage: true});
    report.checks.push('LIVE: Retry creates a new durable ID, preserves frozen config, links back to unchanged original');
    report.checks.push('LIVE: Full patch is laid out as vertical lines with additions and removals visible');
    report.run_ids = [original.id, retry.id];
    await live.close();

    const mocked = await browser.newContext({viewport: {width: 1440, height: 1000}});
    page = await mocked.newPage();
    page.on('pageerror', error => report.errors.push(error.message));
    const imageA = `python@sha256:${'a'.repeat(64)}`;
    const imageB = `python@sha256:${'b'.repeat(64)}`;
    const config = {provider: 'real', policy: 'selective', total_seconds: 90, tool_timeout_seconds: 15, max_tool_calls: 20, max_candidates: 2, max_output_bytes: 32768, runner: 'docker', docker_image: imageA, model: 'model-b', endpoint: 'http://127.0.0.1:8001/v1'};
    const health = {status: 'ok', version: 'UI-FIXTURE', simulation_available: true, real_provider: {available: true, model: 'model-a', endpoint: config.endpoint, message: 'Fixture model connection'}, sandbox: {available: true, image: imageA, message: 'Fixture Docker preflight'}};
    let records = [];
    let sandboxProbe = null;
    await mocked.addInitScript(value => localStorage.setItem('mizan.config', JSON.stringify(value)), config);
    await page.route('**/api/**', async route => {
      const pathname = new URL(route.request().url()).pathname;
      let result;
      if (pathname === '/api/health') result = health;
      else if (pathname === '/api/config') result = config;
      else if (pathname === '/api/fixtures') result = [{id: 'ui-fixture', name: 'UI protocol fixture', path: '/fixture', issue: 'UI state validation only'}];
      else if (pathname === '/api/runs') result = records;
      else if (pathname.endsWith('/events')) result = [];
      else if (pathname === '/api/sandbox/probe') {
        sandboxProbe = route.request().postDataJSON();
        health.sandbox = {...health.sandbox, image: sandboxProbe.docker_image}; result = health.sandbox;
      } else throw new Error(`Unexpected fixture route: ${pathname}`);
      await route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(result)});
    });
    await page.goto(target);
    const start = page.getByRole('button', {name: 'Start repair', exact: true});
    await start.waitFor();
    assert.equal(await start.isDisabled(), true);
    assert.match(await page.locator('.system-card').innerText(), /Check the saved model and endpoint/);
    await page.locator('nav').getByRole('button', {name: 'Settings', exact: true}).click();
    await page.getByLabel('Model identifier', {exact: true}).fill('model-a');
    await page.getByLabel(/^Local model endpoint/).fill(config.endpoint + '/');
    await page.getByRole('button', {name: 'Save settings', exact: true}).click();
    await page.locator('.topbar').getByRole('button', {name: /New repair run/}).click();
    assert.equal(await start.isEnabled(), true);
    report.checks.push('UI FIXTURE: cached provider success cannot enable a different saved model; equivalent trailing-slash endpoint matches');
    await page.locator('nav').getByRole('button', {name: 'Settings', exact: true}).click();
    await page.getByLabel(/^Docker image digest/).fill(imageB);
    await page.getByRole('button', {name: 'Save settings', exact: true}).click();
    await page.locator('.topbar').getByRole('button', {name: /New repair run/}).click();
    assert.equal(await start.isDisabled(), true);
    await page.locator('nav').getByRole('button', {name: 'Settings', exact: true}).click();
    await page.getByRole('button', {name: 'Check Docker image', exact: true}).click();
    await page.locator('.banner.success').waitFor();
    assert.equal(sandboxProbe.docker_image, imageB);
    await page.locator('.topbar').getByRole('button', {name: /New repair run/}).click();
    await page.waitForFunction(() => ![...document.querySelectorAll('button')].find(button => button.textContent.includes('Start repair')).disabled);
    report.checks.push('UI FIXTURE: Docker readiness follows the saved digest and the exact preflight request');

    const id = 'a'.repeat(32);
    records = [{id, status: 'queued', created_at: new Date(Date.now() - 3600000).toISOString(), updated_at: new Date().toISOString(), started_at: null, parent_id: null, issue: 'Queued timer fixture', repo: '/fixture', config, mode: 'UI-FIXTURE', summary: null, error: null}];
    await page.evaluate(id => {localStorage.setItem('mizan.selected', id); localStorage.setItem('mizan.page', 'workspace');}, id);
    await page.reload();
    await page.locator('.run-heading .status-queued').waitFor();
    assert.match(await page.getByTestId('elapsed-time').innerText(), /^0\.0s/);
    assert.equal(await page.getByRole('progressbar').getAttribute('aria-valuenow'), '0');
    records[0] = {...records[0], status: 'running', started_at: new Date(Date.now() - 5000).toISOString()};
    await page.reload();
    await page.locator('.run-heading .status-running').waitFor();
    const elapsed = Number.parseFloat(await page.getByTestId('elapsed-time').innerText());
    assert.ok(elapsed >= 4 && elapsed < 15, `Worker elapsed should exclude one-hour queue, got ${elapsed}`);
    report.checks.push('UI FIXTURE: one-hour queue consumes zero displayed budget; active timer begins at persisted worker start');
    await page.getByRole('button', {name: 'العربية', exact: true}).click();
    await page.waitForFunction(() => document.documentElement.dir === 'rtl');
    await page.setViewportSize({width: 390, height: 844});
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    await page.screenshot({path: path.join(output, 'queue-arabic-regression.png'), fullPage: true});
    report.checks.push('UI FIXTURE: updated run controls retain Arabic RTL and fit 390px viewport');
    assert.deepEqual(report.errors, []);
    report.status = 'passed';
    await mocked.close();
  } catch (error) {
    report.status = 'failed'; report.failure = String(error);
    if (page && !page.isClosed()) await page.screenshot({path: path.join(output, 'regression-failure.png'), fullPage: true});
    throw error;
  } finally {
    fs.writeFileSync(path.join(output, 'browser-regression-report.json'), JSON.stringify(report, null, 2));
    await browser.close();
    console.log(JSON.stringify(report, null, 2));
  }
}
main().catch(error => {console.error(error); process.exitCode = 1;});
