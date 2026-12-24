from fastapi import APIRouter,Depends
from .report import require_admin_scope
from .. import repo
router=APIRouter()

@router.get("/stats")
def stats(user:str=Depends(require_admin_scope)):
    return repo.statistics()
