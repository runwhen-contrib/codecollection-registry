"""
API endpoints for Plugin versions management.

Two routers are exposed from the same handlers:

  * ``router``          — legacy paths under ``/api/v1/registry/...``
  * ``router_plugins``  — canonical paths under ``/api/v1/plugins/...``

Both answer with identical payloads; the legacy paths carry a
``Deprecation: true`` response header (set in ``app.main``).
"""
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import desc

from app.core.database import get_db
from app.core.visibility import public_only
from app.models.plugin import Plugin
from app.models.version import PluginVersion, VersionCodebundle

router = APIRouter(prefix="/api/v1/registry", tags=["versions"])
router_plugins = APIRouter(prefix="/api/v1/plugins", tags=["versions"])

@router.get("/collections-with-versions")
async def get_plugins_with_versions(
    db: Session = Depends(get_db),
    limit: Optional[int] = Query(None, description="Limit number of plugins returned"),
    offset: Optional[int] = Query(0, description="Offset for pagination")
):
    """
    Get all Plugins with their versions (tags and branches).
    """
    try:
        # Public website endpoint -- hidden Plugins are excluded.
        query = public_only(
            db.query(Plugin).options(
                joinedload(Plugin.versions)
            )
        ).order_by(Plugin.name)

        if limit:
            query = query.offset(offset).limit(limit)
        
        plugins = query.all()
        
        result = []
        for plugin in plugins:
            # Sort versions: main first, then latest tags, then other versions
            sorted_versions = sorted(
                plugin.versions,
                key=lambda v: (
                    v.version_type != 'main',  # main first
                    not v.is_latest,          # latest next
                    v.is_prerelease,          # stable before prerelease
                    v.version_name            # alphabetical
                )
            )
            
            plugin_data = {
                "id": plugin.id,
                "name": plugin.name,
                "slug": plugin.slug,
                "description": plugin.description,
                "repository_url": plugin.git_url,
                "git_url": plugin.git_url,
                "owner": plugin.owner,
                "owner_icon": plugin.owner_icon,
                "git_ref": plugin.git_ref,
                "created_at": plugin.created_at,
                "updated_at": plugin.updated_at,
                "versions": [
                    {
                        "id": version.id,
                        "version_name": version.version_name,
                        "display_name": version.display_name,
                        "description": version.description,
                        "version_type": version.version_type,
                        "git_ref": version.git_ref,
                        "is_latest": version.is_latest,
                        "is_prerelease": version.is_prerelease,
                        "version_date": version.version_date,
                        "synced_at": version.synced_at,
                        "is_active": version.is_active
                    }
                    for version in sorted_versions[:10]  # Limit to 10 versions per plugin
                ]
            }
            result.append(plugin_data)
        
        return result
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error fetching plugins with versions: {str(e)}")

@router_plugins.get("/{plugin_slug}/versions")
@router.get("/collections/{plugin_slug}/versions")
async def get_plugin_versions(
    plugin_slug: str,
    db: Session = Depends(get_db),
    include_inactive: bool = Query(False, description="Include inactive versions")
):
    """
    Get all versions for a specific Plugin.
    """
    plugin = public_only(
        db.query(Plugin).filter(Plugin.slug == plugin_slug)
    ).first()
    
    if not plugin:
        raise HTTPException(status_code=404, detail="Plugin not found")
    
    query = db.query(PluginVersion).filter(
        PluginVersion.plugin_id == plugin.id
    )
    
    if not include_inactive:
        query = query.filter(PluginVersion.is_active == True)
    
    versions = query.order_by(
        PluginVersion.version_type.asc(),  # main first
        desc(PluginVersion.is_latest),     # latest next
        PluginVersion.is_prerelease.asc(), # stable before prerelease
        desc(PluginVersion.version_date)   # newest first
    ).all()
    
    return [
        {
            "id": version.id,
            "version_name": version.version_name,
            "display_name": version.display_name,
            "description": version.description,
            "version_type": version.version_type,
            "git_ref": version.git_ref,
            "is_latest": version.is_latest,
            "is_prerelease": version.is_prerelease,
            "version_date": version.version_date,
            "synced_at": version.synced_at,
            "is_active": version.is_active,
            "codebundle_count": len(version.codebundles)
        }
        for version in versions
    ]

@router_plugins.get("/{plugin_slug}/versions/{version_name}")
@router.get("/collections/{plugin_slug}/versions/{version_name}")
async def get_version_by_name(
    plugin_slug: str,
    version_name: str,
    db: Session = Depends(get_db)
):
    """
    Get a specific version by plugin slug and version name.
    """
    plugin = public_only(
        db.query(Plugin).filter(Plugin.slug == plugin_slug)
    ).first()
    
    if not plugin:
        raise HTTPException(status_code=404, detail="Plugin not found")
    
    version = db.query(PluginVersion).filter(
        PluginVersion.plugin_id == plugin.id,
        PluginVersion.version_name == version_name
    ).first()
    
    if not version:
        raise HTTPException(status_code=404, detail="Version not found")
    
    return {
        "id": version.id,
        "version_name": version.version_name,
        "display_name": version.display_name,
        "description": version.description,
        "version_type": version.version_type,
        "git_ref": version.git_ref,
        "is_latest": version.is_latest,
        "is_prerelease": version.is_prerelease,
        "version_date": version.version_date,
        "synced_at": version.synced_at,
        "is_active": version.is_active,
        # `plugin` is canonical; `codecollection` is the legacy key,
        # removed in the release after this one.
        "plugin": {
            "id": plugin.id,
            "name": plugin.name,
            "slug": plugin.slug,
            "description": plugin.description,
            "repository_url": plugin.git_url,
            "git_url": plugin.git_url
        },
        "codecollection": {
            "id": plugin.id,
            "name": plugin.name,
            "slug": plugin.slug,
            "description": plugin.description,
            "repository_url": plugin.git_url,
            "git_url": plugin.git_url
        }
    }

@router_plugins.get("/{plugin_slug}/latest-version")
@router.get("/collections/{plugin_slug}/latest-version")
async def get_latest_version(
    plugin_slug: str,
    db: Session = Depends(get_db),
    version_type: Optional[str] = Query(None, description="Filter by version type: tag, branch, main")
):
    """
    Get the latest version for a Plugin.
    """
    plugin = public_only(
        db.query(Plugin).filter(Plugin.slug == plugin_slug)
    ).first()
    
    if not plugin:
        raise HTTPException(status_code=404, detail="Plugin not found")
    
    query = db.query(PluginVersion).filter(
        PluginVersion.plugin_id == plugin.id,
        PluginVersion.is_active == True
    )
    
    if version_type:
        query = query.filter(PluginVersion.version_type == version_type)
    
    # Prefer main, then latest tagged versions
    version = query.order_by(
        PluginVersion.version_type == 'main',  # main first
        desc(PluginVersion.is_latest),         # latest next
        desc(PluginVersion.version_date)       # newest first
    ).first()
    
    if not version:
        raise HTTPException(status_code=404, detail="No versions found")
    
    return {
        "id": version.id,
        "version_name": version.version_name,
        "display_name": version.display_name,
        "description": version.description,
        "version_type": version.version_type,
        "git_ref": version.git_ref,
        "is_latest": version.is_latest,
        "is_prerelease": version.is_prerelease,
        "version_date": version.version_date,
        "synced_at": version.synced_at,
        "is_active": version.is_active,
        "codebundle_count": len(version.codebundles)
    }

@router_plugins.get("/{plugin_slug}/versions/{version_name}/skills")
@router.get("/collections/{plugin_slug}/versions/{version_name}/codebundles")
async def get_version_codebundles(
    plugin_slug: str,
    version_name: str,
    db: Session = Depends(get_db),
    limit: Optional[int] = Query(None, description="Limit number of codebundles returned"),
    offset: Optional[int] = Query(0, description="Offset for pagination")
):
    """
    Get all codebundles (Skills) for a specific version.
    """
    plugin = public_only(
        db.query(Plugin).filter(Plugin.slug == plugin_slug)
    ).first()
    
    if not plugin:
        raise HTTPException(status_code=404, detail="Plugin not found")
    
    version = db.query(PluginVersion).filter(
        PluginVersion.plugin_id == plugin.id,
        PluginVersion.version_name == version_name
    ).first()
    
    if not version:
        raise HTTPException(status_code=404, detail="Version not found")
    
    query = db.query(VersionCodebundle).filter(
        VersionCodebundle.version_id == version.id
    ).order_by(VersionCodebundle.name)
    
    if limit:
        query = query.offset(offset).limit(limit)
    
    codebundles = query.all()
    
    return {
        "version": {
            "id": version.id,
            "version_name": version.version_name,
            "display_name": version.display_name,
            "version_type": version.version_type,
            "is_latest": version.is_latest,
            "is_prerelease": version.is_prerelease,
            "version_date": version.version_date
        },
        "codebundles": [
            {
                "id": cb.id,
                "name": cb.name,
                "slug": cb.slug,
                "display_name": cb.display_name,
                "description": cb.description,
                "doc": cb.doc,
                "author": cb.author,
                "support_tags": cb.support_tags,
                "categories": cb.categories,
                "task_count": cb.task_count,
                "sli_count": cb.sli_count,
                "runbook_path": cb.runbook_path,
                "runbook_source_url": cb.runbook_source_url,
                "added_in_version": cb.added_in_version,
                "modified_in_version": cb.modified_in_version,
                "removed_in_version": cb.removed_in_version,
                "discovery_info": cb.discovery_info
            }
            for cb in codebundles
        ]
    }
