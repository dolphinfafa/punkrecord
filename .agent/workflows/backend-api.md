# 后端架构与 API 接口

## 2026-12-24 测试环境接口变更

- 请假批准和驳回在行锁下核对最新状态。已经处理的申请对有权审批者返回 HTTP 409，`message` 包含实际结果。站内通知随审批事务保存，微信发送在成功提交后执行，通道失效时另开事务写入补发队列。
- 会议纪要接口要求转写至少一段正文有效。没有分段时，`prompt` 必须含本次手填记录。纯空白提示词、仅有预设或引用历史而无本次内容会被拦截。校验失败时不产生生成标识，不结算考勤。
- `POST /api/v1/ai/chat` 仍返回 `data.text`，默认要求模型输出含 `features` 数组的 JSON 对象。模型报告长度截断时返回 502，提示分批生成。
- 项目阶段 PATCH 继续通过 `deliverables` 保存合同。测试库已升级到 `20261224_0001`，确认列类型为 `LONGTEXT`。其他环境需独立核对和迁移。

## 2.1.3 贝利预览与会议 MCP

- L0可只读试算任务奖励，批准时锁内重算校验最后确认的金额；不会更新历史奖励或暴露工资。现有接口兼容省略 `expected_amount` 的旧客户端。
- 会议基本信息新增受控 PATCH，MCP 新增4个工具、共47个。纪要生成沿用早会名单确认，收到持久化成功事件之后才向 MCP 返回正文。无数据库迁移。

## 2.1.2 当日早会考勤

- `GET /meeting/records/{id}/attendance-roster`：需要 `meeting.write`；启用时返回 `day/version/settled_version/people/needs_confirmation`。只列在职应到员工，保存后有人停用时返回 `needs_confirmation:true`，须重新保存；转录命中仅作为 `suggested_present` 提示。未启用返回 `enabled:false`。
- 同路径 `PUT` 提交当前 `version` 和完整 `people:[{user_id,status}]`，状态仅接受 `present/absent`。非应到、漏人、重复项拒绝；全员缺席附 `confirm_all_absent:true`；版本冲突返回409。不产生贝利流水。
- 已启用早会的 `POST .../summarize` 必须携带 `attendance_roster_version`；保存总结前再次核对名单及同日最新请求。成功时事务提交考勤差额和总结；旧日期和非早会不要求名单，旧日期不重算。MCP仍为43个工具。
- `GET /beli/attendance` 的当日统计不列停用员工；历史结算记录保留。后台不为停用员工产生新扣款或自动冲正，L0仍可显式作废历史扣款。

## 2.1.1 总结考勤与工资编辑

- `POST /meeting/records/{id}/summarize`：请求时捕获参会员工ID，完整非空SSE总结成功后，将总结、考勤快照与差额流水原子保存；失败保留旧结果。只允许最新发起的请求保存。创建、ASR、文稿/说话人编辑和归档不结算；后台仅使用已确认快照。
- `GET /iam/compensation-access` 的 `allowed` 现允许管理员或L0；`GET/PUT /iam/users/{id}/salary` 同步该规则，旧专用接口保留兼容。
- `PATCH /iam/users/{id}` 新增可选 `basic_salary`，仅管理员或L0可写；只改工资不要求额外 `iam.write`，涉及其他资料仍校验原有 `iam.write`，不扩大L0的资料权限。正数、最多两位小数和12位总数字；省略不变，显式null不能清空。与资料同事务保存、审计不记录工资数值；普通用户不能通过该字段越权，响应仍不返回工资。
- `/beli/attendance` 的重名提示读取最近确认快照，不再随编辑中的名单变化；MCP数量仍为43，公开响应不增加工资字段。新增迁移 `20261117_0001`；开发已验证，2026-11-17按授权部署生产并通过认证读取、三类工资读取权限及MCP清单验收，结果见当日测试报告。

## 2.1.0 待办备注兼容

- `_enrich_todo` 统一个人、团队、详情、项目Bug及相关写入响应：仅当顶层 `notes` 为null，且 `link.type=bug` 或标签含bug时，读取字符串类型的 `link.notes` 作为响应备注。不迁移或回写数据库；显式空串优先，非Bug元数据不作备注处理。
- `PATCH /todo/{id}` 的描述/备注：省略或null保持原值，空串明确清空。前端普通待办与Bug编辑均遵循该契约。
- 当时MCP工具仍为43个，已有待办/Bug读取复用上述REST响应，无需新增工具。ASR凭证只从环境提供。

## 2026-10-22 阶段备注校验补漏

- 实际阶段更新路由使用 `StageStatusUpdate`，其 `deliverables` 现与 `ProjectStageUpdate` 一致复用 `PlainText`：纯空白返回422，有内容时去首尾空白并保留内部空格和换行。
- 空串仍可清空；省略或null不改已有值。`feature_list`等结构化文本、阶段状态规则与响应结构不变，不新增迁移或MCP工具。

## 2026-10-21 开发反馈修复

- 普通文本显式使用 `NonBlankText` / `PlainText`：过滤首尾空白，保留内部空格、换行。必填文本不能空白或显式 null；PATCH 省略不变。选填文本允许原有空串/null 清空，但不接受纯空格；不对密码、账号、枚举及特殊格式字段做全局处理。
- `/beli/ledger`、`/beli/rewards`、`/beli/orders` 增加可选 `paginated=true`，返回 `{items,total,page,page_size}`；默认仍返回数组，兼容现有客户端。`/beli/attendance` 保持对象并增加总数、页大小、`starts_on`、`policy_active`。
- 贝利调整金额为 0 明确返回原因；金额及价格最多两位小数、最大绝对值 `9999999999.99`，价格必须为正。假期调整受流水天数字段约束，最大绝对值 `99999999.5`，仍以 0.5 天为单位。
- 无员工使用的职位删除前，同一事务清理职位权限关联；有员工使用时仍拒绝删除。
- MCP 工具数量保持 43，已有待办写入和会议读取/文稿导入工具继续复用 REST 校验与新增响应字段。

## 2026-10-16 开发环境接口变更

- 新建待办及批量开发任务要求 `due_at`；`estimated_hours` 默认 0，允许非负数、最多两位小数。PATCH允许省略但不能显式清空；带时区的截止时间归一化到上海时间。
- `GET /api/v1/project/projects/{id}/bugs`：标题子串查询与分页，参数 `title/page/page_size/status/agent_status/developer/tester`，返回 `{items,total}`。
- 功能清单同步新增任务时需要 `{due_at,estimated_hours?}` 默认计划，工时省略为 0；重复同步保留既有任务身份与状态，不删除其他任务或Bug。
- 0 工时不阻止任务验收，不创建贝利审核。规则生效后完成的任务补录正数工时自动入队；生效前已完成或缺少可靠提交/完成时间的任务不追溯。未发奖任务归零时保留奖励记录并设为 `excluded`，恢复正数后回到 `pending`；已发奖必须先重开冲销。审核接口不接受以修改审核工时绕过退出状态。
- 请假原 `/todo/leaves` 路径兼容保留，但内部不创建或更新Todo；历史请假待办不再进入普通列表，旧状态操作拒绝写入。旧用户余额调整与假期重置接口不再接受写入。
- 历史待验收任务缺少 `submitted_at` 时拒绝直接验收，执行人需撤回并重新提交；不得用审核时间伪造提交时间。
- `GET /iam/compensation-access` 返回工资维护资格；2.1.1起允许管理员或L0，兼容 `GET/PUT /iam/users/{id}/salary`，员工编辑也可提交工资。工资不进入公开用户响应、贝利响应或MCP。

新增 `/api/v1/beli`，所有接口要求有效账号，非L0只能查看自己的信息：

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/accounts`、`/ledger?user_id=&page=` | 员工余额、假期与流水 |
| POST | `/accounts/{user_id}/adjust` | L0手动调整，传入金额/天数、原因和UUID请求键 |
| GET / POST | `/rewards`、`/rewards/{todo_id}/review` | 独立奖励列表和L0审核；支持改工时、日期、重要级 |
| POST | `/rewards/{todo_id}/preview` | L0只读试算；可选传入 `estimated_hours`、`due_at`（日期）、`priority`，返回 `data.estimated_amount`（两位小数字符串） |
| GET / PUT | `/calendar`、`/calendar/{date}` | 节假日、调休维护 |
| GET / POST | `/attendance`、`/attendance/{id}/void` | 日考勤与L0扣款作废 |
| GET / POST / PUT | `/products`、`/products/{id}` | 商品查询、创建、编辑和上下架 |
| GET / POST | `/products/{id}/image` | 带认证的商品图片查看和上传 |
| GET / POST | `/orders` | 兑换记录与兑换申请 |
| POST | `/orders/{id}/action` | 批准、拒绝、取消、发货 |

- 奖励预览：L0列表的 `pending`/`rejected` 项包含 `estimated_amount`、`preview_error`，不能计算时预计金额为 `null`。非L0响应不含两字段，直接请求预览返回403；`amount` 仍为实际金额。预览不写入任务、审核、余额或流水，不返回工资及结算快照。
- Web批准时提交最后显示的 `expected_amount`。服务端加锁后重算，若金额不同则返回409且不写入，客户端刷新预览等待再次确认。旧客户端可省略该字段；驳回仍使用原规则。

MCP `create_todo`、`create_bug`要求截止日期，预计工时默认 0；`update_todo`允许将工时设置为 0。新增 `search_project_bugs` 返回分页结果及图片URL；新增 `list_leaves_to_review`、`approve_leave`、`reject_leave` 独立请假审批工具。

> 本文档描述后端服务的架构设计和所有 API 端点。属于 `project-index.md` 的子文档。

---

## 1. 后端架构

入口文件：`backend/app/main.py`

- 使用 FastAPI 框架，所有路由注册在 `/api/v1` 前缀下
- 启用 CORS 中间件（允许跨域）
- 请求日志中间件（记录每次请求的方法、路径、耗时）
- 统一异常处理（`AtlasException` + 通用异常捕获）
- 启动时初始化数据库（`create_db_and_tables`）

### 路由模块

| 文件 | 路由前缀 | 职责 |
|------|----------|------|
| `auth.py` | `/api/v1/auth` | 认证（登录、登出、当前用户） |
| `iam.py` | `/api/v1/iam` | 组织管理（用户、部门、职位、权限、实体） |
| `todo.py` | `/api/v1/todo` | 任务管理（任务、请假） |
| `beli.py` | `/api/v1/beli` | 独立账户、奖励审核、早会考勤、日历、商城和兑换 |
| `contract.py` | `/api/v1/contract` | 合同管理（合同、对手方、付款计划） |
| `project.py` | `/api/v1/project` | 项目管理（项目、阶段、成员、任务、导出） |
| `finance.py` | `/api/v1/finance` | 财务管理（账户、交易、发票、报销、Excel 导出） |
| `ai.py` | `/api/v1/ai` | AI 能力（对话、流式响应） |
| `kb.py` | `/api/v1/kb` | 企业大脑（文档管理、RAG 对话、语义搜索） |
| `meeting.py` | `/api/v1/meeting` | 会议记录（音频上传、ASR 转写、Word/PDF 文稿导入、AI 总结、归档） |
| `changelog.py` | `/api/v1/changelog` | 版本更新日志（CRUD，L0 权限控制） |
| `wechat_notify.py` | `/api/v1/wechat-notify` | 微信通知绑定、偏好、入站消息执行、离线队列补发 |
| `mcp_server.py` | `/api/v1/mcp` | MCP 服务（Streamable HTTP，FastMCP），AI 客户端直连 |

路由文件位于 `backend/app/api/` 目录。

---

## 2. API 接口清单

### 认证模块

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/v1/auth/login` | 用户登录（返回含 `profile_completed`/`must_change_password` 状态） |
| POST | `/api/v1/auth/logout` | 用户登出 |
| GET | `/api/v1/auth/me` | 获取当前用户信息（含档案完善和密码状态） |
| POST | `/api/v1/auth/complete-profile` | 首次登录完善档案 + 设置新密码 |
| POST | `/api/v1/auth/change-password` | 修改密码（需验证原密码） |

### 组织管理（IAM）

| 方法 | 路径 | 说明 |
|------|------|------|
| GET/POST/PATCH/DELETE | `/api/v1/iam/job-titles` | 职位 CRUD |
| GET/PUT | `/api/v1/iam/job-titles/{id}/permissions` | 职位权限查询/设置 |
| GET | `/api/v1/iam/permissions` | 获取所有权限列表 |
| GET/POST/PATCH/DELETE | `/api/v1/iam/departments` | 部门 CRUD |
| POST | `/api/v1/iam/users` | 创建用户 |
| GET | `/api/v1/iam/users` | 用户列表 |
| GET/PATCH | `/api/v1/iam/users/{user_id}` | 用户详情/更新（含档案字段） |
| POST | `/api/v1/iam/users/{user_id}/reset-password` | 管理员重置用户密码（默认 `punkrecord123`） |
| POST | `/api/v1/iam/users/{user_id}/reset-leave-balances` | 已停用，返回400；改用独立贝利调整 |
| POST | `/api/v1/iam/users/reset-leave-balances` | 已停用，返回400；改用独立贝利调整 |
| POST | `/api/v1/iam/users/{user_id}/id-card-image` | 上传身份证图片（JPG/PNG/WebP） |
| POST | `/api/v1/iam/users/{user_id}/resume` | 上传简历（PDF） |
| GET | `/api/v1/iam/users/{user_id}/files/{filename}` | 下载用户文件（需认证，前端须用 axios+blob） |
| GET | `/api/v1/iam/entities` | 实体列表 |
| GET/POST | `/api/v1/iam/our-entities` | 我方实体 |
| GET | `/api/v1/iam/org-chart` | 组织架构图 |
| GET/POST/PATCH/DELETE | `/api/v1/iam/beli-rules` | 历史规则兼容接口，不再参与任务奖励结算；前端入口移除 |

### 任务管理（Todo）

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/v1/todo` | 创建任务（支持 `link` 关联项目 + `dev_type`，见下方扩展说明） |
| GET | `/api/v1/todo/my` | 我的任务列表 |
| GET | `/api/v1/todo/team` | 团队任务列表（支持 `reviewed_by_user_id` 过滤） |
| GET | `/api/v1/todo/badge-counts` | 侧边栏角标计数：`{my_active(我的 open+in_progress), team_pending_review(待我审核的 pending_review)}` |
| GET/PATCH | `/api/v1/todo/{todo_id}` | 任务详情/更新 |
| POST | `/api/v1/todo/{todo_id}/status` | 任务状态变更 |
| POST | `/api/v1/todo/{todo_id}/block` | 阻塞任务。`blocked_reason` 走**请求体**（兼容 query），必填 |
| POST | `/api/v1/todo/{todo_id}/dismiss` | 忽略任务。`dismiss_reason` 走**请求体**（兼容 query），可选 |
| POST | `/api/v1/todo/{todo_id}/images` | 上传任务图片 |
| GET | `/api/v1/todo/{todo_id}/images` | 列出任务全部图片（含 `download_path`） |
| GET | `/api/v1/todo/images` | 按 `todo_id` 或 `title`（任务名精确匹配）定位图片；同名多个返回候选列表 |
| GET | `/api/v1/todo/{todo_id}/images/{image_id}/download` | 下载任务图片 |
| DELETE | `/api/v1/todo/{todo_id}/images/{image_id}` | 删除任务图片 |

> **路由顺序**：字面量 `/todo/images` 必须声明在 `/todo/{todo_id}` 之前，否则会被 UUID 路径参数捕获。

**任务字段（v2.0.2 增补，2026-06-24）**：
- `description`（描述）：列类型 **`TEXT`**，上限 **1 万字符**（原 `varchar(255)`）；`TodoCreate`/`TodoUpdate` 加 `max_length=10000` 校验。
- `notes`（备注）：独立字段，列类型 `TEXT`，上限 2000 字符；create/update/response 全支持。2.1.0起Bug表单同步写入此字段，旧 `link.notes` 仅按本文兼容规则补齐响应。
- ⚠️ 生产部署需手动 ALTER（`AUTO_CREATE` 只建新表不改列）：`ALTER TABLE todo_item MODIFY COLUMN description TEXT NULL;` 与 `ALTER TABLE todo_item ADD COLUMN notes TEXT NULL;`（迁移文件 `20260624_0001_todo_desc_text_and_notes.py`）。

**AI Agent 工作流**：AI 修复状态存储在 `TodoItem.link.agent_status` 字段（值为 `ai_fixing` / `ai_fixed`），与 `todo.status` 完全解耦。AI 只需关注 `agent_status`，不改变任务本身的状态。

**任务图片返回规范（v2.0.5，2026-07-13）**：创建/详情/列表返回前统一规范化 `link.todo_images`，剥离内部 `stored_name`，补齐 `download_path`。前端创建待办后可直接在详情中看到已上传图片，不再只显示文件名或缺少图片元数据。v2.0.6 起 MCP 返回会在图片元数据中补 `api_download_url`/`download_url`，并标记 `requires_auth=true`；客户端下载 URL 时需携带调用 MCP 时同一个 `Authorization: Bearer pat_xxx`。

**PATCH `/api/v1/todo/{todo_id}` 扩展字段**：
- `link`（dict）：合并更新任务的 link JSON 字段（如 `{"agent_status": "ai_fixed"}`），不会覆盖已有键
- `assignee_user_id`（int）：更新任务的执行人

**POST `/api/v1/todo` 项目关联扩展**（便于 AI Agent 一次创建项目任务）：
- `link.project_id` 或 `link.project_name`：解析项目后将任务设为 `source_type=PROJECT_TASK`、`source_id=project_id`，出现在该项目任务列表；`project_name` 需精确匹配，同名多个时报错要求改用 `project_id`；关联后调用 `sync_project_progress` 同步项目进度
- `link.dev_type`：任务类型（`dev_backend`/`dev_frontend`/`dev_ui`/`dev_product`/`other`），校验后写入 `tags` 与 `link.dev_type`，与项目页任务一致

**团队任务访问规则**：显示所有负责人不是当前用户的任务（`assignee_user_id != current_user`）。支持 `reviewed_by_user_id` 查询参数按审核人过滤，前端默认传当前用户 ID。

**通知安全规则**：所有状态变更端点（submit/approve/reject/block/reopen/updateStatus）中的通知调用（`_notify_user`/`_notify_manager`）均用 try/except 包裹，通知失败时 rollback 但不影响主操作响应。删除任务时的通知记录清理（`_delete_todo_and_notifications`）同样受 try/except 保护。

**编辑权限规则**：`_can_access_todo()` 检查 `assignee_user_id`、`creator_user_id`、`reviewed_by_user_id`、直属上级四个维度，前端 `canEditTodo()` 同步一致。

### Agent Token 管理

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/v1/auth/agent-tokens` | 生成 Agent Token（名称、有效期）。Token 仅创建时返回明文 |
| GET | `/api/v1/auth/agent-tokens` | 列出当前用户的所有 Agent Token（token 仅显示 preview） |
| DELETE | `/api/v1/auth/agent-tokens/{token_id}` | 删除 Agent Token |

**Agent Token 认证**：请求头 `Authorization: Bearer pat_xxx`，后端识别 `pat_` 前缀后查表验证，映射到对应用户，权限与该用户一致。Token 过期或删除后立即失效。

#### 请假相关

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/v1/todo/leaves` | 提交请假 |
| GET | `/api/v1/todo/leaves/my` | 我的请假记录 |
| GET | `/api/v1/todo/leaves/team/pending` | 在职 L0 查看全部待审批请假，其他主管查看直属下属 |
| POST | `/api/v1/todo/leaves/{id}/approve` | 批准独立请假单、扣假期并记录流水，重算相关早会 |
| POST | `/api/v1/todo/leaves/{id}/reject` | 驳回独立请假单，不改动 TodoItem |

### 合同管理

| 方法 | 路径 | 说明 |
|------|------|------|
| POST/GET/PATCH | `/api/v1/contract/counterparties` | 对手方 CRUD（含编辑） |
| POST/GET | `/api/v1/contract/contracts` | 合同创建/列表。`contract_no` 可选，缺省时后端自动生成 `CNT-<毫秒时间戳>-<随机>`（与前端页面 `CNT-<Date.now()>` 规则一致） |
| GET/PATCH | `/api/v1/contract/contracts/{id}` | 合同详情/更新 |
| POST | `/api/v1/contract/contracts/{id}/submit` | 提交合同 |
| GET | `/api/v1/contract/contracts/{id}/payment-plans` | 付款计划 |
| GET/POST | `/api/v1/contract/contracts/{id}/attachments` | 合同附件列表/上传。仅支持 PDF 和图片，单文件最大 20MB，元数据存入 `contract.attachments` JSON，文件存储在 `contract-attachments` bucket/目录 |
| GET | `/api/v1/contract/contracts/{id}/attachments/{attachment_id}/view` | 查看合同附件（PDF/图片 inline） |
| GET | `/api/v1/contract/contracts/{id}/attachments/{attachment_id}/download` | 下载合同附件 |
| DELETE | `/api/v1/contract/contracts/{id}/attachments/{attachment_id}` | 删除合同附件并清理文件 |

### 项目管理

| 方法 | 路径 | 说明 |
|------|------|------|
| POST/GET | `/api/v1/project/projects` | 项目创建/列表 |
| GET/PATCH/DELETE | `/api/v1/project/projects/{id}` | 项目详情/更新/删除 |
| GET | `/api/v1/project/projects/{id}/stages` | 阶段列表 |
| PATCH | `/api/v1/project/projects/{id}/stages/{stage_id}` | 更新阶段，实际请求Schema为 `StageStatusUpdate`；备注/交付物 `deliverables` 执行普通文本校验。**阶段须按序推进**：将某阶段置 `in_progress`/`done` 前，其所有前序阶段必须为 `done` 或 `skipped`，否则400拒绝；跳过须显式置 `skipped` |
| POST/GET/DELETE | `/api/v1/project/projects/{id}/attachments` | 项目附件 |
| POST/GET/DELETE | `/api/v1/project/projects/{id}/members` | 项目成员 |
| GET | `/api/v1/project/projects/{id}/todos` | 项目任务列表 |
| POST | `/api/v1/project/projects/{id}/todos/{todo_id}/assign` | 分配任务 |
| POST | `/api/v1/project/projects/{id}/todos/{todo_id}/plan` | 计划任务 |
| POST | `/api/v1/project/projects/{id}/todos/batch-assign` | 批量分配 |
| DELETE | `/api/v1/project/projects/{id}/todos/{todo_id}` | 删除项目任务 |
| DELETE | `/api/v1/project/projects/{id}/todos` | 清空项目任务 |
| POST | `/api/v1/project/projects/{id}/sync-dev-tasks` | 同步开发任务 |
| POST | `/api/v1/project/projects/{id}/generate-dev-tasks` | AI 生成开发任务 |
| GET | `/api/v1/project/projects/{id}/contract-context` | 合同上下文 |
| GET | `/api/v1/project/projects/{id}/acceptance-report/download` | 下载验收报告 |
| POST | `/api/v1/project/export_quote_excel` | 导出报价单 |
| GET | `/api/v1/project/feature-list-template` | 下载功能清单模板（带样式 Excel） |
| POST | `/api/v1/project/export-feature-list-excel` | 导出功能清单 Excel（带样式） |
| POST | `/api/v1/project/export-contract-docx` | 导出合同文档 |

### 财务管理

| 方法 | 路径 | 说明 |
|------|------|------|
| POST/GET/PATCH | `/api/v1/finance/accounts` | 账户 CRUD |
| POST/GET/PATCH | `/api/v1/finance/transactions` | 交易记录 CRUD（支持全字段编辑，编辑后自动重算关联合同 pending_amount） |
| POST | `/api/v1/finance/transactions/{id}/void` | 作废交易（`voided=true`，仍展示但不计入账户余额，同步回退关联合同 pending_amount） |
| POST | `/api/v1/finance/transactions/{id}/unvoid` | 恢复已作废交易 |
| DELETE | `/api/v1/finance/transactions/{id}` | 删除已作废交易（仅 `voided=true` 可删除，正常交易需先作废） |
| GET | `/api/v1/finance/transactions` | 交易列表（支持 `date_from`/`date_to` 日期筛选 + `status` 状态筛选：unreconciled/completed/reconciled/voided，voided 独立、其余排除作废） |
| GET | `/api/v1/finance/transactions/export` | 导出交易记录 Excel（支持日期和状态筛选；Content-Disposition 使用 ASCII fallback + UTF-8 URL 编码文件名，避免中文文件名响应头报错） |
| POST/GET | `/api/v1/finance/invoices` | 发票 |
| POST/GET | `/api/v1/finance/reimbursements` | 报销 |

### AI 能力

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/v1/ai/chat` | AI 对话（功能清单生成等） |
| POST | `/api/v1/ai/chat-stream` | AI 流式对话（合同起草等） |

> 当前默认 LLM 配置为 OpenAI 兼容网关 `https://ark.cn-beijing.volces.com/api/v3` 上的 豆包 Seed 2.1 Lite（`doubao-seed-2-1-lite-260915`）。旧客户端传入的 model_name 仍可接收，实际调用由服务端统一选择模型。

### 企业大脑（Knowledge Base）

| 方法 | 路径 | 权限 | 说明 |
|------|------|------|------|
| POST | `/api/v1/kb/documents/upload` | kb.write | 上传文档（multipart） |
| GET | `/api/v1/kb/documents` | kb.read | 文档列表（分页+筛选） |
| GET | `/api/v1/kb/documents/{id}` | kb.read | 文档详情 |
| PATCH | `/api/v1/kb/documents/{id}` | kb.write | 更新元数据 |
| DELETE | `/api/v1/kb/documents/{id}` | kb.write | 删除文档 |
| GET | `/api/v1/kb/documents/{id}/download` | kb.read | 下载原始文件 |
| POST | `/api/v1/kb/documents/{id}/reprocess` | kb.write | 重新解析 |
| GET | `/api/v1/kb/tags` | kb.read | 获取所有标签 |
| POST | `/api/v1/kb/conversations` | kb.write | 创建对话 |
| GET | `/api/v1/kb/conversations` | kb.read | 对话列表 |
| GET | `/api/v1/kb/conversations/{id}/messages` | kb.read | 对话消息 |
| DELETE | `/api/v1/kb/conversations/{id}` | kb.write | 删除对话 |
| POST | `/api/v1/kb/chat` | kb.write | RAG 对话（SSE 流式）。Body 字段为 **`message`**（非 `query`） |
| POST | `/api/v1/kb/search` | kb.read | 语义搜索。Body `{query, top_k, tags?}` |

> **嵌入服务降级**：`/kb/search`、`/kb/chat` 依赖嵌入服务（`embedding_service`，需 `GEMINI_API_KEY`）。未配置时 search 返回 `{results:[], available:false, message:...}`、chat 返回 `data:{"error":...}`，均不抛 500。（向量库重建/接入 LiteLLM 为后续事项。）

### 会议记录（Meeting）

| 方法 | 路径 | 权限 | 说明 |
|------|------|------|------|
| POST | `/api/v1/meeting/records` | meeting.write | 表单创建会议，支持 `title/meeting_type/meeting_date`；multipart 的 `file` 音频与 `transcript_file` 文稿二选一；文稿解析失败不残留会议或分段，创建不触发考勤 |
| GET | `/api/v1/meeting/employees` | meeting.write | 在职员工最小目录，仅返回 `id/display_name/username`，不要求 iam.read，不返回工资等隐私 |
| GET | `/api/v1/meeting/transcript-template` | meeting.write | 下载动态生成的 DOCX 文稿模板 |
| POST | `/api/v1/meeting/records/{id}/upload-audio` | meeting.write | 为无音频会议上传音频并触发 ASR；音频会统一归一化为 16k 单声道 mp3。大文件/长音频按大小或 45 分钟时长切片，切片间保留 12 秒重叠并在合并转录段时去重，避免边界漏字与时间轴错位 |
| POST | `/api/v1/meeting/records/{id}/retranscribe` | meeting.write | 对已有音频重新转写；新 ASR 成功后才替换旧分段，失败时保留旧转写 |
| POST | `/api/v1/meeting/records/{id}/upload-transcript` | meeting.write | 上传已识别好的 Word `.docx` 或 PDF 文稿（最大 20MB）并导入转写分段；支持 `讲话人1：内容`、`Speaker 1: 内容`、`张三：内容`、带时间码格式，以及 `讲话人1  00:20` 后下一行跟正文的录音文稿格式；导入成功会替换旧分段、更新说话人映射、自动同步参会人员、清空旧纪要并置为 transcribed |
| PATCH | `/api/v1/meeting/records/{id}/attendees` | meeting.write | 更新参会人员列表（兼容旧客户端；Web 前端 v2.0.7 起不再手动编辑参会人员，改由转写分段实际使用的说话人自动同步） |
| GET | `/api/v1/meeting/records` | meeting.read | 会议列表（支持 `search` 参数搜索标题和参会人） |
| GET | `/api/v1/meeting/records/{id}` | meeting.read | 会议详情 |
| PATCH | `/api/v1/meeting/records/{id}` | meeting.write | 只更新传入的标题、类型、ISO日期；已归档会议不可修改，已有纪要或旧考勤快照时不移动日期/类型。不会触发考勤 |
| DELETE | `/api/v1/meeting/records/{id}` | meeting.write | 删除会议；先数据库批量删除转写分段并 flush，再删除会议主记录，避免 MySQL 外键顺序导致 500 |
| GET | `/api/v1/meeting/records/{id}/status` | meeting.read | 轮询 ASR 状态 |
| GET | `/api/v1/meeting/records/{id}/transcript` | meeting.read | 获取转写分段 |
| PATCH | `/api/v1/meeting/records/{id}/transcript` | meeting.write | 批量更新分段文本和说话人。默认兼容旧模式（仅更新已有分段）；传 `replace=true` 时按提交的完整 `segments` 列表整体替换，支持新增分段、插入行、删除行和重排 `segment_index`，保存后返回最新分段列表和会议详情，并自动同步参会人员 |
| PUT | `/api/v1/meeting/records/{id}/speakers` | meeting.write | 更新 `speaker_mapping`，可选 `speaker_user_mapping: {speaker_id: UUID或null}`；ID绑定员工、null明确外部人员。旧客户端省略时保留未改名绑定。按实际使用的分段同步参会人员及幂等考勤；替换文稿清理旧绑定，ASR成功时同时清理旧姓名和身份映射 |
| POST | `/api/v1/meeting/records/{id}/summarize` | meeting.write | SSE 生成纪要；支持 `prompt`/`previous_meeting_id`/`attendance_roster_version`。转写进行中返回409；仅完整非空内容成功保存后发送 `{"saved":true,"status":"summarized"}` 再发送 `[DONE]`，失败发送 `error`；现有 Web 仍读取 `text` 增量。MCP 传 `require_confirmed_attendance:true` 以禁止旧式推断考勤 |
| POST | `/api/v1/meeting/records/{id}/archive` | meeting.write | 归档到企业大脑 |
| GET | `/api/v1/meeting/records/{id}/audio` | meeting.read | 下载/播放音频 |

**文稿时间与身份规则（2026-10-21）**：
- 有时间码时使用文稿时间；缺少起点时从上一段结尾继续，缺少有效终点时按文本长度估算，`start_time/end_time` 返回浮点数而非 null。估算时间不是音频对齐结果；没有音频和原始时间码时，不生成会议总时长。
- 替换文稿成功后，`speaker_mapping` 使用新文稿解析的姓名，`speaker_user_mapping` 重置为空；ASR 成功后两个映射都清空，必须重新确认姓名与员工身份，避免旧姓名通过兼容匹配误计考勤。解析或转写失败保留原分段与映射。

**会议转写编辑规则（v2.0.7，2026-08-17）**：
- 前端编辑转写文本、新增讲话人、切换说话人、插入/删除行后，统一通过 `PATCH /transcript` 的 `replace=true` 模式保存完整分段列表。
- `TranscriptSegmentUpdate.id` 允许为空或临时字符串；后端仅当其为有效 UUID 且属于当前会议时更新原分段，否则创建新分段，避免前端插入行触发 422。
- `MeetingRecord.attendees` 不再作为 Web 前端的手动输入来源；后端会根据保存后的分段顺序收集实际使用的 `speaker_id`，再用 `speaker_mapping` 转成显示名并去重，写回参会人员。
- 上述 v2.0.7 编辑增强本身未新增数据库字段；2026-10-21 员工绑定另需迁移 `20261021_0001`，不能据此省略迁移。

**会议纪要上下文规则（v2.0.8，2026-08-31）**：
- `summarize` 会先构造“会议基础信息”块，包含 `MeetingRecord.title`、`meeting_date` 和当前参会人员，再拼接上次会议纪要与当前转写文稿。
- `meeting_date` 有值时以 ISO 日期格式（如 `2026-08-31`）传入模型；system prompt 明确要求模型把该字段作为会议时间/日期依据，避免输出“时间未注明”。
- 会议纪要模型通过 `backend/.env` 的 `LITELLM_BASE_URL` / `LITELLM_MODEL` / `LITELLM_API_KEY` 配置；当前默认使用 `https://ark.cn-beijing.volces.com/api/v3` 上的 豆包 Seed 2.1 Lite（`doubao-seed-2-1-lite-260915`），真实 API key 不进入 Git。

### 微信通知（WeChat Notification）

| 方法 | 路径 | 权限 | 说明 |
|------|------|------|------|
| GET | `/api/v1/wechat-notify/binding` | 登录用户 | 获取当前用户微信通知绑定状态 |
| POST | `/api/v1/wechat-notify/bind/start` | 登录用户 | 向 weixin-msg-service 创建扫码绑定会话，返回二维码 URL |
| GET | `/api/v1/wechat-notify/bind/status/{session_id}` | 登录用户 | 轮询绑定会话状态；确认后保存/更新 `WeChatNotifyBinding` |
| DELETE | `/api/v1/wechat-notify/unbind` | 登录用户 | 解绑微信通知；远端删除失败时仍移除本地绑定 |
| POST | `/api/v1/wechat-notify/test` | 登录用户 | 发送微信测试消息 |
| PUT | `/api/v1/wechat-notify/preferences` | 登录用户 | 更新微信通知偏好，仅保留白名单事件 key |
| POST | `/api/v1/wechat-notify/inbound` | 服务器间共享密钥 | 接收 weixin-msg-service 转发的用户微信消息；按绑定 account_id 定位用户，记录 `last_inbound_at`，执行待办/审批指令或 LiteLLM 兜底对话 |
| POST | `/api/v1/wechat-notify/flush` | 登录用户 / Agent Token | 立即补发指定用户或 account_id 的离线微信通知队列；用户任意来信后可触发 force flush |

**微信入站指令规则（v2.0.8，2026-08-31）**：
- 用户发送“待办/审批/审核”等短指令时，系统查询真实待审批任务并逐条推送，消息带编号和单号；本人进行中的任务仅返回数量，避免长列表刷屏。
- 支持“通过 1”“拒绝 2 理由:xxx”“通过 <todo_id>”等编号/单号审批指令；独立请假使用 `leave:<uuid>` 标识，直接调用请假审批接口，不再联动待办。
- 支持“全部通过”“都同意”“通过全部”“全部拒绝 理由:xxx”等批量审批指令，实时查询当前待我审批任务后逐条执行。
- 自由问答走 LiteLLM 兜底，但会先注入真实待办/审批数量；凡问及具体事项而实时数据不可用时，要求用户发送“待办”查询，避免编造。
- 后台 `wechat_notification_retry_worker` 每轮执行离线队列补发和通道保活检查；`20260818_0001` 为 `wechat_notify_binding` 增加 `last_inbound_at`、`keepalive_notified_at` 字段，距 24 小时通道过期不足 1 小时时只提醒一次。

### 版本更新日志（Changelog）

| 方法 | 路径 | 权限 | 说明 |
|------|------|------|------|
| GET | `/api/v1/changelog/entries` | 登录用户 | 版本日志列表（分页，按发布时间倒序） |
| POST | `/api/v1/changelog/entries` | L0 | 创建版本日志 |
| PATCH | `/api/v1/changelog/entries/{entry_id}` | L0 | 更新版本日志 |
| DELETE | `/api/v1/changelog/entries/{entry_id}` | L0 | 删除版本日志 |

**权限说明**：L0 指 `manager_user_id` 为空的顶级员工（最高管理层），仅 L0 可创建/编辑/删除日志条目。

### 健康检查

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/health` | 健康检查 |
| GET | `/` | 根路径 |
| GET | `/api/v1/mcp-info` | MCP 端点 URL + 工具列表（供前端 MCP 页面） |

---

## MCP 服务（`/api/v1/mcp`）

`backend/app/api/mcp_server.py` 用官方 **mcp SDK（FastMCP，Streamable HTTP）** 暴露精选工具，AI 客户端（Claude Desktop/Code、Cursor、Cherry Studio…）直连。

- **挂载**：`main.py` 用 `lifespan` 启动 `mcp.session_manager`，`app.mount("/api/v1/mcp", mcp.streamable_http_app())`（`streamable_http_path="/"`）。复用 nginx `/api/` 代理，生产无需改 nginx。
- **认证**：客户端发 `Authorization: Bearer pat_xxx`（复用 Agent Token）。工具从请求头取 token，用 `httpx` 携带该 token **转发本机 REST**（`settings.INTERNAL_API_BASE_URL`）——零逻辑重复，权限/通知/项目联动与页面一致。
- **依赖**：需 Python **3.10+**（生产原为 3.9，需升级）。`requirements.txt` 已 pin 协调集（fastapi 0.135.1 / starlette 0.52.1 / pydantic 2.12.5 / mcp 1.27.2）。
- **配置**：`INTERNAL_API_BASE_URL`（dev 15085 / prod 9086）、`MCP_PUBLIC_URL`（展示用）。
- **工具（47）**：读 `get_me`/`list_my_todos`/`get_todo`/`list_todo_images`/`get_todo_image`/`get_bug_image`/`list_my_leaves`/`list_projects`/`get_project`/`list_project_todos`/`search_project_bugs`/`list_contracts`/`get_contract`/`list_contract_attachments`/`list_counterparties`/`list_transactions`/`list_accounts`/`search_kb`/`list_meetings`/`get_meeting`/`get_meeting_transcript`；写 `create_todo`/`update_todo`/`create_bug`（打 tags=bug+link.type=bug，进项目任务与 Bug 管理）/`upload_contract_attachment`/`delete_contract_attachment`/`create_meeting`/`update_meeting`/`upload_meeting_audio`/`generate_meeting_summary`/`retranscribe_meeting`/`upload_meeting_transcript`/`create_transactions`/`void_transaction`/`unvoid_transaction`/`delete_voided_transaction`/`start_todo`/`submit_todo`/`block_todo`/`dismiss_todo`/`create_leave`；审核 `list_tasks_to_review`/`approve_todo`/`reject_todo`/`list_leaves_to_review`/`approve_leave`/`reject_leave`。
- **财务写入（v2.0.2 增补，2026-06-24）**：`list_accounts`（转发 `GET /finance/accounts`，取 `account_id`）+ `create_transactions(transactions: list[dict])` **批量写入交易明细**（逐条转发 `POST /finance/transactions`，字段白名单 `_TXN_ALLOWED_FIELDS`，`txn_direction` 按 `txn_type` 兜底推断，单条失败不中断整批，返回 `{total, created, failed, results[{index, success, id|error}]}`）。需 `finance.write` 权限。
- **财务交易作废工具（v2.0.3，2026-07-01）**：`list_transactions` 支持 `account_id`/`txn_direction`/`status`/日期/分页筛选，`status=voided` 可查看作废交易；`void_transaction`/`unvoid_transaction`/`delete_voided_transaction` 分别转发财务交易作废、恢复和删除已作废交易。写操作需 `finance.write` 权限。
- **合同附件与会议工具（v2.0.4，2026-07-08）**：新增 `get_contract`/`list_contract_attachments`/`upload_contract_attachment`/`delete_contract_attachment`，附件工具会返回 `view_path`/`download_path`；新增 `get_meeting`/`get_meeting_transcript`/`retranscribe_meeting`，用于查看会议详情、转写分段和触发重新转写。
- **会议文稿导入工具（v2.0.5，2026-07-13）**：新增 `upload_meeting_transcript`，通过 base64 文件内容代理调用 `/meeting/records/{id}/upload-transcript`，支持 Word `.docx` 与 PDF 文稿替换会议转写分段。工具总数更新为 36。
- **待办/Bug 图片读取（v2.0.6，2026-07-22）**：`get_todo`、`list_my_todos`、`list_project_todos`、`list_tasks_to_review` 及任务状态变更工具会补全 `link.todo_images` 与 `link.bug_images` 的 `api_download_url`/`download_url`；URL 不暴露 token，下载时需使用同一 `Authorization` 头。新增 `get_todo_image(todo_id, image_id)` 与 `get_bug_image(project_id, attachment_id)`，直接返回 `{file_name, content_type, size, content_base64}`，适合无法额外发 HTTP 下载请求的 MCP 客户端。工具总数更新为 38。
- **待办编辑（v2.0.9，2026-09-29）**：`update_todo` 转发 `PATCH /todo/{todo_id}`，支持修改标题、描述、备注、优先级、起止时间、负责人、标签及项目关联信息；未传字段保持不变，权限规则与 Web 端一致。当时工具总数为 39。
- **任务增量（2026-10-16，2026-10-19 核对）**：增加项目 Bug 标题搜索及独立请假待审批、批准、驳回共 4 个工具，当时合计 43 个。任务创建截止日期必填、预计工时默认 0；编辑允许工时归零，贝利资格同步复用 REST 逻辑。
- **会议写入（2.1.3，2026-12-08）**：新增下表 4 个工具，现共 47 个；旧的 `upload_meeting_transcript` 参数兼容，省略 MIME 时从 `.docx`/`.pdf` 扩展名识别，最多 20 MiB。写操作全部复用 `meeting.write`；轮询 `get_meeting` 需要 `meeting.read`。
- **mcp-info 元端点（v2.0.2 增补，2026-06-24）**：`GET /api/v1/mcp-info` 每个工具新增 **`doc`** 字段（完整 docstring），供前端工具详情页 `/mcp/tools/:name` 渲染；`description` 仍为首行用于列表。
- **运行环境**：dev 后端使用 conda env `punkrecord`；`dev.sh` 已指向 `/opt/miniconda3/envs/punkrecord/bin/python`，避免误用旧 `punk` 环境。

| 会议 MCP 工具 | 参数及结果 |
|---|---|
| `create_meeting` | `title`，可选 `meeting_type`（默认 `other`）、`meeting_date`（`YYYY-MM-DD`，默认当天），返回记录 `id` |
| `update_meeting` | `meeting_id` 加至少一个 `title/meeting_type/meeting_date`；未传字段不变 |
| `upload_meeting_audio` | `meeting_id/file_name/content_base64`，内联上限 10 MiB，返回 `transcribing`；只传 `meeting_id` 则返回 `upload_url`、`upload_path`、`method` 和 `field`，由客户端携带同一实例的 Agent Token 将文件作为 multipart 的 `file` 字段直接 `POST`。不接收远程文件 URL 或服务端路径；大型文件仍受部署代理上传限制 |
| `generate_meeting_summary` | `meeting_id`，可选 `prompt/previous_meeting_id/attendance_roster_version`；流完成并收到保存确认才返回 `{id,status,summary}`。调用超时先查 `get_meeting`，不要盲目重复生成 |

录音上传后用 `get_meeting` 查询，等 `transcribed`；失败可按需 `retranscribe_meeting`。Word/PDF 使用 `upload_meeting_transcript` 后可直接生成。启用考勤的早会须先在会议详情保存人工确认的名单，明确传入 `GET /meeting/records/{id}/attendance-roster` 返回的当前 `version` 才能生成，成功可能产生贝利扣款；不得自动替用户确认名单。

---

*最后更新：2026-12-08*
