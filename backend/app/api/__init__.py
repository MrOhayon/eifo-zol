"""HTTP routers.

Convention: ``app.main`` mounts every router with ``prefix="/v1"`` and a tag.
Each router module declares ``router = APIRouter()`` with NO prefix and spells out
the full sub-path on every route, e.g. ``@router.get("/chains")``,
``@router.get("/products/{barcode}/history")``, ``@router.post("/lists/{list_id}/basket")``,
``@router.post("/auth/device")``. This avoids "" vs "/" trailing-slash redirects.

Shared dependencies live in ``app.api.deps`` (location filter, pagination);
the in-range store CTE lives in ``app.services.geo``.
"""
