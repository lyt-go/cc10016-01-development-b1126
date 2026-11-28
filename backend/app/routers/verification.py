"""迁徙路线验证接口：证据视图、提交验证（回执）、验证历史查证。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.schemas import VerifyPayload
from app.services.track_verification import (
    evidence_view,
    verification_history,
    verify_route,
)

router = APIRouter(prefix="/api/migration-track", tags=["迁徙路线验证"])


@router.get("/{route_id}/evidence")
def get_evidence_view(route_id: int) -> dict:
    """证据视图：按定位批次核定疑点，含片段、断点、排除记录与处置单。"""
    payload, status = evidence_view(route_id)
    if status != 200:
        raise HTTPException(status_code=status, detail=payload.get("error"))
    return payload


@router.post("/{route_id}/verify")
def submit_verification(route_id: int, payload: VerifyPayload) -> dict:
    """研究员提交验证；回执区分具备证据的候选片段与本次签认的距离。"""
    receipt, status = verify_route(
        route_id,
        order_no=payload.order_no,
        operator=payload.operator,
        role=payload.role,
    )
    if status != 200:
        raise HTTPException(status_code=status, detail=receipt.get("error"))
    return receipt


@router.get("/{route_id}/verification-history")
def get_verification_history(route_id: int) -> dict:
    """查证：既有路线可回看每次验证当时采用的记录。"""
    payload, status = verification_history(route_id)
    if status != 200:
        raise HTTPException(status_code=status, detail=payload.get("error"))
    return payload
