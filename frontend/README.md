# DevAudit 前端 · M1a

使用 Node.js 22.18+ 和 npm。在 `frontend/` 执行以下命令。

```powershell
npm.cmd ci
npm.cmd run dev
```

开发地址为 `http://127.0.0.1:5173`。Vite 仅代理 `/api` 到 `127.0.0.1:8000`，可在启动前用 `$env:DEVAUDIT_API_PORT` 指定本机端口。代理只为精确匹配开发地址和 Host 的请求转换 Origin。浏览器须先经本机启动入口完成会话兑换。接口仅携带同源 Cookie，前端不持有 CLI 令牌。401 或 403 会中断在途请求，并卸载受保护页面。

```powershell
npx.cmd tsc --noEmit
npm.cmd run build
npm.cmd run scan
npm.cmd test
```

部署时先挂载 FastAPI 的 `/api` 路由，再在站点根目录托管 `frontend/dist/`，默认文件为 `index.html`。页面使用哈希路由，无需后端重写子路由。构建包含本地字体及图标。扫描脚本检查生成的文本资源，区分 React 诊断链接、XML 命名空间和外部资源引用。

## 首波入口

| 页面 | 地址 |
|---|---|
| 项目总览 | `#/` |
| 新建与编辑配置 | `#/projects/new`、`#/projects/{project_id}/settings` |
| 模型 API | `#/models` |
| 批次工作台、隐私确认、人工确认、报告占位 | `#/projects/{project_id}/batches/{batch_id}/{workbench|privacy|plan|report}` |

- `src/types.ts` 和 `src/api.ts` 对应冻结接口。每个写意图持有独立 `Intent`。失败后相同请求可复用，体或资源变化、成功或显式重置后换键。未持久化草稿、密件或键。请求结果不确定时先重读状态。
- OP-01 的最近批次没有冻结模式或执行范围。已完成批次通过 OP-18 核对纯静态标识。当前配置的模式仅用于项目列。
- `src/recovery.ts` 的 `submitGate` 用于后续 D2/P5 页面。在等待态预检明确拒绝后，通过调用方打开 `SecretDialog`，补填后复核 OP-18 及 OP-16 或 OP-24，保持原键仅续提一次。已批准恢复只补密、回读，不重提 OP-26。离开页面时调用方需中止传入的信号。
- OP-17 的缺密错误与 OP-18 未指定冻结模型 ID 的读取来源。D2 需由调用方提供可信的原始模型绑定，缺失时不会用当前项目选择代替。OP-22 的 Attempt 也未声明 OP-23 未知写核对需要的 `attempt_id`，待证据页联调确认。
- 后端负责一次性兑换、Cookie 属性、Origin 校验、路径校验、DNS 解析与重定向拦截。前端的回环地址检查与交付能力预估仅供输入阶段提示。
