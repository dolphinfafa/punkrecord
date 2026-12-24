// Run with BROWSER_ATTENDANCE_FIXTURE=1 on a disposable browser_fixture.py instance.
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict');

(async () => {
    const base = process.env.FRONTEND_TEST_URL || 'http://127.0.0.1:15173/punkrecord';
    const api = process.env.BROWSER_FIXTURE_URL || 'http://127.0.0.1:15185';
    for (const url of [api, base]) assert.equal(new URL(url).hostname, '127.0.0.1');
    const fixture = await (await fetch(api + '/__fixtures')).json();
    assert.ok(fixture.attendance_meetings && fixture.boss_token);
    const request = async (path, data, token = fixture.boss_token) => {
        const response = await fetch(api + '/api/v1' + path, {
            method: data ? 'POST' : 'GET',
            headers: { Authorization: 'Bearer ' + token, ...(data && !(data instanceof FormData) && { 'Content-Type': 'application/json' }) },
            body: data instanceof FormData ? data : JSON.stringify(data),
        });
        assert.equal(response.status, 200, path + ': ' + response.status);
        return (await response.json()).data;
    };
    const boss = await request('/auth/me');
    const project = await request('/project/projects', { name: '清单和合同', project_type: 'b2b', pm_user_id: boss.id });
    const form = new FormData();
    form.append('title', '手动会议记录');
    form.append('meeting_type', 'other');
    const record = await request('/meeting/records', form);
    const feature = { product: 'Web', module: '借阅', l2_feature: '馆藏查询', description: 'RETURN-56', dev_backend: 0, dev_ui: 1.5 };
    const replies = [JSON.stringify(feature), '[{"index":"1","description":"' + 'x'.repeat(1581)];
    const draft = '# 测试协议\n\n' + '验收内容'.repeat(170) + '\n\nEND-C6-84';
    const browser = await chromium.launch({ headless: true, executablePath: process.env.PLAYWRIGHT_CHROMIUM });
    const page = await browser.newPage();
    const errors = [], dialogs = [];
    let generated = 0;
    page.setDefaultTimeout(6000);
    page.on('pageerror', e => errors.push(e.message));
    page.on('dialog', async dialog => { dialogs.push(dialog.message()); await dialog.accept(); });
    await page.addInitScript(token => localStorage.setItem('token', token), fixture.boss_token);
    await page.route('**/*', async route => {
        const url = new URL(route.request().url());
        if (url.origin !== new URL(base).origin) return route.abort();
        const path = url.pathname.replace(/^\/punkrecord/, '');
        if (!path.startsWith('/api/v1/')) return route.continue();
        if (path.endsWith('/summarize')) generated++;
        if (path.endsWith('/ai/chat')) return route.fulfill({ json: { code: 0, data: { text: replies.shift() } } });
        if (path.endsWith('/ai/chat-stream')) return route.fulfill({ contentType: 'text/event-stream',
            body: 'data: ' + JSON.stringify({ candidates: [{ content: { parts: [{ text: draft }] } }] }) + '\n\n' });
        if (path.endsWith('/meeting/records')) {
            const row = { id: record.id, title: 'QA-会议标题'.repeat(30), meeting_date: '2026-12-18',
                status: 'summarized', meeting_type: 'project', creator_name: 'Administrator', created_at: '2026-12-18T12:00:00',
                attendees: Array.from({ length: 16 }, (_, i) => '参会人' + i) };
            return route.fulfill({ json: { code: 0, data: { total: 21, items: [row] } } });
        }
        try { await route.fulfill({ response: await route.fetch({ url: api + path + url.search }) }); }
        catch { await route.abort().catch(() => {}); }
    });
    const button = name => page.getByRole('button', { name, exact: true });
    try {
        await page.goto(base + '/meeting');
        const row = page.locator('.meeting-row');
        await row.waitFor();
        for (const width of [1440, 1024, 390]) {
            await page.setViewportSize({ width, height: 820 });
            await page.waitForTimeout(420); // sidebar transition
            const bounds = await row.evaluate(tr => {
                const wrap = tr.closest('.meeting-table-wrapper');
                const main = tr.closest('main');
                const action = tr.querySelector('.btn-delete-icon').getBoundingClientRect();
                return [tr.offsetHeight, main.scrollWidth - main.clientWidth, action.right <= wrap.getBoundingClientRect().right];
            });
            console.log('Meeting', width, bounds);
            assert.ok(bounds[0] <= 84 && bounds[1] <= 1 && bounds[2]);
            await row.locator('.meeting-expand').click();
            assert.ok((await row.boundingBox()).height > 110);
            assert.match(await row.innerText(), /参会人15/);
            await row.locator('.meeting-expand').click();
        }
        await button('下一页').click();
        await page.getByText('2 / 2').waitFor();
        await page.setViewportSize({ width: 1320, height: 820 });
        await page.goto(base + '/meeting/' + record.id);
        const prompt = page.locator('.summary-options textarea');
        await prompt.fill('　 \n\t');
        await button('生成会议纪要').click();
        assert.match(dialogs.pop(), /空白/);
        await page.locator('.summary-options select').first().selectOption({ index: 1 });
        await button('生成会议纪要').click();
        assert.match(dialogs.pop(), /本次会议/);
        assert.equal(generated, 0);
        await prompt.fill('本次会议通过验收。');
        await button('生成会议纪要').click();
        await page.getByText('Synthetic attendance summary').first().waitFor();
        assert.equal(generated, 1);
        console.log('Manual summary OK');

        await page.goto(base + '/project/' + project.id);
        await button('功能清单').click();
        const chat = page.locator('.feature-chat textarea');
        const product = page.getByPlaceholder('产品', { exact: true });
        await product.fill('原值');
        await chat.fill('只输出一行');
        await chat.press('Enter');
        await page.getByText('解析并覆盖至左侧表格').click();
        assert.equal(await product.inputValue(), 'Web');
        assert.equal(await page.getByPlaceholder('二功能').inputValue(), '馆藏查询');
        await chat.fill('A'.repeat(1581));
        await chat.press('Enter');
        await page.getByText(/未识别到完整功能清单/).waitFor();
        assert.equal(await product.inputValue(), 'Web');
        assert.equal(await page.getByText('解析并覆盖至左侧表格').count(), 1);
        for (const width of [1320, 960, 390]) {
            await page.setViewportSize({ width, height: 820 });
            const overflow = await page.locator('.feature-history,.feature-bubble').evaluateAll(els => els.map(el => el.scrollWidth - el.clientWidth));
            assert.ok(overflow.every(px => px <= 1), width + ': ' + overflow);
        }
        await page.setViewportSize({ width: 1320, height: 820 });
        await button('保存至项目').click();
        await page.getByText('已保存至云端').waitFor();
        await page.locator('.feature-list-modal .stage-modal-header button').click();
        await button('AI生成合同').click();
        const instruction = page.getByPlaceholder(/描述合同需求/);
        await instruction.fill('生成验收合同');
        await instruction.press('Enter');
        await page.locator('.contract-doc').getByText('END-C6-84').waitFor();
        await button('保存').click();
        await instruction.waitFor({ state: 'hidden' });
        await page.reload();
        await button('AI生成合同').click();
        await page.locator('.contract-doc').getByText('END-C6-84').waitFor();
        const stages = await request('/project/projects/' + project.id + '/stages');
        assert.equal(stages.find(s => s.stage_code === 'contract_signed').deliverables, draft);
        const saved = JSON.parse(stages.find(s => s.stage_code === 'requirement_alignment').feature_list);
        assert.equal(saved[0].dev_backend, '0');
        console.log('Feature list and contract OK');

        const leave = await request('/todo/leaves', { leave_type: 'annual',
            start_at: '2026-10-16T10:00:00', end_at: '2026-10-16T12:00:00' }, fixture.employee_token);
        await page.goto(base + '/leave');
        await button('待我审批').click();
        await button('审批').last().click();
        await request('/todo/leaves/' + leave.id + '/approve', {}, fixture.l0_token);
        await page.getByRole('dialog').locator('select').selectOption('reject');
        await page.getByRole('dialog').locator('textarea').fill('旧窗口');
        await button('提交').click();
        await page.getByText(/已批准，无需重复审批/).waitFor();
        await page.getByText('暂无请假记录').waitFor();
        const second = await request('/todo/leaves', { leave_type: 'annual',
            start_at: '2026-10-19T10:00:00', end_at: '2026-10-19T12:00:00' }, fixture.employee_token);
        await page.goto(base + '/');
        const action = page.locator('.leave-review-item').getByText('通过', { exact: true });
        await action.waitFor();
        await request('/todo/leaves/' + second.id + '/reject', { comment: '其他窗口' }, fixture.l0_token);
        const notice = page.waitForEvent('dialog');
        await action.click();
        assert.match((await notice).message(), /已驳回，无需重复审批/);
        await action.waitFor({ state: 'hidden' });
        console.log('Stale approval and dashboard OK');
        assert.deepEqual(errors, []);
    } catch (err) {
        console.error((await page.locator('body').innerText()).slice(-280), errors);
        throw err;
    } finally {
        await browser.close();
    }
})().catch(err => { console.error(err); process.exitCode = 1; });
