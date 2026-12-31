"""Serve the built single-page app. Registered last, so ``/api`` routes always win."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse


def mount_frontend(app: FastAPI, dist: Path) -> None:
    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str) -> FileResponse:
        """Serve the built SPA. Unknown /api paths stay 404 instead of returning index.html."""
        if path.startswith("api/") or not (dist / "index.html").is_file():
            raise HTTPException(404, "not found")
        target = (dist / path).resolve()
        if path and target.is_file() and target.is_relative_to(dist.resolve()):
            return FileResponse(target)
        return FileResponse(dist / "index.html")
