from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..auth import get_current_user
from ..manager import MailManager
from ..proxy_support import ProxyConfig, test_proxy_connection, validate_proxy_fields
from ..storage import SqliteStorage


class ProxyCreateRequest(BaseModel):
    name: str
    protocol: str = "socks5"
    host: str
    port: int
    username: str = ""
    password: str = ""


class ProxyUpdateRequest(BaseModel):
    name: str
    protocol: str = "socks5"
    host: str
    port: int
    username: str = ""
    password: Optional[str] = None
    clear_password: bool = False


class ProxyTestRequest(BaseModel):
    target: str = "imap-mail.outlook.com:993"


def create_proxy_router(storage: SqliteStorage, manager: MailManager) -> APIRouter:
    router = APIRouter(prefix="/api/proxies", tags=["proxies"])

    def _account_counts() -> dict[int, int]:
        counts: dict[int, int] = {}
        with manager.lock:
            for acc in manager.accounts:
                if acc.proxy_id:
                    counts[acc.proxy_id] = counts.get(acc.proxy_id, 0) + 1
        return counts

    @router.get("")
    def list_proxies(current_user: dict = Depends(get_current_user)) -> dict:
        counts = _account_counts()
        items = [p.to_public_dict(account_count=counts.get(p.id, 0)) for p in storage.list_proxies()]
        return {"success": True, "message": "ok", "data": {"items": items}}

    @router.post("")
    def create_proxy(
        payload: ProxyCreateRequest,
        current_user: dict = Depends(get_current_user),
    ) -> dict:
        try:
            clean = validate_proxy_fields(
                name=payload.name,
                protocol=payload.protocol,
                host=payload.host,
                port=payload.port,
                username=payload.username,
                password=payload.password,
            )
            created = storage.create_proxy(**clean)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        manager.log_event(
            "info",
            "proxy",
            "create",
            created.name,
            "创建代理配置",
            {"id": created.id, "protocol": created.protocol, "host": created.host, "port": created.port},
        )
        return {"success": True, "message": "代理已添加", "data": {"item": created.to_public_dict()}}

    @router.put("/{proxy_id}")
    def update_proxy(
        proxy_id: int,
        payload: ProxyUpdateRequest,
        current_user: dict = Depends(get_current_user),
    ) -> dict:
        try:
            clean = validate_proxy_fields(
                name=payload.name,
                protocol=payload.protocol,
                host=payload.host,
                port=payload.port,
                username=payload.username,
                password=payload.password or "",
            )
            updated = storage.update_proxy(
                proxy_id,
                name=clean["name"],
                protocol=clean["protocol"],
                host=clean["host"],
                port=clean["port"],
                username=clean["username"],
                password=payload.password,
                clear_password=payload.clear_password,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not updated:
            raise HTTPException(status_code=404, detail="代理不存在")
        manager.log_event("info", "proxy", "update", updated.name, "更新代理配置", {"id": proxy_id})
        counts = _account_counts()
        return {
            "success": True,
            "message": "代理已更新",
            "data": {"item": updated.to_public_dict(account_count=counts.get(proxy_id, 0))},
        }

    @router.delete("/{proxy_id}")
    def delete_proxy(
        proxy_id: int,
        current_user: dict = Depends(get_current_user),
    ) -> dict:
        existing = storage.get_proxy(proxy_id)
        if not existing:
            raise HTTPException(status_code=404, detail="代理不存在")
        storage.delete_proxy(proxy_id)
        manager.clear_proxy_references(proxy_id)
        manager.log_event("warn", "proxy", "delete", existing.name, "删除代理配置", {"id": proxy_id})
        return {"success": True, "message": "代理已删除", "data": {}}

    @router.post("/{proxy_id}/test")
    def test_proxy(
        proxy_id: int,
        payload: ProxyTestRequest,
        current_user: dict = Depends(get_current_user),
    ) -> dict:
        proxy = storage.get_proxy(proxy_id)
        if not proxy:
            raise HTTPException(status_code=404, detail="代理不存在")
        result = test_proxy_connection(proxy, target=payload.target)
        if not result.get("ok"):
            raise HTTPException(status_code=400, detail=str(result.get("error") or "代理测试失败"))
        return {"success": True, "message": f"代理连通正常（{result['ms']} ms）", "data": result}

    return router
