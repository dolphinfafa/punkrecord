/* Task editor spacing and accidental-dismissal regression on a local fixture. */
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || '/home/zheyang/.npm/_npx/e41f203b7505f1fb/node_modules/playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

(async () => {
    const base = process.env.FRONTEND_TEST_URL || 'http://127.0.0.1:15173/punkrecord';
    const api = process.env.BROWSER_FIXTURE_URL || 'http://127.0.0.1:15185';
    for (const url of [base, api]) assert.ok(['127.0.0.1', 'localhost'].includes(new URL(url).hostname), 'Local fixture only');
    const fixture = await (await fetch(`${api}/__fixtures`)).json();
    const output = process.env.UI_ARTIFACT_DIR || '/tmp/punkrecord-ui';
    fs.mkdirSync(output, { recursive: true });
    const browser = await chromium.launch({ headless: true, args: ['--no-sandbox'],
        executablePath: process.env.PLAYWRIGHT_CHROMIUM || '/home/zheyang/.cache/ms-playwright/chromium_headless_shell-1208/chrome-headless-shell-linux64/chrome-headless-shell' });
    const entries = [
        ['todo', '/todo', '新建任务'],
        ['dashboard', '/', '快速新建任务'],
        ['project', `/project/${fixture.project_id}`, '创建任务'],
        ['progress', `/project/${fixture.project_id}/dev-progress`, '新建任务'],
    ];
    try {
        for (const viewport of [{ width: 1440, height: 900 }, { width: 1280, height: 600 }, { width: 390, height: 667 }]) {
            const context = await browser.newContext({ viewport });
            context.setDefaultTimeout(15000);
            const page = await context.newPage();
            const errors = [];
            page.on('pageerror', error => errors.push(error.message));
            await page.route('**/api/v1/**', async route => {
                const url = new URL(route.request().url());
                const pathname = url.pathname.replace(/^\/punkrecord(?=\/api\/v1\/)/, '');
                const response = await route.fetch({ url: `${api}${pathname}${url.search}` });
                await route.fulfill({ response });
            });
            await page.addInitScript(token => localStorage.setItem('token', token), fixture.boss_token);
            for (const [entry, url, button] of entries) {
                await page.goto(`${base}${url}`);
                const open = page.getByRole('button', { name: button, exact: true });
                const dialog = page.getByRole('dialog', { name: '新建任务', exact: true });
                await open.click();
                await dialog.waitFor();
                const title = dialog.getByPlaceholder('输入任务标题');
                const description = dialog.getByPlaceholder('输入任务描述');
                const draft = `任务边距测试 ${entry} ${viewport.width}`;
                await title.fill(draft);
                await description.fill('滚动与误点后应保留草稿');
                const bounds = await dialog.boundingBox();
                const margin = viewport.width <= 600 ? 20 : 32;
                assert.ok(bounds.x >= margin - 1 && bounds.y >= margin - 1, `${entry}: top/left margin`);
                assert.ok(bounds.x + bounds.width <= viewport.width - margin + 1, `${entry}: right margin`);
                assert.ok(bounds.y + bounds.height <= viewport.height - margin + 1, `${entry}: bottom margin`);
                const body = dialog.locator('.modal-body');
                assert.ok(await body.evaluate(el => el.scrollWidth <= el.clientWidth + 1), `${entry}: horizontal overflow`);
                const scrollable = await body.evaluate(el => el.scrollHeight > el.clientHeight + 1);
                if (scrollable) {
                    const box = await body.boundingBox();
                    await page.mouse.move(box.x + box.width - 8, box.y + box.height / 2);
                    await page.mouse.wheel(0, 1800);
                    await page.waitForFunction(() => document.querySelector('.task-editor-overlay .modal-body').scrollTop > 0);
                    await page.mouse.wheel(0, -1800);
                    await page.waitForFunction(() => document.querySelector('.task-editor-overlay .modal-body').scrollTop === 0);
                }
                // The mask must absorb both a stray click and a drag ending outside the editor.
                await page.mouse.click(bounds.x - 8, bounds.y + bounds.height / 2);
                await page.mouse.wheel(0, 500);
                await description.scrollIntoViewIfNeeded();
                const desc = await description.boundingBox();
                await page.mouse.move(desc.x + 10, desc.y + 10);
                await page.mouse.down();
                await page.mouse.move(bounds.x - 8, desc.y + 10, { steps: 5 });
                await page.mouse.up();
                assert.ok(await dialog.isVisible());
                assert.equal(await title.inputValue(), draft);
                assert.equal(await description.inputValue(), '滚动与误点后应保留草稿');
                await page.screenshot({ path: path.join(output, `task-editor-${entry}-${viewport.width}.png`), animations: 'disabled' });
                await dialog.getByRole('button', { name: '取消', exact: true }).click();
                await dialog.waitFor({ state: 'hidden' });
                await open.click();
                assert.equal(await title.inputValue(), '');
                await dialog.getByRole('button', { name: '关闭', exact: true }).click();
                await dialog.waitFor({ state: 'hidden' });
                await open.click();
                await title.fill(draft);
                await description.fill('正常保存回归');
                const assignee = entry === 'progress' ? dialog.locator('select').first() : dialog.locator('#assignee');
                await assignee.selectOption(fixture.employee_id);
                await dialog.locator('input[type=date]').fill('2026-12-31');
                const saved = page.waitForResponse(res => res.request().method() === 'POST' && new URL(res.url()).pathname.endsWith('/api/v1/todo'));
                await dialog.getByRole('button', { name: entry === 'progress' ? '保存' : '创建', exact: true }).click();
                const response = await saved;
                assert.equal(response.status(), 200, `Create task failed: ${entry}`);
                await dialog.waitFor({ state: 'hidden' });
                console.log(`PASS ${viewport.width}x${viewport.height} ${entry}: margins, scroll, draft, explicit close and create`);
            }
            assert.deepEqual(errors, []);
            await page.unrouteAll({ behavior: 'ignoreErrors' });
            await context.close();
        }
    } finally {
        for (const context of browser.contexts()) for (const page of context.pages()) {
            await page.screenshot({ path: path.join(output, `task-editor-failure-${page.viewportSize()?.width}.png`) }).catch(() => {});
            await page.unrouteAll({ behavior: 'ignoreErrors' });
        }
        await browser.close();
    }
})().catch(error => { console.error(error); process.exitCode = 1; });
