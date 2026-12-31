"""``/api/control/settings``: where the pickers read global skills, agents and prompts from."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.catalog_homes import CatalogHomeAware, CatalogHomes
from app.folders import check_folder
from app.providers.base import SessionProvider


class SettingsBody(BaseModel):
    catalog_homes: dict[str, str]


def add_settings_routes(
    router: APIRouter, providers: dict[str, SessionProvider], store: CatalogHomes
) -> None:
    def describe() -> dict[str, Any]:
        configured = store.load()
        out: dict[str, Any] = {}
        for name, provider in providers.items():
            if not isinstance(provider, CatalogHomeAware):
                continue
            path = configured.get(name, "")
            check = check_folder(path) if path else None
            out[name] = {
                "path": path,  # what the person typed ("" = use the default)
                "default": str(provider.home),
                "problem": check.reason if check and not check.ok else "",
                "found": provider.catalog_counts(),  # what the pickers will list right now
            }
        return {"catalog_homes": out}

    @router.get("/settings")
    def get_settings() -> dict[str, Any]:
        return describe()

    @router.put("/settings")
    def put_settings(body: SettingsBody) -> dict[str, Any]:
        cleaned: dict[str, str] = {}
        for name, raw in body.catalog_homes.items():
            if name not in providers:
                raise HTTPException(404, f"unknown provider: {name}")
            if not raw.strip():
                continue  # blank = back to the default
            check = check_folder(raw)
            if not check.ok:
                raise HTTPException(
                    400, f"{name}: {check.reason}"
                )  # nothing is saved on a bad path
            cleaned[name] = check.path
        store.save(cleaned)
        store.apply(providers, cleaned)
        return describe()
