"""
Context factory for providing BackboneContext in different environments.
"""
import os
from typing import Optional
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from chacc_api import BackboneContext


_module_context: Optional[BackboneContext] = None

security = HTTPBearer(auto_error=False)

FILES_MANAGE = "FILES_MANAGE"
FILE_PRIVILEGES = [
    (FILES_MANAGE, "Upload and delete files over HTTP, manage module mappings", "HIGH"),
]


def set_module_context(context: BackboneContext):
    """Set the module context (called by main.py)."""
    global _module_context
    _module_context = context


def get_module_context() -> Optional[BackboneContext]:
    """Get the module context (used by other modules to avoid circular imports)."""
    return _module_context


class ContextFactory:
    """Factory for creating appropriate BackboneContext based on environment."""

    @staticmethod
    def get_context(context: Optional[BackboneContext] = None) -> BackboneContext:
        """
        Get the appropriate context for the current environment.

        Args:
            context: Provided context (when running in backbone)

        Returns:
            BackboneContext instance
        """
        if context is not None:
            return context

        raise RuntimeError(
            "No context provided. This module requires the ChaCC backbone to run. "
            "dev_context has been removed - modules must run within the backbone."
        )

    @staticmethod
    def is_backbone_available() -> bool:
        """Check if we're running within the ChaCC backbone."""
        return os.getenv("CHACC_BACKBONE") == "true"

    @staticmethod
    def require_backbone():
        """Raise error if not running in backbone (for production modules)."""
        if not ContextFactory.is_backbone_available():
            raise RuntimeError(
                "This module requires the ChaCC backbone to run. "
                "dev_context has been removed - modules must run within the backbone."
            )


def get_context(context: Optional[BackboneContext] = None) -> BackboneContext:
    """Get context using the factory."""
    return ContextFactory.get_context(context)


async def get_db():
    """
    Get database session from module context.

    This can be used in FastAPI Depends: db = Depends(get_db)
    """
    context: BackboneContext = get_module_context()
    if context is None:
        raise HTTPException(status_code=500, detail="Module not initialized")
    return await anext(context.get_db())


async def get_async_db():
    """Get async database session from module context.

    Delegates to the backbone's get_async_db which handles session lifecycle
    (creation, rollback on exception, cleanup).
    """
    context = get_module_context()
    if context is None:
        raise HTTPException(status_code=500, detail="Module not initialized")
    
    gen = context.get_db_async()
    db = await anext(gen)
    try:
        yield db
    finally:
        await gen.aclose()


async def ensure_file_privileges(context: BackboneContext) -> None:
    """Register this module's privileges when the authentication module is installed."""
    privilege_service = context.get_service("privilege_service")
    if privilege_service is None:
        return
    try:
        await privilege_service.ensure(FILE_PRIVILEGES)
    except Exception as exc:
        context.logger.warning(f"chacc_file_manager: could not register privileges: {exc}")


async def require_files_manage(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
):
    """FastAPI dependency: the caller must hold ``FILES_MANAGE``.

    Returns the user, or None when no authentication module is installed.
    """
    context = get_module_context()
    if context is None:
        raise HTTPException(status_code=500, detail="Module not initialized")

    has_privileges = context.get_service("has_privileges")
    if has_privileges:
        return await has_privileges(credentials, [FILES_MANAGE])

    # Authentication is installed but too old to check privileges: do not open the routes.
    if context.get_service("get_current_user"):
        raise HTTPException(status_code=500, detail="Privilege check unavailable")
    return None


async def get_redis_client():
    """Get Redis client from module context."""
    context = get_module_context()
    if context is None:
        return None

    redis_service = context.get_service("redis")
    if redis_service is None:
        return None

    try:
        return await redis_service.get_client()
    except Exception:
        return None
