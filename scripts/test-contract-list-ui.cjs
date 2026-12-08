/* Contract list layout with synthetic contracts in the local browser fixture. */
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
    const request = async (route, data) => {
        const response = await fetch(`${api}/api/v1/contract${route}`, {
            method: data === undefined ? 'GET' : 'POST',
            headers: { Authorization: `Bearer ${fixture.boss_token}`, 'Content-Type': 'application/json' },
            body: data === undefined ? undefined : JSON.stringify(data),
        });
        assert.equal(response.status, 200, await response.clone().text());
        return (await response.json()).data;
    };
    const browser = await chromium.launch({ headless: true, args: ['--no-sandbox'],
        executablePath: process.env.PLAYWRIGHT_CHROMIUM || '/home/zheyang/.cache/ms-playwright/chromium_headless_shell-1208/chrome-headless-shell-linux64/chrome-headless-shell' });
    const open = async width => {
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
        await page.addInitScript(token => localStorage.setItem('token', token), fixture.boss_token);
        await page.goto(`${base}/contract/list`);
        return { page, context, errors };
    };
    const close = async ({ page, context, errors }) => {
        assert.deepEqual(errors, []);
        await page.unrouteAll({ behavior: 'ignoreErrors' });
        await context.close();
    };
    try {
        const empty = await open(390);
        await empty.page.getByText('暂无合同数据', { exact: true }).waitFor();
        assert.ok(await empty.page.getByRole('button', { name: '创建第一个合同' }).isVisible());
        await close(empty);
        const a = await request('/counterparties', { name: '武汉测试数字技术创新服务有限公司', type: 'customer' });
        const b = await request('/counterparties', { name: '湖北测试信息系统开发与运营有限公司', type: 'supplier' });
        const long = await request('/counterparties', { name: 'SyntheticVeryLongCompanyNameWithoutSpaces'.repeat(4), type: 'customer' });
        const common = { contract_type: 'sales', party_a_id: a.id, party_b_id: b.id, amount_total: '1234567.89', sign_date: '2026-12-08' };
        for (let i = 0; i < 19; i++) {
            await request('/contracts', { ...common, contract_no: `CNT-20261208-${i}`, name: `测试项目 ${i + 1} 年度系统开发及技术服务合同` });
        }
        const short = await request('/contracts', { ...common, contract_no: 'CNT-20261208-20', name: '数字化平台开发及系统维护技术服务合同' });
        const longName = '超长测试合同名称'.repeat(14) + 'LongUnbrokenName'.repeat(5);
        const extreme = await request('/contracts', { ...common, contract_no: 'EXTREME-' + 'X'.repeat(65), name: longName,
            party_a_id: long.id, contract_type: 'third_party', amount_total: '123456789012.34' });
        for (const width of [1920, 1440, 390]) {
            const view = await open(width);
            const { page } = view;
            const table = page.getByRole('table');
            const container = page.getByRole('region', { name: '合同列表' });
            const row = table.getByRole('row').filter({ hasText: extreme.name });
            const regular = table.getByRole('row').filter({ hasText: short.name });
            await row.waitFor();
            assert.equal(await table.locator('tbody tr').count(), 20);
            const metrics = await page.evaluate(() => {
                const wrap = document.querySelector('.contract-table-container');
                const table = wrap.querySelector('table');
                const rect = table.getBoundingClientRect();
                return { width: rect.width, container: wrap.clientWidth, columns: [...table.querySelectorAll('th')].map(el => el.getBoundingClientRect().width),
                    maxRowHeight: Math.max(...[...table.querySelectorAll('tbody tr')].map(el => el.getBoundingClientRect().height)),
                    outerOverflow: ['.main-content', '.finance-content', '.contract-list-page'].some(sel => {
                        const el = document.querySelector(sel); return el.scrollWidth > el.clientWidth + 1;
                    }) };
            });
            assert.ok(metrics.columns[1] >= 244 && metrics.columns[3] >= 180 && metrics.columns[4] >= 180, JSON.stringify(metrics));
            assert.ok(metrics.maxRowHeight <= 70 && !metrics.outerOverflow, JSON.stringify(metrics));
            assert.ok(metrics.width >= metrics.container - 1);
            assert.ok(await container.evaluate(el => el.scrollHeight > el.clientHeight), 'Long list should scroll inside its table region');
            await container.evaluate(el => { el.scrollTop = 100; });
            assert.ok(await container.evaluate(el => {
                const top = el.getBoundingClientRect().top;
                return Math.abs(el.querySelector('th').getBoundingClientRect().top - top) <= 1;
            }), 'Header should remain visible when scrolling');
            await container.evaluate(el => { el.scrollTop = 0; });
            if (width === 1920) assert.ok(metrics.container > 1200);
            assert.equal(await row.locator('.contract-name-col span').getAttribute('title'), extreme.name);
            assert.equal(await row.locator('.contract-party-col span').first().getAttribute('title'), long.name);
            assert.equal(await row.locator('.contract-number').getAttribute('title'), extreme.contract_no);
            for (const cell of await row.locator('.text-right').all()) {
                assert.equal((await cell.textContent()).trim(), Number(extreme.amount_total).toLocaleString('zh-CN', { style: 'currency', currency: 'CNY' }));
                assert.ok(await cell.evaluate(el => el.scrollWidth <= el.clientWidth + 1));
            }
            await page.screenshot({ path: path.join(output, `contract-list-${width}.png`), animations: 'disabled' });
            if (metrics.width > metrics.container + 1) {
                await container.focus();
                await container.evaluate(el => { el.scrollLeft = el.scrollWidth; });
                assert.ok(await container.evaluate(el => el.scrollLeft > 0));
                await page.screenshot({ path: path.join(output, `contract-list-scroll-${width}.png`), animations: 'disabled' });
            }
            await regular.getByRole('button', { name: '编辑', exact: true }).click();
            const modal = page.locator('.modal-container');
            await modal.getByRole('heading', { name: '编辑合同' }).waitFor();
            assert.equal(await modal.locator('input[name=name]').inputValue(), short.name);
            await modal.getByRole('button', { name: '取消' }).click();
            await regular.getByTitle('查看合同附件').click();
            await modal.getByText('暂无附件', { exact: true }).waitFor();
            await modal.locator('.modal-close-btn').click();
            await page.getByRole('button', { name: '下一页' }).click();
            await table.getByText('CNT-20261208-0', { exact: true }).waitFor();
            assert.equal(await table.locator('tbody tr').count(), 1);
            assert.ok(await page.getByRole('button', { name: '下一页' }).isDisabled());
            await page.getByRole('button', { name: '上一页' }).click();
            await row.waitFor();
            await page.getByRole('link', { name: '交易方管理', exact: true }).click();
            await page.waitForURL('**/contract/counterparties');
            await container.waitFor({ state: 'detached' });
            await page.getByText(a.name, { exact: true }).waitFor();
            assert.equal(await page.locator('.contract-table-container').count(), 0);
            console.log(`PASS ${width}px: column widths ${metrics.columns.map(Math.round).join('/')}, max row ${metrics.maxRowHeight.toFixed(1)}px, local scroll, full text, edit, attachments, pages`);
            await close(view);
        }
    } finally {
        for (const context of browser.contexts()) for (const page of context.pages()) {
            await page.screenshot({ path: path.join(output, `contract-list-failure-${page.viewportSize()?.width}.png`) }).catch(() => {});
            await page.unrouteAll({ behavior: 'ignoreErrors' });
        }
        await browser.close();
    }
})().catch(error => { console.error(error); process.exitCode = 1; });
