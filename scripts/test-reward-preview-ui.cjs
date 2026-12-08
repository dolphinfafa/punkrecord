/* Reward previews and approvals against a disposable local fixture. */
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || '/home/zheyang/.npm/_npx/e41f203b7505f1fb/node_modules/playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

(async () => {
    const base = process.env.FRONTEND_TEST_URL || 'http://127.0.0.1:15173/punkrecord';
    const api = process.env.BROWSER_FIXTURE_URL || 'http://127.0.0.1:15185';
    for (const url of [base, api]) assert.ok(['127.0.0.1', 'localhost'].includes(new URL(url).hostname), 'Local fixture only');
    const fixture = await (await fetch(`${api}/__fixtures`)).json();
    assert.ok(fixture.reward_tasks, 'Start fixture with BROWSER_REWARD_FIXTURE=1');
    const output = process.env.UI_ARTIFACT_DIR || '/tmp/punkrecord-ui';
    fs.mkdirSync(output, { recursive: true });
    const request = async (endpoint, role = 'boss', data, method = 'GET') => {
        const response = await fetch(`${api}/api/v1${endpoint}`, {
            method, headers: { Authorization: `Bearer ${fixture[`${role}_token`]}`, 'Content-Type': 'application/json' },
            body: data === undefined ? undefined : JSON.stringify(data),
        });
        assert.equal(response.status, 200, await response.clone().text());
        return (await response.json()).data;
    };
    const setSalary = salary => request(`/iam/users/${fixture.employee_id}/salary`, 'boss', { basic_salary: salary }, 'PUT');
    const browser = await chromium.launch({ headless: true, args: ['--no-sandbox'],
        executablePath: process.env.PLAYWRIGHT_CHROMIUM || '/home/zheyang/.cache/ms-playwright/chromium_headless_shell-1208/chrome-headless-shell-linux64/chrome-headless-shell' });
    const open = async (role, width) => {
        const context = await browser.newContext({ viewport: { width, height: 900 } });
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
        await page.addInitScript(token => localStorage.setItem('token', token), fixture[`${role}_token`]);
        await page.goto(`${base}/beli`);
        await page.getByRole('button', { name: '任务奖励', exact: true }).click();
        return { context, page, errors };
    };
    const rowFor = (page, title) => page.getByRole('row').filter({ hasText: title });
    const close = async ({ context, page, errors }) => {
        assert.deepEqual(errors, []);
        await page.unrouteAll({ behavior: 'ignoreErrors' });
        await context.close();
    };
    try {
        for (const width of [1440, 390]) {
            await setSalary('12000');
            const title = width === 1440 ? '桌面奖励预览任务' : '手机奖励预览任务';
            const todoId = fixture.reward_tasks[title];
            const employee = await open('employee', width);
            const ownRow = rowFor(employee.page, title);
            await ownRow.getByText('未发放', { exact: true }).waitFor();
            assert.equal(await ownRow.getByText('预计奖励', { exact: true }).count(), 0);
            assert.equal(await ownRow.getByRole('button', { name: '审核', exact: true }).count(), 0);
            const privateRow = (await request('/beli/rewards', 'employee')).find(item => item.todo_id === todoId);
            assert.ok(!('estimated_amount' in privateRow) && !('preview_error' in privateRow));
            await close(employee);

            const admin = await open(width === 1440 ? 'boss' : 'l0', width);
            const { page } = admin;
            const row = rowFor(page, title);
            await row.getByText('57.00', { exact: true }).waitFor();
            await row.getByText('预计奖励', { exact: true }).waitFor();
            await row.getByRole('button', { name: '审核', exact: true }).scrollIntoViewIfNeeded();
            await page.screenshot({ path: path.join(output, `reward-list-${width}.png`), animations: 'disabled' });
            await row.getByRole('button', { name: '审核', exact: true }).click();
            const dialog = page.getByRole('dialog');
            const amount = dialog.getByRole('status', { name: '预计发放' });
            const confirm = dialog.getByRole('button', { name: '确认', exact: true });
            const expectAmount = async value => {
                await amount.getByText(`${value} 贝利`, { exact: true }).waitFor();
                assert.ok(await confirm.isEnabled());
            };
            await expectAmount('57.00');
            await dialog.getByLabel('预计工时（小时） *', { exact: true }).fill('2.5');
            assert.ok(await confirm.isDisabled());
            await expectAmount('71.25');
            await dialog.getByLabel('截止日期 *', { exact: true }).fill('2026-10-21');
            await expectAmount('75.00');
            await dialog.getByRole('combobox', { name: /^重要级/ }).selectOption('p0');
            await expectAmount('90.00');
            assert.ok(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth + 1));
            await page.screenshot({ path: path.join(output, `reward-preview-${width}.png`), animations: 'disabled' });
            if (width === 1440) {
                await setSalary('14000');
                const stale = page.waitForResponse(res => res.url().endsWith(`/rewards/${todoId}/review`));
                await confirm.click();
                assert.equal((await stale).status(), 409);
                await dialog.getByRole('alert').getByText('预计奖励已变化，请核对最新金额后重新确认', { exact: true }).waitFor();
                await expectAmount('105.00');
                const stillPending = (await request('/beli/rewards')).find(item => item.todo_id === todoId);
                assert.equal(stillPending.status, 'pending');
                assert.equal(Number(stillPending.amount), 0);
                await page.screenshot({ path: path.join(output, 'reward-preview-conflict.png'), animations: 'disabled' });
            }
            const expected = width === 1440 ? '105.00' : '90.00';
            const saved = page.waitForResponse(res => res.url().endsWith(`/rewards/${todoId}/review`));
            await confirm.click();
            const response = await saved;
            assert.equal(response.status(), 200, await response.text());
            assert.equal(response.request().postDataJSON().expected_amount, expected);
            await dialog.waitFor({ state: 'hidden' });
            await row.getByText('已通过', { exact: true }).waitFor();
            await row.getByText(expected, { exact: true }).waitFor();
            assert.equal(await row.getByText('预计奖励', { exact: true }).count(), 0);
            const ledger = await request(`/beli/ledger?user_id=${fixture.employee_id}`);
            const entries = ledger.filter(item => item.kind === 'task_reward' && item.details.todo_id === todoId);
            assert.equal(entries.length, 1);
            assert.equal(Number(entries[0].amount), Number(expected));

            if (width === 390) {
                const missing = rowFor(page, '工资缺失预览任务');
                await missing.getByText('暂无法计算', { exact: true }).waitFor();
                await missing.getByRole('button', { name: '审核', exact: true }).click();
                await amount.getByText('请先由管理员补录员工基本工资', { exact: true }).waitFor();
                assert.ok(await confirm.isDisabled());
                await page.screenshot({ path: path.join(output, 'reward-preview-missing-390.png'), animations: 'disabled' });
                await dialog.getByRole('combobox', { name: /^审核结果/ }).selectOption('reject');
                await dialog.getByLabel('审核意见', { exact: true }).fill('测试驳回');
                assert.ok(await confirm.isEnabled());
                await confirm.click();
                await dialog.waitFor({ state: 'hidden' });
                await missing.getByText('已驳回', { exact: true }).waitFor();
            }
            await close(admin);
            const reviewed = await open('employee', width);
            await rowFor(reviewed.page, title).getByText(expected, { exact: true }).waitFor();
            await close(reviewed);
            console.log(`PASS ${width}px: approval preview, live calculations, stale approval protection, ledger and employee visibility`);
        }
    } finally {
        for (const context of browser.contexts()) for (const page of context.pages()) {
            await page.screenshot({ path: path.join(output, `reward-preview-failure-${page.viewportSize()?.width}.png`) }).catch(() => {});
            await page.unrouteAll({ behavior: 'ignoreErrors' });
        }
        await browser.close();
    }
})().catch(error => { console.error(error); process.exitCode = 1; });
