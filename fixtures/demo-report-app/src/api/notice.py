from fastapi import APIRouter
router=APIRouter()

@router.get("/notices")
def notices():
    return ["demo"]
