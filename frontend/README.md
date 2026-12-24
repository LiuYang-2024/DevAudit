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

## 页面入口

| 页面 | 地址 |
|---|---|
| 项目总览 | `#/` |
| 新建与编辑配置 | `#/projects/new`、`#/projects/{project_id}/settings` |
| 模型 API | `#/models` |
| 批次工作台、隐私确认、人工确认、报告 | `#/projects/{project_id}/batches/{batch_id}/` 后接 `workbench`、`privacy`、`plan` 或 `report` |

- `src/types.ts` 和 `src/api.ts` 对应冻结接口。每个写意图持有独立 `Intent`。失败后相同请求可复用，体或资源变化、成功或显式重置后换键。未持久化草稿、密件或键。请求结果不确定时先重读状态。
- OP-01 的最近批次没有冻结模式或执行范围。已完成批次通过 OP-18 核对纯静态标识。当前配置的模式仅用于项目列。
- `src/BatchPage.tsx` 和 `src/progress.ts` 按批次订阅 OP-19。阶段变化及断流先回查 OP-18，重连携带上次事件号。J/K 只移动当前页焦点，回车读取证据。报告就绪时按修订复核，取消或失败时仅开放关联未知写尝试的线下核对。没有 `attempt_id` 的尝试只读。
- `src/recovery.ts` 的 `submitGate` 在 OP-17/26 预检明确拒绝后打开 D3。模型只用 OP-18 和 OP-17 缺密响应的冻结绑定，角色只按批次和角色补填。回查批次、原目标与预览或计划一致后，原键原体仅续提一次。已批准批次仅补密和回读。
- P5 从 OP-18/24 读取冻结计划。初始写项默认未选，保存后按已存勾选回显。编辑清除只读批准和写确认。生产写操作、纯静态动态操作禁选。冻结响应没有逐项禁用原因、允许方法清单或已配置角色清单，其他策略按服务端预检处理，不用当前项目配置推断。请勿在路径样本、断言或理由里输入凭证。
- P6 展示当前修订。下载时显式指定修订，核对 `X-Report-Revision` 后才保存附件。历史修订不存在时不会回退到最新版本。
- 后端负责一次性兑换、Cookie 属性、Origin 校验、路径校验、DNS 解析与重定向拦截。前端的回环地址检查与交付能力预估仅供输入阶段提示。
