# 系统测试指引

每次功能更新必须同步相关测试代码和本目录用例。未执行的项目明确写“未验证”，不得以构建成功替代业务验收。

2026-12-24 测试环境部署见[验证报告](report-2026-12-24.md)。运行 `node --test frontend/tests/featureList.test.js` 验证清单解析。浏览器回归使用 `BROWSER_ATTENDANCE_FIXTURE=1` 和全新的隔离服务，执行 `node scripts/test-local-fixes-ui.cjs`。两个地址均须使用本机回环地址，业务请求转入临时库。

2.1.4 发布见[更新日志](../../updates/2.1.4.md)与[生产验证](report-2026-12-25.md)。迁移 `20261224_0001` 对已有 LONGTEXT 的库跳过改列。

2.1.3 发布范围与测试见 [版本说明](../../updates/2.1.3.md) 和 [验证报告](report-2026-12-08.md)；重点回归 L0 奖励预览、任务弹窗及会议 MCP。

2.1.2 当日早会考勤及发布见 [工作记录](../../milestone/2026-11-24.md) 和 [当日测试报告](report-2026-11-24.md)。后端运行 `tests/test_daily_attendance_roster.py`；浏览器使用 `BROWSER_ATTENDANCE_FIXTURE=1` 启动本机隔离 fixture，再运行 `node scripts/test-daily-attendance-ui.cjs`。模拟总结，无真实 LLM 或业务扣款。

2.1.1部署见 [2026-11-17 测试报告](report-2026-11-17.md)，当时迁移头为 `20261117_0001`。

上次2.1.0生产部署见 [2026-11-07 测试报告](report-2026-11-07.md)，功能反馈全量浏览器记录见 [2026-10-22 测试报告](report-2026-10-22.md)，用例见 [回归用例](cases.md)；历史报告保留，不将以前的结果当作本轮重跑。

## 环境与安全

1. 先读 `.agent/workflows/project-index.md`，核对分支、工作区改动和任务边界。
2. Python 必须使用 `/opt/miniconda3/envs/punkrecord/bin/python`，先打印 `sys.executable` 核实。禁止系统 Python。
3. 自动化默认使用隔离 SQLite。不得将清空表、造数、并发测试指向开发业务库或生产库。
4. 测试凭证、地址、密钥通过忽略的 `.env` 或环境变量传入；不得写进用例、截图或提交记录。SQL 日志应隐藏参数。
5. 数据迁移先备份，再检查迁移结果。不得自动回滚删除贝利流水。

## 自动化命令

在 `backend/` 执行：

```sh
/opt/miniconda3/envs/punkrecord/bin/python -c 'import sys; print(sys.executable); assert sys.prefix == "/opt/miniconda3/envs/punkrecord"'
/opt/miniconda3/envs/punkrecord/bin/python -m pytest -q --disable-warnings tests
```

仅维护文档时，至少在仓库根目录运行 `git diff --check`、核对相对链接，并在 `backend/` 运行下列定向测试，校验文档中的 MCP 清单、反馈契约、迁移兼容和文稿解析规则。报告需将本轮结果与之前的全量、构建和浏览器结果分开记录，不将历史结果当作本轮重跑。

```sh
/opt/miniconda3/envs/punkrecord/bin/python -m pytest -q --disable-warnings tests/test_mcp_todo_tools.py tests/test_feedback_regressions.py tests/test_beli_migration.py tests/test_meeting_transcript_import.py
```

考勤触发和工资权限更新还需运行 `tests/test_summary_attendance.py` 与 `tests/test_beli_workflow.py`。前者用内存LLM模拟成功、失败和并发，不调用真实模型；验证总结、考勤和余额的事务一致性。

会议 MCP 更新须运行 `tests/test_mcp_meeting_tools.py`、`tests/test_mcp_todo_tools.py`、`tests/test_summary_attendance.py` 和 `tests/test_daily_attendance_roster.py`。使用真实 MCP JSON-RPC、隔离 SQLite 与合成 Agent Token，模拟模型、ASR 和存储，不上传真实资料或写业务库；部署开发后再核对 `mcp-info` 与 `tools/list` 的 47 个工具。

在 `frontend/` 执行 `npm run build`。构建产物用于验证，不提交 `dist/`。

MySQL 行锁并发验证：在本地开发 MySQL、账号具有临时建库权限时，执行：

```sh
PUNKRECORD_MYSQL_TESTS=1 /opt/miniconda3/envs/punkrecord/bin/python -m pytest -q tests/test_beli_mysql.py
```

此测试只创建随机 `punkrecord_test_*` 数据库并在结束时删除。默认跳过；权限不足也会明确跳过，不代表通过并发验证。禁止通过真实业务库造数规避限制。

## 浏览器验证

1. 保持开发前端运行；另一个终端在 `backend/` 启动 `/opt/miniconda3/envs/punkrecord/bin/python tests/browser_fixture.py`，确认临时服务 `/__fixtures` 返回200后再执行浏览器脚本，避免初始化期间连接失败。此端点只属于本机临时服务，不得开放到真实业务服务。
2. 等临时服务就绪，根目录执行 `node scripts/test-planning-ui.cjs`。
3. 脚本使用已有 Playwright 和 Chromium；不同机器通过 `PLAYWRIGHT_MODULE`、`PLAYWRIGHT_CHROMIUM` 配置安装路径，不自动安装依赖。
4. `FRONTEND_TEST_URL` 指向开发前端；`BROWSER_FIXTURE_URL` 指向本机临时服务。所有浏览器 API 请求转发至临时 SQLite，不写入开发业务数据。
5. 每次重跑前重启临时服务以重置状态。截图默认放在 `/tmp/punkrecord-ui`，查看桌面与手机截图，检查文字、滚动、弹窗和图片。
6. 测试结束停止临时服务；开发前后端应保持运行。当前会话生成的临时凭证不可用于真实账号。
7. 反馈修复使用 `node scripts/test-feedback-ui.cjs`，覆盖金额、商品、分页、会议导入和员工选择；与原UI脚本分开启动全新临时服务，避免残留造数影响断言。截图同样放在 `/tmp/punkrecord-ui`。
8. `test_result/` 是被忽略的本地反馈，不是测试依赖；用例中只能生成合成 DOCX/PDF，不得提交用户反馈原件或截图。
9. 第三轮反馈执行 `node scripts/test-feedback-layout-ui.cjs`，同样使用全新临时服务；覆盖1440/1330/390px长文本、图片预览、阶段备注规范化/422恢复、Bug共享分页及URL历史。仅图片下载响应使用合成PNG，业务API仍走隔离SQLite；不向真实存储上传图片。截图为 `/tmp/punkrecord-ui/feedback3-*.png`。
10. 待办详情执行 `node scripts/test-todo-details-ui.cjs`，全新临时服务，覆盖1440/390px描述与备注空态、单字段、旧Bug备注、显式清空、编辑保存刷新、Bug新建/编辑与团队待办同步。接口自动化为 `backend/tests/test_todo_details.py`，截图为 `/tmp/punkrecord-ui/todo-details-*.png`。
11. 员工工资执行 `node scripts/test-employee-salary-ui.cjs`，使用本机临时服务，覆盖1440/390px管理员、非管理员L0和普通员工。L0测试角色只有 `iam.read`，验证只改工资不扩大资料权限；同时验证保存重开、普通员工不读取工资及公开响应无工资。截图为 `/tmp/punkrecord-ui/employee-salary-*.png`，独立 `l0_token` 不得用于真实业务环境。
12. 奖励预览使用 `BROWSER_REWARD_FIXTURE=1` 启动全新本机临时服务，再执行 `node scripts/test-reward-preview-ui.cjs`。使用本机前端地址，在1440/390px核对L0试算、普通员工隐藏、计划调整、旧金额409后重新确认、单次入账、工资缺失及驳回。截图为 `/tmp/punkrecord-ui/reward-*.png`；后端对应 `tests/test_beli_workflow.py`。
13. 任务弹窗防误关使用全新本机临时服务，执行 `node scripts/test-task-editor-ui.cjs`。覆盖待办、工作台、项目详情、开发进度四个入口以及桌面、矮窗口、手机三种视口；断言边距、滚动、误点后草稿保留、取消/关闭和实际创建。截图为 `/tmp/punkrecord-ui/task-editor-*.png`。
14. 合同列表布局使用 `BROWSER_CONTRACT_FIXTURE=1` 启动全新本机临时服务，再执行 `node scripts/test-contract-list-ui.cjs`；在1920/1440/390px验证长名称、列宽、行高、内部滚动、固定表头、大额金额、空态及编辑/附件/分页。截图为 `/tmp/punkrecord-ui/contract-list-*.png`。

## 每次更新的交付记录

- 列出受影响模块及对应 `cases.md` 编号。
- 补充或调整断言，运行相关模块及其上下游回归。
- 涉及余额、库存、权限、审批、迁移的变更必须检查防重、事务回滚及越权。
- 记录通过数量、跳过原因、构建结果、截图位置和未覆盖项。
- 同步项目文档、当日 milestone；仅在用户指定版本时维护对应版本日志。
- MCP 工具新增或移除时，同步 `backend-api.md` 的工具清单和总数；`test_mcp_todo_tools.py` 会对照实际注册结果校验文档，防止章节清单遗漏。

## 授权生产部署的验收

- 对应 `RELEASE-02/03`：部署前核对本地/GitHub/生产提交、生产补丁与依赖差异；先备份数据库、配置、源码/补丁、PM2及前端，确认可用空间。敏感备份放私有目录，禁止提交。
- 在停写窗口取得一致性SQL备份和历史记录摘要，再迁移；核对Alembic版本、期初余额、策略实际启用日及无追溯奖励/考勤，不能用测试数据写生产验证。
- 2.1.1对应 `RELEASE-04`：迁移 `20261117_0001` 前后余额、工资、假期、流水、考勤和策略摘要不变；旧有效会议仅在已有考勤日期冻结名单，未结算日期不补快照；重启后台后再次核对无意外冲正。
- 2.1.2对应 `RELEASE-05`：核对Caddy实际路由、8086停用和单实例；停写备份后 `20261124_0001` 仅新增名单表和启用日。确认次日启用、迁移不回填，观察至少一个后台周期并对比存量考勤、贝利流水与余额。
- 2.1.3对应 `RELEASE-06`：沿用 `20261124_0001`、不跑迁移。备份后核对生产补丁和历史数据摘要；验证47个 MCP 工具、只读贝利预览权限、旧哈希资源兼容和桌面/手机入口。会议写入及模型调用仅在隔离环境测试。
- PM2启动后先等待health就绪再验公网，不把重启窗口502当业务结论，也不忽略持续502；遇错先查启动日志。只操作本项目进程，不全局升级PM2或重启其他服务。
- 验证公网12项认证只读接口、匿名401、MCP初始化及完整工具清单，校验新资源哈希和MIME；真实浏览器覆盖1440/390px登录和受保护深链接，截图只保留不含业务资料的登录页。
- 使用现有Agent Token进行MCP实调时，仅选只读工具并注明last-used审计更新；无可用Token时不创建生产测试Token，明确“业务工具未实调”。JWT认证读取不得被描述为已测试真实密码登录。
- 迁移通过不代表完成MySQL竞争测试；无隔离建库权限时仍记录跳过。外部ASR/LLM质量、真实存储写入及新余额/订单写入不能因只读冒烟通过而宣称已验证。

*最后更新：2026-12-25*
