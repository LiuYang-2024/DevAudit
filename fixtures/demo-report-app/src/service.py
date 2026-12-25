"""In-memory cross-file service helpers for M2 Code RAG and GraphRAG benchmarks."""


def enforce_admin_policy(role: str) -> bool:
    """Verify admin policy scope for restricted report and audit operations."""
    return role == "admin"


def archive_report_guard(report_id: str, role: str) -> dict:
    """跨文件归档报表权限服务函数：仅管理员可归档报表并核对访问策略。"""
    if not enforce_admin_policy(role):
        return {"allowed": False, "status": 403, "report_id": report_id}
    return {"allowed": True, "status": 200, "report_id": report_id}
