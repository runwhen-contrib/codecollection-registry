"""
Admin CRUD operations for Plugins
Database is the source of truth - no YAML dependency

Canonical paths are under `/api/v1/admin/plugins`; the legacy
`/api/v1/admin/collections` paths are kept as deprecated aliases (a
`Deprecation: true` header is set in `app.main` for the legacy paths).
"""
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from typing import List, Optional
from pydantic import BaseModel
from datetime import datetime, timedelta

from app.core.config import settings
from app.core.database import get_db
from app.models import Plugin, Codebundle, PluginMetrics, SystemMetrics
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

# Simple token-based auth for now
security = HTTPBearer()

def verify_admin_token(credentials: HTTPAuthorizationCredentials = Depends(security)):
    """Verify admin token - in production, use proper JWT or OAuth"""
    if not credentials.credentials.startswith('admin-'):
        raise HTTPException(status_code=401, detail="Invalid admin token")
    return credentials.credentials

router = APIRouter(prefix="/api/v1/admin", tags=["admin-crud"])


# Pydantic models
class PluginCreate(BaseModel):
    name: str
    slug: str
    git_url: str
    description: Optional[str] = None
    owner: Optional[str] = None
    owner_email: Optional[str] = None
    owner_icon: Optional[str] = None
    git_ref: str = "main"
    is_active: bool = True


class PluginUpdate(BaseModel):
    name: Optional[str] = None
    git_url: Optional[str] = None
    description: Optional[str] = None
    owner: Optional[str] = None
    owner_email: Optional[str] = None
    owner_icon: Optional[str] = None
    git_ref: Optional[str] = None
    is_active: Optional[bool] = None


class PluginResponse(BaseModel):
    id: int
    name: str
    slug: str
    git_url: str
    description: Optional[str]
    owner: Optional[str]
    owner_email: Optional[str]
    owner_icon: Optional[str]
    git_ref: str
    is_active: bool
    last_synced: Optional[datetime]
    created_at: datetime
    updated_at: datetime
    codebundle_count: int = 0

    class Config:
        from_attributes = True


class MetricsResponse(BaseModel):
    collection_metrics: List[dict]
    system_metrics: dict
    
    class Config:
        from_attributes = True


@router.get("/plugins", response_model=List[PluginResponse])
@router.get("/collections", response_model=List[PluginResponse])
async def get_all_plugins(
    skip: int = 0,
    limit: int = 100,
    include_inactive: bool = False,
    db: Session = Depends(get_db),
    _: dict = Depends(verify_admin_token)
):
    """Get all Plugins with optional filtering (legacy `/collections` alias)."""
    query = db.query(Plugin)
    
    if not include_inactive:
        query = query.filter(Plugin.is_active == True)
    
    plugins = query.offset(skip).limit(limit).all()
    
    # Add codebundle counts
    result = []
    for plugin in plugins:
        plugin_data = PluginResponse.from_orm(plugin)
        plugin_data.codebundle_count = db.query(Codebundle).filter(
            Codebundle.plugin_id == plugin.id,
            Codebundle.is_active == True
        ).count()
        result.append(plugin_data)
    
    return result


@router.get("/plugins/{plugin_id}", response_model=PluginResponse)
@router.get("/collections/{plugin_id}", response_model=PluginResponse)
async def get_plugin(
    plugin_id: int,
    db: Session = Depends(get_db),
    _: dict = Depends(verify_admin_token)
):
    """Get a specific Plugin by ID (legacy `/collections/{id}` alias)."""
    plugin = db.query(Plugin).filter(Plugin.id == plugin_id).first()
    
    if not plugin:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Plugin with ID {plugin_id} not found"
        )
    
    plugin_data = PluginResponse.from_orm(plugin)
    plugin_data.codebundle_count = db.query(Codebundle).filter(
        Codebundle.plugin_id == plugin.id,
        Codebundle.is_active == True
    ).count()
    
    return plugin_data


@router.post("/plugins", response_model=PluginResponse)
@router.post("/collections", response_model=PluginResponse)
async def create_plugin(
    plugin_data: PluginCreate,
    db: Session = Depends(get_db),
    _: dict = Depends(verify_admin_token)
):
    """Create a new Plugin (legacy `/collections` alias)."""
    
    # Check if slug already exists
    existing = db.query(Plugin).filter(Plugin.slug == plugin_data.slug).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Plugin with slug '{plugin_data.slug}' already exists"
        )
    
    # Create new plugin
    new_plugin = Plugin(
        name=plugin_data.name,
        slug=plugin_data.slug,
        git_url=plugin_data.git_url,
        description=plugin_data.description,
        owner=plugin_data.owner,
        owner_email=plugin_data.owner_email,
        owner_icon=plugin_data.owner_icon,
        git_ref=plugin_data.git_ref,
        is_active=plugin_data.is_active
    )
    
    db.add(new_plugin)
    db.commit()
    db.refresh(new_plugin)
    
    plugin_response = PluginResponse.from_orm(new_plugin)
    plugin_response.codebundle_count = 0
    
    return plugin_response


@router.put("/plugins/{plugin_id}", response_model=PluginResponse)
@router.put("/collections/{plugin_id}", response_model=PluginResponse)
async def update_plugin(
    plugin_id: int,
    plugin_data: PluginUpdate,
    db: Session = Depends(get_db),
    _: dict = Depends(verify_admin_token)
):
    """Update an existing Plugin (legacy `/collections/{id}` alias)."""
    
    plugin = db.query(Plugin).filter(Plugin.id == plugin_id).first()
    
    if not plugin:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Plugin with ID {plugin_id} not found"
        )
    
    # Update fields that were provided
    update_data = plugin_data.dict(exclude_unset=True)
    for field, value in update_data.items():
        setattr(plugin, field, value)
    
    plugin.updated_at = datetime.utcnow()
    
    db.commit()
    db.refresh(plugin)
    
    plugin_response = PluginResponse.from_orm(plugin)
    plugin_response.codebundle_count = db.query(Codebundle).filter(
        Codebundle.plugin_id == plugin.id,
        Codebundle.is_active == True
    ).count()
    
    return plugin_response


@router.delete("/plugins/{plugin_id}")
@router.delete("/collections/{plugin_id}")
async def delete_plugin(
    plugin_id: int,
    hard_delete: bool = False,
    db: Session = Depends(get_db),
    _: dict = Depends(verify_admin_token)
):
    """Delete a Plugin (soft delete by default; legacy `/collections/{id}` alias)."""
    
    plugin = db.query(Plugin).filter(Plugin.id == plugin_id).first()
    
    if not plugin:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Plugin with ID {plugin_id} not found"
        )
    
    if hard_delete:
        # Hard delete - remove from database entirely
        db.delete(plugin)
        message = f"Plugin '{plugin.slug}' permanently deleted"
    else:
        # Soft delete - mark as inactive
        plugin.is_active = False
        plugin.updated_at = datetime.utcnow()
        message = f"Plugin '{plugin.slug}' deactivated"
    
    db.commit()
    
    # `plugin_slug` is canonical; `collection_slug` is the legacy alias,
    # removed in the release after this one.
    return {
        "message": message,
        "plugin_slug": plugin.slug,
        "collection_slug": plugin.slug,
    }


@router.post("/plugins/{plugin_id}/sync")
@router.post("/collections/{plugin_id}/sync")
async def trigger_plugin_sync(
    plugin_id: int,
    db: Session = Depends(get_db),
    _: dict = Depends(verify_admin_token)
):
    """Trigger sync for a specific plugin (legacy `/collections/{id}/sync` alias)."""
    
    plugin = db.query(Plugin).filter(Plugin.id == plugin_id).first()
    
    if not plugin:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Plugin with ID {plugin_id} not found"
        )
    
    # Import and trigger sync task
    from app.tasks.registry_tasks import sync_single_collection_task
    
    task = sync_single_collection_task.apply_async(args=[plugin_id])
    
    return {
        "message": f"Sync triggered for plugin '{plugin.slug}'",
        "task_id": task.id,
        "plugin_slug": plugin.slug,
        "collection_slug": plugin.slug,
    }


@router.post("/plugins/{plugin_id}/parse")
@router.post("/collections/{plugin_id}/parse")
async def trigger_plugin_parse(
    plugin_id: int,
    db: Session = Depends(get_db),
    _: dict = Depends(verify_admin_token)
):
    """Trigger codebundle parsing for a specific plugin (legacy `/collections/{id}/parse` alias)."""
    
    plugin = db.query(Plugin).filter(Plugin.id == plugin_id).first()
    
    if not plugin:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Plugin with ID {plugin_id} not found"
        )
    
    # Import and trigger parse task
    from app.tasks.registry_tasks import parse_collection_codebundles_task
    
    task = parse_collection_codebundles_task.apply_async(args=[plugin_id])
    
    return {
        "message": f"Parsing triggered for plugin '{plugin.slug}'",
        "task_id": task.id,
        "plugin_slug": plugin.slug,
        "collection_slug": plugin.slug,
    }


@router.get("/metrics", response_model=MetricsResponse)
async def get_metrics(
    days: int = 7,
    db: Session = Depends(get_db),
    _: dict = Depends(verify_admin_token)
):
    """Get system and plugin metrics"""
    
    # Get recent plugin metrics
    plugin_metrics = db.query(PluginMetrics).filter(
        PluginMetrics.snapshot_date >= datetime.utcnow() - timedelta(days=days)
    ).all()
    
    # Get recent system metrics
    system_metrics = db.query(SystemMetrics).filter(
        SystemMetrics.snapshot_date >= datetime.utcnow() - timedelta(days=days)
    ).order_by(SystemMetrics.snapshot_date.desc()).first()
    
    return {
        "collection_metrics": [
            {
                # `plugin_id` is canonical; `collection_id` is the legacy
                # alias, removed in the release after this one.
                "plugin_id": m.plugin_id,
                "collection_id": m.plugin_id,
                "codebundle_count": m.codebundle_count,
                "total_task_count": m.total_task_count,
                "enhanced_codebundles": m.enhanced_codebundles,
                "pending_enhancements": m.pending_enhancements,
                "snapshot_date": m.snapshot_date.isoformat()
            }
            for m in plugin_metrics
        ],
        "system_metrics": {
            "total_plugins": system_metrics.total_collections if system_metrics else 0,
            "total_collections": system_metrics.total_collections if system_metrics else 0,
            "total_codebundles": system_metrics.total_codebundles if system_metrics else 0,
            "total_tasks": system_metrics.total_tasks if system_metrics else 0,
            "snapshot_date": system_metrics.snapshot_date.isoformat() if system_metrics else None
        }
    }


@router.post("/seed-from-yaml")
async def seed_database_from_yaml(
    yaml_file_path: str = settings.CODECOLLECTIONS_FILE,
    db: Session = Depends(get_db),
    _: dict = Depends(verify_admin_token)
):
    """Seed database from YAML file - triggers the canonical sync workflow"""
    
    # Use the canonical workflow task (sync → parse → enhance)
    from app.tasks.workflow_tasks import sync_parse_enhance_workflow_task
    
    task = sync_parse_enhance_workflow_task.apply_async()
    
    return {
        "message": "Database seeding triggered (sync → parse → enhance workflow)",
        "task_id": task.id,
        "yaml_file": yaml_file_path
    }


@router.post("/validate-yaml-seed")
async def validate_yaml_seed(
    yaml_file_path: str = settings.CODECOLLECTIONS_FILE,
    db: Session = Depends(get_db),
    _: dict = Depends(verify_admin_token)
):
    """Validate that all YAML entries exist in database by running sync"""
    
    # Use the canonical sync task to ensure YAML entries are in DB
    from app.tasks.registry_tasks import sync_all_plugins_task
    
    task = sync_all_plugins_task.apply_async()
    
    return {
        "message": "YAML seed validation triggered (sync plugins)",
        "task_id": task.id,
        "yaml_file": yaml_file_path
    }
