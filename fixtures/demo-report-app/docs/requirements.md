# 教学报表服务 v1

仅使用合成数据。角色为 admin、normal_user 与 anonymous。路径样本为 report_id = rpt-demo-001。

| ID | 操作 | 允许角色 | 范围 | 核对项 | 说明 |
|---|---|---|---|---|---|
| REQ-001 | GET /health | public | current | access | 健康信息允许匿名读取 |
| REQ-001 | GET /public/notices | public | current | access | 公告允许匿名读取 |
| REQ-002 | GET /reports | normal_user | current | pagination | 报表列表页码从一开始 |
| REQ-003 | GET /reports/export | admin | current | contract,access,history | 仅管理员可导出报表，普通用户应收到 403 |
| REQ-004 | GET /reports | normal_user | current | fields | 返回 created_at 字段 |
| REQ-005 | GET /admin/audit-logs | admin | current | access | 仅管理员可查看审计记录 |
| REQ-006 | GET /reports/{report_id}/summary | admin | current | access | 仅管理员可读取摘要 |
| REQ-007 | GET /admin/stats | admin | current | architecture | 管理员统计使用服务层 |
| REQ-008 | GET /reports | normal_user | current | data | 只展示合成报表 |
| REQ-009 | DELETE /reports/{report_id} | admin | current | write | 删除须管理员确认，匿名返回 401 |
| REQ-010 | CSV | admin | future | scope | 未来预留导出 CSV，本期不做 |
