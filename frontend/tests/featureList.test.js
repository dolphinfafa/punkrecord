import test from 'node:test';
import assert from 'node:assert/strict';
import { parseFeatureReply } from '../src/utils/featureList.js';

const feature = {
    product: 'Web', module: '借阅', l1_feature: '图书管理', l2_feature: '馆藏查询',
    description: '书名 & “中文” / <ISBN> | ' + 'x'.repeat(1581),
    dev_backend: 0, dev_frontend: 1.5, dev_ui: '0.5', dev_product: 1,
};

test('single object, wrapper, fenced and plain arrays share the same row mapping', () => {
    const expected = [{ ...feature, index: '1', dev_backend: '0', dev_frontend: '1.5', dev_product: '1' }];
    for (const reply of [feature, [feature], { features: [feature] }, { data: [feature] }]) {
        const raw = JSON.stringify(reply);
        assert.deepEqual(parseFeatureReply(raw), expected);
        assert.deepEqual(parseFeatureReply('清单如下\n```json\n' + raw + '\n```'), expected);
    }
});

test('multiple rows, spreadsheet aliases and missing indices', () => {
    const rows = parseFeatureReply(JSON.stringify([feature, { 二级功能: '预约', 后端: 0 }]));
    assert.equal(rows.length, 2);
    assert.equal(rows[1].index, '2');
    assert.equal(rows[1].dev_backend, '0');
    assert.equal(rows[1].l2_feature, '预约');
});

test('no partial overwrite on empty, ambiguous, invalid or truncated replies', () => {
    for (const invalid of [null, [], {}, { index: 1 }, { features: [] }, { features: [feature], items: [] },
        [feature, null], [feature, { l1_feature: '　' }], { ...feature, dev_ui: 'NaN' },
        { ...feature, dev_ui: -1 }, { ...feature, description: {} }]) {
        assert.equal(parseFeatureReply(JSON.stringify(invalid)), null);
    }
    assert.equal(parseFeatureReply('[' + JSON.stringify(feature)), null);
});
