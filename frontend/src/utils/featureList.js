export const emptyRow = {
    index: '',
    product: '',
    module: '',
    l1_feature: '',
    l2_feature: '',
    description: '',
    dev_backend: '',
    dev_frontend: '',
    dev_ui: '',
    dev_product: ''
};

export const FEATURE_COLUMNS = [
    { key: 'index', label: '序号' },
    { key: 'product', label: '产品' },
    { key: 'module', label: '模块' },
    { key: 'l1_feature', label: '一级功能' },
    { key: 'l2_feature', label: '二级功能' },
    { key: 'description', label: '功能说明' },
    { key: 'dev_backend', label: '后端' },
    { key: 'dev_frontend', label: '前端' },
    { key: 'dev_ui', label: 'UI设计' },
    { key: 'dev_product', label: '产品工时' },
];

const HEADER_ALIASES = {
    index: ['序号', 'index', 'idx'],
    product: ['产品', 'product'],
    module: ['模块', '板块', 'module'],
    l1_feature: ['一级功能', 'l1功能', 'l1_feature', '一级', '一级模块'],
    l2_feature: ['二级功能', 'l2功能', 'l2_feature', '二级', '二级模块'],
    description: ['功能说明', '新增功能说明', '说明', '描述', 'description'],
    dev_backend: ['后端', '后端开发', '后端工时', 'dev_backend', 'backend'],
    dev_frontend: ['前端', '前端开发', '前端工时', 'dev_frontend', 'frontend'],
    dev_ui: ['ui设计', 'ui', 'ui工时', 'dev_ui'],
    dev_product: ['产品工时', '产品规划', '产品经理', 'dev_product', 'pm'],
};

const normalizeHeader = (value) => String(value || '').trim().toLowerCase().replace(/\s+/g, '');

export const resolveFieldByHeader = (header) => {
    const normalized = normalizeHeader(header);
    for (const [field, aliases] of Object.entries(HEADER_ALIASES)) {
        if (aliases.some((a) => normalizeHeader(a) === normalized)) {
            return field;
        }
    }
    return null;
};

export const normalizeImportedRow = (row) => {
    const next = { ...emptyRow };
    Object.entries(row || {}).forEach(([header, value]) => {
        const field = resolveFieldByHeader(header);
        if (field) next[field] = String(value ?? '').trim();
    });
    return next;
};

// Import an entire answer or nothing. Never extract a "good" row from a broken array.
export function parseFeatureReply(text) {
    if (typeof text !== 'string') return null;
    let data;
    try {
        data = JSON.parse(text);
    } catch {
        const pieces = text.split('```');
        if (pieces.length !== 3) return null;
        try {
            data = JSON.parse(pieces[1].trim().replace(/^json\s*/i, ''));
        } catch {
            return null;
        }
    }

    if (data && typeof data === 'object' && !Array.isArray(data)) {
        const wrappers = ['features', 'feature_list', 'featureList', 'items', 'rows', 'data', '功能清单']
            .filter(key => Object.hasOwn(data, key));
        if (wrappers.length > 1) return null;
        data = wrappers.length ? data[wrappers[0]] : [data];
    }
    if (!Array.isArray(data) || !data.length) return null;

    const rows = [];
    for (const item of data) {
        if (!item || typeof item !== 'object' || Array.isArray(item)) return null;
        for (const [key, value] of Object.entries(item)) {
            const field = resolveFieldByHeader(key);
            if (!field || value == null) continue;
            if (typeof value !== 'string' && !(typeof value === 'number' &&
                (field === 'index' || field.startsWith('dev_')))) return null;
        }
        const row = normalizeImportedRow(item);
        if (!row.l1_feature && !row.l2_feature) return null;
        for (const field of ['dev_backend', 'dev_frontend', 'dev_ui', 'dev_product']) {
            if (row[field] && (!/^\d+(?:\.\d+)?$/.test(row[field]) || !Number.isFinite(Number(row[field])))) return null;
        }
        row.index ||= String(rows.length + 1);
        rows.push(row);
    }
    return rows;
}
