from fastapi import APIRouter,Depends,Header,HTTPException
from pydantic import BaseModel
router=APIRouter()
records={"rpt-demo-001":{"created_at":"2026-01-01"}}
class ReportRow(BaseModel): created_at: str
def logged_in(x_demo_role:str=Header("anonymous")):
    if x_demo_role not in ("admin","normal_user"):
        raise HTTPException(401)
    return x_demo_role

def require_admin_scope(role:str=Depends(logged_in)):
    if role!="admin":
        raise HTTPException(403)
    return role

def summary_access(role:str=Depends(require_admin_scope)):
    return role

@router.get("",response_model=list[ReportRow])
def reports(page:int=1,user:str=Depends(logged_in)):
    return list(records.values()) if page>0 else []

@router.get("/export")
def export_report(user:str=Depends(logged_in)):
    return list(records)

@router.get("/{report_id}/summary")
def summary(report_id:str,user:str=Depends(summary_access)):
    return records.get(report_id,{})

@router.delete("/{report_id}")
def delete_report(report_id:str,user:str=Depends(require_admin_scope)):
    return {"removed":records.pop(report_id,None) is not None}
