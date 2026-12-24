from fastapi import APIRouter
router=APIRouter()

@router.get("/audit-logs")
def audit_logs():
    return []
