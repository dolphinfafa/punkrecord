# PunkRecord Enterprise Management System

PunkRecord 是一套面向中小型团队的企业级项目管理平台，包含后端 API、Web 管理后台和微信小程序三个客户端。

当前版本 **2.1.3**（2026-12-08）。L0 可在审核前预览任务奖励，新建任务弹窗防误关，MCP 支持创建会议、上传录音或文稿及生成纪要。详见 [版本说明](updates/2.1.3.md) 和 [工作记录](milestone/2026-12-08.md)。

2026-11-24 已按授权部署生产，开发及生产迁移头为 `20261124_0001`，新规则于11月25日（上海时间）启用。旧8086已停用，线上仅保留9086；详见上述报告。后续GitHub同步仍不等于自动部署。

## 功能模块

| 模块 | 说明 |
|------|------|
| 认证与权限 | JWT 认证、双通道 RBAC（角色权限 + 职位权限）、首次登录档案完善 |
| 组织管理（IAM） | 用户、部门（树形）、职位、权限、实体、组织架构图；管理员及L0在员工编辑中维护工资 |
| 任务管理（Todo） | 个人/团队任务、状态机、图片附件、截止日期必填、预计工时默认0；与项目任务共享记录，正数工时以绿色贝利任务卡片区分并参与独立奖励审核 |
| 请假管理 | 独立申请与审批、半天假期、工作日历；不创建或联动待办 |
| 贝利 | 独立账户与假期调整、任务奖励双重审核、早会考勤扣款、商品兑换与审批发货 |
| 合同管理 | 合同 CRUD、交易方管理（含编辑）、付款计划、AI 生成合同 |
| 项目管理 | B2B/B2C 项目、阶段管理、成员管理（搜索/筛选）、功能清单、报价单、原型确认单、开发进度、独立 Bug 页面（标题查询/编辑/配图/筛选/Agent状态）、验收报告 |
| 财务管理 | 账户、交易记录（编辑、日期/状态筛选、作废/恢复、删除已作废交易、Excel导出）、发票、报销 |
| AI 能力 | AI 对话、功能清单生成、合同起草、会议纪要生成（OpenAI 兼容 LLM；默认 豆包 Seed 2.1 Lite） |
| 企业大脑（KB） | 知识库文档管理、AI 自动分类标签、RAG 语义检索对话 |
| 版本日志 | 首页版本更新日志（L0 可编辑），版本选择查看，Markdown 渲染 |
| 会议记录 | 音频上传、ASR 转写（豆包）、Word/PDF 文稿原子导入、DOCX 模板、转写稿编辑、说话人员工搜索/ID绑定、会议日期、参会人自动同步、预设/自定义提示词、引用历史会议、AI 会议纪要（含会议日期上下文）、搜索、归档到企业大脑 |
| 会议 MCP | Agent 可创建和修改会议，上传录音或 Word/PDF 文稿，等待转写并生成已保存的纪要；早会仍需人工确认考勤。工具参数见 [后端 API](.agent/workflows/backend-api.md) |

## 技术栈

- **后端**：Python / FastAPI / SQLModel / MySQL 8.0 / ChromaDB
- **前端**：React 19 / Vite / React Router / Axios
- **小程序**：原生微信小程序框架
- **AI**：OpenAI 兼容 LLM（默认 豆包 Seed 2.1 Lite）/ Gemini Embedding & Vision / 豆包 ASR / ChromaDB 向量检索

## Project Structure

```
punkrecord/
├── backend/                 # FastAPI 后端服务
│   ├── app/
│   │   ├── api/             # 路由模块（auth, iam, todo, beli, contract, project, finance, ai, kb, meeting, changelog, wechat_notify, mcp）
│   │   ├── core/            # 配置、数据库、认证、响应、异常处理、文件存储
│   │   ├── models/          # SQLModel ORM 模型
│   │   ├── schemas/         # Pydantic 请求/响应 Schema
│   │   └── services/        # 业务服务（导出、AI、文档解析、Embedding、RAG、ASR）
│   ├── db_migrations/       # Alembic 数据库迁移
│   └── tests/
├── frontend/                # React Web 前端
│   └── src/
│       ├── api/             # API 请求封装
│       ├── components/      # 共享组件（common/, layout/, todo/）
│       ├── contexts/        # AuthContext 认证状态
│       └── pages/           # 按业务域划分的页面
├── miniprogram/             # 微信小程序客户端
├── milestone/               # 里程碑工作记录
├── .agent/test/              # 测试指引与回归用例
├── prd/                     # 产品需求文档
└── .agent/workflows/        # Agent 工作流文档与索引
```

## 端口分配

| 服务 | 开发端口 | 生产端口 |
|------|----------|----------|
| 后端 API | 15085 | 9086 |
| 前端 Web | 15173 | Caddy (80/443) |

> 开发端口范围 15000-19999 为用户 zheyang 专用，所有分支使用统一端口。

## 部署环境

| 环境 | 后端端口 | 前端 | 数据库 |
|------|----------|------|--------|
| 开发 / 测试 | 15085 | 15173 (Vite Preview) | punkrecord_local |
| 生产 | 9086 | Caddy (80/443) | punkrecord_deploy |

生产部署流程：
> 2.1.3 无数据库迁移，沿用 2.1.2 的 `20261124_0001`。生产保留现有 Caddy/PM2 链路、ChromaDB 兼容补丁及旧前端哈希资源；发布前备份，发布后验证历史余额、流水及考勤未因升级改变。

1. 开发机 `git push origin main`
2. 生产机核对补丁并备份，停止本项目后端，`git pull --ff-only origin main`，使用Conda `punkrecord`执行Alembic迁移并核对数据
3. 前端根域名使用 `VITE_BASE=/ VITE_API_BASE_URL=/api/v1 npm run build`，发布 `dist/` 且保留旧哈希资源，再恢复 `punkrecord-api`、等待health就绪并验收

## 环境要求

- **Node.js**: v16+
- **Python**: 3.10+（MCP 服务依赖 3.10+；开发环境使用 `punkrecord`）
- **MySQL**: 8.0+
- **Conda**: 用于 Python 环境管理（推荐）

## 快速开始

### 1. 数据库配置

确保 MySQL 数据库已创建，配置在 `backend/.env` 中。

### 2. 后端服务启动

```bash
cd backend
conda activate punkrecord      # 激活 conda 环境
pip install -r requirements.txt # 安装依赖
python init_database.py         # 初始化数据库（首次）
uvicorn app.main:app --reload --host 0.0.0.0 --port 15085
```

### 3. 前端服务启动

```bash
cd frontend
npm install
npm run dev
```

### 4. 访问应用

| 前端 | 后端 API | API 文档 |
|------|----------|----------|
| http://localhost:15173/punkrecord/ | http://localhost:15085 | http://localhost:15085/docs |

### 5. 便捷启停

```bash
./dev.sh start    # 启动前后端
./dev.sh stop     # 停止
./dev.sh restart  # 重启
./dev.sh status   # 查看状态
```

## 更多信息

- 详细技术文档：`.agent/workflows/project-index.md`
- 测试方法和用例：`.agent/test/README.md`、`.agent/test/cases.md`
- 里程碑记录：`milestone/` 目录
- 产品需求文档：`prd/` 目录
