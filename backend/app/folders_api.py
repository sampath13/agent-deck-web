"""``/api/control/folder*``: check a pasted path, choose in Finder, list recent folders."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

from app.folders import FolderPicker, check_folder, recent_folders
from app.indexer import SearchIndex


def add_folder_routes(
    router: APIRouter, index: SearchIndex, jobs_dir: Path, picker: FolderPicker
) -> None:
    picking = asyncio.Lock()  # one native dialog at a time

    @router.get("/folder/check")
    def check(path: str = "") -> dict[str, Any]:
        result = check_folder(path)
        return {"ok": result.ok, "path": result.path, "reason": result.reason}

    @router.get("/folders")
    def recents() -> dict[str, list[str]]:
        return {"folders": recent_folders(index.sessions(), jobs_dir)}

    @router.post("/folder/pick")
    async def pick() -> dict[str, Any]:
        if picking.locked():
            raise HTTPException(409, "A folder dialog is already open.")
        async with picking:
            try:
                chosen = await picker()
            except OSError as exc:
                raise HTTPException(501, str(exc)) from exc
        return {"path": chosen}
