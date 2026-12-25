# 前端与小程序架构

## 2.1.4 会议、功能清单与请假审批

- 会议列表支持横向滚动，操作列固定在右侧。标题与参会人各预览一行，点击箭头可展开全文。手填纪要沿用自定义输入框，预设本身不算会议内容。
- 功能清单在 `src/utils/featureList.js` 统一解析单条对象、数组、包裹数组和 Markdown 代码块。预览和覆盖使用同一份已校验结果，任一行无效时保留原表格。保存只更新对应阶段。
- 请假页与工作台通过 `reviewLeave` 处理已完成审批的 409 消息，关闭旧操作并刷新列表。其他错误仍提示失败。

## 2026-12-08 合同列表布局

- 合同列表单独取消普通页面的1200px上限并减少水平留白；名称列至少244px、甲乙方各至少180px，其他列按内容紧凑分配。名称和公司名最多两行，超长编号单行省略，悬停保留完整文本；金额、日期及操作不截断。
- 表格区域独立横向/纵向滚动，固定表头，分页留在表格下方；窄屏空态不受最小表宽影响。只作用于合同列表，不改变交易方管理和全局数据表样式。

## 2.1.3 奖励与任务弹窗

- 任务奖励列表及审核弹窗向L0显示预计贝利；工时、截止日期或重要级变动后重算，仅以当前预览金额启用批准。409时刷新并等待重新确认。普通员工只见实际发放金额，待审核和已驳回显示“未发放”。
- Web任务新建/编辑弹窗（待办、工作台、项目详情和开发进度）四周留白，桌面至少32px、手机至少20px，表单独立滚动并预留滚动条空间。点击遮罩不关闭、不丢草稿；取消、右上角关闭或成功保存可退出，提交期间禁止手动关闭。

## 2.1.2 当日早会考勤及会话恢复

- 会议详情的「当日早会考勤」只面向有 `meeting.write` 的操作者；名单完全确认后方可保存。支持逐人选择、批量标为出勤、全员缺席二次确认和移动端布局。
- 区分未保存、已保存未结算、已结算；名单未就绪或有未保存修改时禁用生成，版本冲突重载，AI流中断保留旧纪要。
- 员工停用导致已保存名单变化时，页面提示“应到名单已变更”，可直接保存过滤后的确认名单。根路径和开发子路径复用同一 API 基址设定；会话启动有可见加载状态、读取超时和坏缓存恢复。

## 2.1.1 员工编辑

- 基本工资入口并入“编辑员工”，移除员工列表的独立工资按钮/弹窗。管理员及L0打开编辑时单独读取受控工资接口，不从公开列表获取工资。
- 基本月工资以元为单位、两位小数回显；员工编辑只PATCH变更字段，工资与资料可一次提交。只改工资时L0不需额外 `iam.write`；改其他资料仍保留原权限校验。加载期间禁用保存，加载失败可重试；保存失败保留输入并显示错误。普通员工不渲染工资字段，也不请求工资接口。
- 员工编辑弹窗在手机改为单列、约束宽度；不改变其他IAM页面布局。桌面/手机与三类权限验证入口为 `scripts/test-employee-salary-ui.cjs`，仅使用临时SQLite。

## 2.1.0 待办详情一致性

- Web 待办详情固定展示描述、备注；null、空串或历史纯空白显示“暂无描述/暂无备注”，有效正文仍保留原内容与换行。
- 待办编辑清空选填字段时发送空串，避免发送null被PATCH视为不修改；不把空态文案存入数据库。
- Bug新建/编辑同时写入顶层 `notes` 与兼容字段 `link.notes`；回填优先顶层值，显式空串不回退到旧备注。旧记录由REST统一补齐，列表/详情和MCP一致。

## 2026-10-22 长文本与分页修复

- 任务详情标题、描述及备注支持无空格英文/数字长串换行，保留正文换行及完整内容；滚动仅发生于正文，图片与底部操作保持可用。
- 项目详情标题设置Flex/Grid收缩和断行约束，1330px双栏下不侵入负责人区域，手机维持单栏；阶段表格保留内部横向滚动。
- Bug页面复用共享 `Pagination`，每页30项，保留搜索、筛选及页码的URL状态；加载中禁用翻页，空结果显示1/1且两侧禁用。
- 阶段备注失焦后保存，成功回显服务端规范化内容；422或请求失败时恢复上次已保存值，显示对应字段错误，保存期间禁用输入，防止旧响应覆盖新输入。

## 2026-10-21 反馈交互修复

- 会议说话人使用 `SpeakerEmployeeSelect`：姓名/用户名搜索，选项显示姓名与用户名，支持键盘选择和外部姓名；保存稳定员工 ID。同名员工可区分，手机输入独占一行，菜单不伸出容器。
- 创建文稿会议改为一次 multipart 请求，不再“先创建、后导入”；上传弹窗提供 DOCX 模板下载，仍只支持 DOCX/PDF。
- 文稿替换成功后员工绑定需重新确认；ASR 成功后旧姓名与员工绑定同时清空。失败保留原文稿及映射；无时间码文稿的分段时间仅为估算，不应当作已与音频对齐。
- `Pagination` 共享组件用于贝利、我的请假、会议列表及Bug页面；总数控制末页，过滤条件变化回到第一页。贝利数组接口通过 `paginated=true` 取得分页元数据。
- 调整金额 0 提前拦截，金额/价格有范围和小数步长，422 显示字段错误；商品使用固定图片比例和纵向布局，管理按钮底部对齐。
- 考勤启用日前明确提示不追溯扣款，外部/未知姓名不进入员工匹配提示，同名未绑定时提示待确认。

## 2026-10-16 开发环境页面

- `/project/:id/bugs`：独立Bug页面，项目详情中的Bug入口直接导航；标题搜索、原筛选条件和分页保存在URL中，保留配图与详情交互。
- `/beli`：独立贝利页面，包含贝利与假期、任务奖励、早会考勤、商城、兑换记录；L0额外维护工作日历、调整余额和审核兑换。
- `/leave`：独立请假申请与审批。工作台及小程序保留请假快捷入口，但不再与待办状态联动。
- 员工管理移除贝利、假期调整与重置入口；开发环境基本工资现并入员工编辑，管理员及L0受控读取、随资料原子保存，不加入用户列表返回体。
- 普通任务、项目任务、Bug、批量生成及同步表单预计工时默认 0、可不填、不可为负数；截止日期仍必填。详情和小程序正确展示 0 小时，旧空工时按未设置展示为 0；奖励页将退出资格的历史记录标为“不参与奖励”，不显示审核按钮。
- 待办看板、全部列表及小程序中，预计工时大于 0 的任务使用绿色卡片及“贝利任务”标识；0/空工时保持普通样式。我的/团队、未完成/已完成共用此规则，工时编辑后自动更新；配色表示任务配置，不代表奖励已审批或已到账。Web 支持明暗模式。
- 手机视口自动收起侧栏、保留图标导航与退出按钮；内容区允许内部表格横向滚动，避免挤压页面文字。
- 商品图片复用 `ImagePasteUpload`，支持粘贴、本地文件及预览；查看带认证图片使用blob URL并回收。
- 贝利调整与兑换请求键兼容非HTTPS开发地址；不能依赖仅安全上下文提供的 `crypto.randomUUID`。

> 本文档描述 Web 前端和微信小程序的架构设计。属于 `project-index.md` 的子文档。

---

## 1. Web 前端

### 入口与路由

入口文件：`frontend/src/App.jsx`
- 使用 `BrowserRouter` + 嵌套路由
- 受保护路由通过 `ProtectedRoute` 和 `AuthProvider` 包裹

主要路由：

| 路由 | 页面 |
|------|------|
| `/login` | 登录页（`pages/auth/LoginPage`）- 含密码显示切换、详细错误提示、密码输入限制中文 |
| `/profile-setup` | 首次登录档案完善页（`pages/auth/ProfileSetupPage`）- 新密码/确认密码输入限制中文 |
| `/` | 仪表盘 |
| `/todo` | 任务管理（看板/列表双视图，看板已完成列懒加载折叠，列表分页） |
| `/leave` | 独立请假管理，使用 /auth/me 派生的 leave.read 权限。在职 L0 和拥有 todo.read 的用户可进入 |
| `/beli` | 贝利、假期、独立奖励审核、考勤与商城 |
| `/iam/users` | 用户管理 |
| `/iam/entities` | 实体管理 |
| `/iam/departments` | 部门管理 |
| `/iam/job-titles` | 职位管理 |
| `/iam/beli-rules` | 旧地址，重定向至 `/beli` |
| `/iam/org-chart` | 组织架构图 |
| `/contract/list` | 合同列表 |
| `/contract/counterparties` | 对手方管理 |
| `/project` | 项目列表 |
| `/project/:id` | 项目详情 |
| `/project/:id/dev-progress` | 开发进度 |
| `/project/:id/bugs` | 独立Bug管理与标题查询 |
| `/finance/accounts` | 账户管理 |
| `/finance/transactions` | 交易记录 |
| `/kb` | 企业大脑 - 文档列表 |
| `/kb/chat` | 企业大脑 - AI 对话（新对话） |
| `/kb/chat/:id` | 企业大脑 - AI 对话（历史对话） |
| `/kb/documents/:id` | 企业大脑 - 文档详情 |
| `/meeting` | 会议记录 - 会议列表 |
| `/meeting/:id` | 会议记录 - 会议详情/编辑 |

### 布局与状态

- 共享布局组件：`components/layout/*`
- 认证状态：`contexts/AuthContext`（React Context，非 Redux）
- 业务页面：`src/pages/{auth,dashboard,iam,contract,project,finance,todo,leave,beli,kb,meeting}`

### 共享组件

| 组件 | 路径 | 说明 |
|------|------|------|
| Bug 图片预览 | `components/common/BugImagePreview.jsx` | 缩略图 + 放大查看 |
| Bug 详情弹窗 | `components/common/BugDetailModal.jsx` | 全字段详情 + 图片画廊 |
| 图片粘贴上传 | `components/common/ImagePasteUpload.jsx` | 缩略图横向展示 + `+` 号入口；点击 `+` 弹出“粘贴或拖拽至这里上传”和“添加本地文件”，复用于待办、Bug、身份证图片等表单 |
| 任务图片预览 | `components/common/TodoImagePreview.jsx` | 任务附件预览 + 放大 |

### 企业大脑页面（`pages/kb/`）

| 页面/组件 | 说明 |
|-----------|------|
| `DocumentListPage.jsx` | 文档表格 + 标签筛选 + 上传按钮 |
| `DocumentDetailPage.jsx` | 元数据、标签、文本预览、下载 |
| `ChatPage.jsx` | 左侧对话列表 + 右侧聊天区（SSE 流式） |
| `components/UploadDocumentModal.jsx` | 拖拽上传文档弹窗 |

### 会议记录页面（`pages/meeting/`）

| 页面/组件 | 说明 |
|-----------|------|
| `MeetingListPage.jsx` | 会议表格 + 搜索框（标题/参会人）+ 会议日期列 + 参会人副文本 + 创建会议按钮 |
| `MeetingDetailPage.jsx` | 音频播放 + 转写稿编辑 + 新增讲话人 + 插入/删除转写行 + 说话人映射 + 单条 speaker 下拉切换 + 参会人员自动跟随转写稿说话人 + 预设/自定义提示词（选预设追加到自定义框，不覆盖）+ 引用上次会议 + AI 总结 + 参会人/日期显示 + 重新转写 + 上传/替换 Word/PDF 文稿 + 归档 |
| `components/UploadAudioModal.jsx` | 创建会议弹窗，支持空白创建、上传音频、上传 Word/PDF 文稿三种导入方式 |

### API 模块（`api/`）

| 文件 | 说明 |
|------|------|
| `kb.js` | 企业大脑 API（文档 CRUD、对话、搜索） |
| `meeting.js` | 会议记录 API（会议 CRUD、转写、文稿导入、总结、归档） |
| `changelog.js` | 版本更新日志 API（列表、创建、更新、删除） |

---

## 2. 微信小程序

### 页面结构

小程序目录：`miniprogram/`

| 页面路径 | 说明 |
|----------|------|
| `pages/login` | 登录 |
| `pages/home` | 首页 |
| `pages/todo` | 任务（含请假提交/审批） |
| `pages/project` | 项目列表 |
| `pages/project/detail` | 项目详情（概览/阶段/成员/任务标签页） |
| `pages/finance` | 财务概览 |
| `pages/mine` | 个人中心 |
| `pages/contract` | 合同 |
| `pages/iam` | 组织管理 |

### 设计原则

- 与 Web 端保持统一的视觉语言（亮色主题，白底深字）
- 用户可见标签使用中文，后端枚举值在 JS 逻辑层映射
- 响应式布局使用 `rpx` 单位
- 自定义 TabBar（`custom-tab-bar/*`），支持大字号标签

### 网络层与服务

- 请求封装：`utils/request.js`（Promise 包装 `wx.request()`）
- 会话管理：`utils/storage.js`
- 统一 Bearer Token 鉴权，401 自动跳转登录
- API 服务映射：`services/{auth,todo,project,finance,contract,iam}.js`

### 项目详情功能

- 阶段操作标签与 Web 一致（功能清单/报价单/AI 生成合同/原型确认单/开发进度/Bug 管理/验收报告）
- 阶段附件聚合 + 文件下载
- PM/owner 可添加/移除项目成员

### 任务页功能

- 个人/团队任务视图切换
- 请假提交、请假历史、经理审批

### v1.0.3 版本变更的页面/组件

| 页面/组件 | 变更说明 |
|-----------|----------|
| `pages/auth/LoginPage.jsx` | 密码输入限制中文字符 |
| `pages/auth/ProfileSetupPage.jsx` | 新密码/确认密码输入限制中文字符 |
| `pages/project/components/BugManagementModal.jsx` | Bug 管理重构：新增编辑按钮、配图增删改查、独立 agent_status 列、弹窗宽度 1500px、四维筛选（状态/Agent状态/开发人员/测试人员） |
| `pages/project/components/ProjectTasks.jsx` | Bug 任务类型标签显示"Bug"（红色） |
| `components/todo/TodoModal.jsx` | 日期选择器从 datetime-local 改为 date（仅选日期不选时间） |
| `pages/contract/CreateContractModal.jsx` | 新增合同状态编辑（编辑模式下显示状态下拉框） |
| `pages/contract/ContractListPage.jsx` | 金额字段添加 Number() 确保千分位格式正确 |
| `pages/finance/TransactionListPage.jsx` | 新增日期筛选器 + 导出 Excel 按钮 + 编辑按钮 + 金额 Number() 转换 |
| `pages/finance/CreateTransactionModal.jsx` | 支持编辑模式（接收 initialData） |
| `pages/finance/AccountListPage.jsx` | 余额 Number() 转换确保千分位显示 |
| `pages/dashboard/DashboardPage.jsx` | 新增版本更新日志区域（最近活动下方，下拉选择版本，L0 可编辑/删除） |

### v1.0.4 版本变更的页面/组件

| 页面/组件 | 变更说明 |
|-----------|----------|
| `pages/project/components/BugManagementModal.jsx` | Bug 编辑时同步更新 TodoItem 描述（重组实际结果/期望结果/复现步骤/备注）；link 中新增 notes 字段存储备注 |
| `pages/todo/TodoPage.jsx` | 团队任务显示逻辑改为"负责人非本人"；新增审核人过滤器（默认本人）；API 调用传递 reviewed_by_user_id 参数 |
| `pages/dashboard/DashboardPage.jsx` | 请假表单改为日期+半天选择器（上午/下午）；待审批统计增加 reviewed_by_user_id 过滤 |
| `components/todo/TodoModal.css` | max-width 统一为 800px |
| `components/todo/TodoDetailModal.css` | max-width 统一为 800px |
| `pages/wechat-notify/WeChatNotifyPage.css` | `.modal-content` 重命名为 `.wechat-modal-content`，修复全局样式污染 |
| `pages/wechat-notify/WeChatNotifyPage.jsx` | 同步更新弹窗类名引用 |

### v1.0.6 版本变更的页面/组件

| 页面/组件 | 变更说明 |
|-----------|----------|
| `pages/meeting/components/UploadAudioModal.jsx` | 改为纯创建会议弹窗（标题/类型/日期），去掉音频上传，创建后跳转详情页 |
| `pages/meeting/MeetingListPage.jsx` | 按钮从"上传音频"改为"创建会议"，创建成功后跳转详情页 |
| `pages/meeting/MeetingDetailPage.jsx` | 无音频时显示上传按钮+参会人员输入；AI 纪要区无音频也可见；提示词框加大 |
| `api/meeting.js` | createMeeting 不传文件；新增 uploadAudio、updateAttendees |

### v1.0.8 版本变更的页面/组件

| 页面/组件 | 变更说明 |
|-----------|----------|
| `components/todo/TodoModal.jsx` | 编辑模式下显示分配人/图片字段；submitData 包含 images；编辑时显示已有图片数量；所属项目编辑时只读展示；用户列表创建和编辑模式都加载 |
| `pages/todo/TodoPage.jsx` | handleEditTodo 支持上传新图片；canEditTodo 增加 reviewed_by_user_id 权限检查 |
| `pages/dashboard/DashboardPage.jsx` | "已完成"统计改为仅统计本周（周一至今）完成的任务 |

### v2.0.0 版本变更的页面/组件

| 页面/组件 | 变更说明 |
|-----------|----------|
| `pages/dashboard/DashboardPage.jsx` | 新增 Agent 密钥管理区域（版本日志下方）：生成/复制/删除 Token |
| `api/agentToken.js` | 新增 Agent Token API 层（创建/列表/删除） |
| `components/layout/Sidebar.jsx` + `Sidebar.css` | "待办事项"导航项右侧两个角标：蓝=我的活动任务(open+in_progress)、红=团队待我审核(pending_review)；挂载/路由切换拉取 + 45s 轮询；折叠态红点。**新增 MCP 导航项**（`/mcp`，Plug 图标，permission:null） |
| `pages/todo/TodoPage.jsx` + `TodoPage.css` | "我的任务/团队任务"切换标签加同源角标；计数随任务列表刷新（含操作后）同步更新 |
| `api/todo.js` | 新增 `badgeCounts()` → `GET /todo/badge-counts` |
| `pages/meeting/MeetingDetailPage.jsx` | 会议纪要选提示词预设改为追加到自定义框（不覆盖），切换预设自动剥离上次追加段 |
| `pages/mcp/McpPage.jsx` + `McpPage.css` | **新增 MCP 集成页**：介绍 + API 密钥管理（从工作台迁来，复用 agentTokenApi）+ 端点 URL + 客户端配置 Tabs（Streamable HTTP / Stdio）+ 工具列表 + 快速开始 |
| `api/mcp.js` | 新增 `getInfo()` → `GET /mcp-info`（端点 URL + 工具列表） |
| `App.jsx` | 新增 `/mcp` 路由 |
| `pages/dashboard/DashboardPage.jsx` | **移除** Agent 密钥管理区（迁至 MCP 页），清理相关 state/imports |

### v2.0.1 版本变更的页面/组件

| 页面/组件 | 变更说明 |
|-----------|----------|
| `pages/project/components/ProjectTasks.jsx` | 任务列表新增**状态/负责人**筛选（useMemo 客户端过滤），默认隐藏 done+dismissed；计数显示"过滤后/总数" |
| `pages/meeting/MeetingDetailPage.jsx` | 流式消费处理 `error` 事件（失败时提示而非空白）；说话人姓名输入 `onBlur` 自动保存（不只回车） |

### v2.0.2 版本变更的页面/组件

| 页面/组件 | 变更说明 |
|-----------|----------|
| `pages/finance/TransactionListPage.jsx` | 交易明细新增**作废/恢复**按钮（作废行整行 line-through + 红色"作废"徽章）；工具栏新增**状态筛选**（未完成/已完成/已对账/作废，后端筛选） |
| `api/finance.js` | 新增 `voidTransaction`/`unvoidTransaction`；`listTransactions` 透传 `status` |
| `pages/mcp/McpToolDetailPage.jsx` + `.css` | （06-24 增补）**新增** MCP 单工具文档详情页，路由 `/mcp/tools/:toolName`；`react-markdown`+`remark-gfm` 渲染后端返回的完整 docstring（`doc` 字段），含返回链接与空态 |
| `pages/mcp/McpPage.jsx` + `McpPage.css` | 工具列表项由静态 `div` 改为 `<Link>`，可点击进详情页（hover 高亮 + ChevronRight 箭头，描述单行省略） |
| `App.jsx` | 新增 `/mcp/tools/:toolName` 路由 |
| `components/todo/TodoModal.jsx` | 描述 `<textarea>` 加 `maxLength=10000` + 字符计数；**新增「备注」`<textarea>`**（`maxLength=2000` + 计数）；表单 state/提交体加 `notes` |
| `components/todo/TodoDetailModal.jsx` | 描述区下方**新增「备注」展示区**（条件渲染） |

### v2.0.3 版本变更的页面/组件

| 页面/组件 | 变更说明 |
|-----------|----------|
| `pages/finance/TransactionListPage.jsx` | 作废行新增永久删除按钮；导出 Excel 按 axios blob 响应直接下载并带上状态筛选 |
| `api/finance.js` | 新增 `deleteTransaction`；`exportTransactions` 透传 `status` |
| `pages/meeting/MeetingDetailPage.jsx` | 转录片段播放使用 `??` 读取 `start_time/end_time`，保留 0 秒合法时间点，避免点击首段时跳转到错误位置 |

### v2.0.4 版本变更的页面/组件

| 页面/组件 | 变更说明 |
|-----------|----------|
| `pages/contract/ContractListPage.jsx` | 合同列表新增附件数量按钮，打开附件管理弹窗；附件变更后同步更新列表行和当前选中合同 |
| `pages/contract/components/ContractAttachmentsModal.jsx` + `.css` | 新增合同附件管理弹窗，支持 PDF/图片上传、查看/下载、删除；限制单文件 20MB |
| `api/contract.js` | 新增 `listAttachments`、`uploadAttachment`、`deleteAttachment`、`getAttachmentViewUrl`、`getAttachmentDownloadUrl` |
| `pages/meeting/MeetingDetailPage.jsx` | 音频区新增“重新转写”按钮；修正详情页通过 `audio_file_name/audio_file_size` 判断是否存在音频，避免后端未返回 `audio_stored_name` 时误判无音频 |
| `api/meeting.js` | 新增 `retranscribe(id)` |

### v2.0.5 版本变更的页面/组件

| 页面/组件 | 变更说明 |
|-----------|----------|
| `components/common/ImagePasteUpload.jsx` + `.css` | 新增通用图片上传控件，支持点击选择、拖拽、Ctrl+V 粘贴截图，并生成缩略图预览；07-15 追加优化为缩略图横条 + `+` 号入口，点击后弹出粘贴/拖拽区和“添加本地文件”按钮 |
| `utils/clipboardImages.js` | 新增剪贴板图片提取、无文件名粘贴图片命名、图片文件合并工具 |
| `components/todo/TodoModal.jsx` | 创建/编辑待办的图片上传改为可粘贴图片并显示缩略图，创建前不再只显示文件名 |
| `components/todo/TodoDetailModal.jsx` | 任务详情新增粘贴上传图片入口，并读取规范化后的 `link.todo_images` 展示已上传图片 |
| `pages/project/components/BugManagementModal.jsx` | Bug 配图上传改用可粘贴图片控件，支持截图后直接粘贴 |
| `pages/auth/ProfileSetupPage.jsx`、`pages/iam/UserListPage.jsx` | 身份证图片上传支持粘贴并显示预览 |
| `pages/contract/components/ContractAttachmentsModal.jsx`、`pages/project/components/ProjectAttachmentsModal.jsx` | 合同/项目附件上传区支持粘贴截图；PDF/普通文件仍可点击或拖拽上传 |
| `pages/meeting/components/UploadAudioModal.jsx` + `.css` | 创建会议弹窗新增导入方式切换：空白、音频、文稿；文稿模式支持 Word `.docx` / PDF |
| `pages/meeting/MeetingDetailPage.jsx` + `.css` | 会议详情支持上传/替换文稿；无音频文稿分段显示静态“文稿”标识，不再显示不可播放时间按钮 |
| `api/meeting.js` | 新增 `uploadTranscript(id, file)` |
| `App.jsx` | 07-15 追加兼容开发子路径：访问 `/punkrecord/` 时自动使用 `/punkrecord` 作为 Router basename，避免开发环境白屏 |

### v2.0.7 版本变更的页面/组件

| 页面/组件 | 变更说明 |
|-----------|----------|
| `pages/meeting/MeetingDetailPage.jsx` | 转写稿编辑增强：文本修改直接写入本地分段草稿；支持新增讲话人、每行上方/下方插入、删除行、切换 speaker；保存时用 `replace=true` 提交完整分段列表，后端返回最新分段 ID 和会议详情 |
| `pages/meeting/MeetingDetailPage.jsx` | 移除无音频会议的手动参会人员编辑区；参会人员展示改为后端根据转写稿实际 speaker 自动同步 |
| `pages/meeting/MeetingDetailPage.css` | 新增 speaker 添加按钮、转写行插入/删除图标按钮和移动端换行布局 |

---

*最后更新：2026-11-17*
