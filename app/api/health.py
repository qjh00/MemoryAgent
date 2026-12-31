from fastapi import APIRouter

router = APIRouter(tags=["health"])


@router.get("/health/live")
def live() -> dict[str, str]:
    """进程存活检查；不得返回任何配置或数据信息。"""
    return {"status": "ok"}
