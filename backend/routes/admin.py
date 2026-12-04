"""Admin panel: the /admin page and /api/admin/*. Owned by the admin developer.

Every /api/admin route except sign-in must depend on security.require_admin (or
security.require_recent_auth).
"""
from fastapi import APIRouter

router = APIRouter()
