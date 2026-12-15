from fastapi import FastAPI, Request, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, FileResponse
from typing import List, Optional
from app.core.config import settings
from app.core.database import engine, Base
import logging
import time

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Import all models to ensure they're registered with SQLAlchemy
from app.models import *

# Database tables are now managed via Alembic migrations
# Migrations run automatically on container startup via run_migrations.py

# Create FastAPI app.
#
# IMPORTANT: docs / redoc / openapi.json are mounted under /api/ so they
# are reachable through the production ingress, which only routes /api/*
# to the backend (everything else falls through to the frontend SPA).
# Changing these paths is a breaking change for anyone who has bookmarked
# /docs against a local-only backend; update bookmarks to /api/docs.
app = FastAPI(
    title=settings.PROJECT_NAME,
    description="Interactive RunWhen Skills Registry API — see /api/openapi.yaml for the full spec.",
    version="2.0.0",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)

# Add middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if settings.DEBUG else ["https://yourdomain.com"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Request timing middleware
@app.middleware("http")
async def add_process_time_header(request: Request, call_next):
    start_time = time.time()
    response = await call_next(request)
    process_time = time.time() - start_time
    response.headers["X-Process-Time"] = str(process_time)
    return response

# Legacy alias paths kept working for one release after the CodeCollection ->
# Plugin rename. Every response served from one of these paths carries
# `Deprecation: true` so callers can migrate to the canonical /api/v1/plugins*
# surface. Remove this block in the release after this one.
_LEGACY_PATH_MARKERS = (
    "/api/v1/registry/collections",
    "/api/v1/collections/",
    "/api/v1/catalog/codecollections",
    "/api/v1/admin/collections",
    "/api/v1/admin/inventory/collections",
)

@app.middleware("http")
async def add_deprecation_header(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    if any(marker in path for marker in _LEGACY_PATH_MARKERS):
        response.headers["Deprecation"] = "true"
    return response

# Global exception handler
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error(f"Global exception: {exc}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"}
    )

@app.get("/api/openapi.yaml", include_in_schema=False)
async def openapi_yaml():
    """Serve the hand-written OpenAPI spec as YAML."""
    from pathlib import Path
    spec_path = Path(__file__).parent.parent / "openapi.yaml"
    if spec_path.exists():
        return FileResponse(spec_path, media_type="application/x-yaml")
    from fastapi import HTTPException
    raise HTTPException(status_code=404, detail="openapi.yaml not found")


# / is owned by the frontend SPA in production; this handler is mostly a
# convenience for direct backend access during local development.
@app.get("/", include_in_schema=False)
@app.get("/api", include_in_schema=False)
async def root():
    """Root endpoint"""
    return {
        "message": "RunWhen Skills Registry API",
        "version": "2.0.0",
        "docs": "/api/docs",
        "redoc": "/api/redoc",
        "openapi_json": "/api/openapi.json",
        "openapi_yaml": "/api/openapi.yaml",
        "health": "/api/v1/health"
    }

@app.get("/api/v1/health")
async def health_check():
    """Health check endpoint"""
    try:
        # Test database connection
        from app.core.database import SessionLocal
        from sqlalchemy import text
        db = SessionLocal()
        db.execute(text("SELECT 1"))
        db.close()
        database_status = "connected"
    except Exception as e:
        logger.error(f"Database health check failed: {e}")
        database_status = "disconnected"
    
    return {
        "status": "healthy" if database_status == "connected" else "unhealthy",
        "database": database_status,
        "environment": settings.ENVIRONMENT,
        "version": "1.0.0"
    }

# Include routers
from app.routers import admin, raw_data, admin_crud, task_execution_admin, versions, task_management, admin_inventory, helm_charts, mcp_chat, chat_debug, github_issues, schedule_config, analytics, vector_search, intake, plugin_catalog
app.include_router(admin.router)
app.include_router(raw_data.router)
app.include_router(admin_crud.router)
app.include_router(task_execution_admin.router, prefix="/api/v1")
app.include_router(admin_inventory.router)
# Legacy version paths (/api/v1/registry/...) plus canonical plugin paths
# (/api/v1/plugins/...) — both answer from the same handlers.
app.include_router(versions.router)
app.include_router(versions.router_plugins)
app.include_router(task_management.router)
app.include_router(schedule_config.router)
app.include_router(helm_charts.router, prefix="/api/v1", tags=["helm-charts"])
app.include_router(mcp_chat.router)
app.include_router(chat_debug.router)
app.include_router(github_issues.router, prefix="/api/v1")
app.include_router(analytics.router)
app.include_router(vector_search.router)
app.include_router(intake.router)
# Plugin catalog (PAPI-facing). Sees both public AND hidden Plugins by
# design — PAPI needs to resolve image refs even for hidden plugins.
app.include_router(plugin_catalog.router)

@app.get("/api/v1/plugins")
@app.get("/api/v1/registry/collections")
async def list_plugins():
    """List all plugins with statistics (legacy path `/registry/collections` kept as an alias)."""
    try:
        from app.core.database import SessionLocal
        from app.models import Plugin, Codebundle
        from sqlalchemy import func
        
        db = SessionLocal()
        try:
            from app.core.visibility import public_only
            plugins = public_only(
                db.query(Plugin).filter(Plugin.is_active == True)
            ).all()

            result = []
            for plugin in plugins:
                # Calculate statistics for each plugin
                codebundle_stats = db.query(
                    func.count(Codebundle.id).label('codebundle_count'),
                    func.sum(Codebundle.task_count).label('total_tasks'),
                    func.sum(Codebundle.sli_count).label('total_slis')
                ).filter(
                    Codebundle.plugin_id == plugin.id,
                    Codebundle.is_active == True
                ).first()
                
                codebundle_count = codebundle_stats.codebundle_count or 0
                total_tasks = (codebundle_stats.total_tasks or 0) + (codebundle_stats.total_slis or 0)
                
                result.append({
                    "id": plugin.id,
                    "name": plugin.name,
                    "slug": plugin.slug,
                    "git_url": plugin.git_url,
                    "description": plugin.description,
                    "owner": plugin.owner,
                    "owner_email": plugin.owner_email,
                    "owner_icon": plugin.owner_icon,
                    "git_ref": plugin.git_ref,
                    "last_synced": plugin.last_synced,
                    "is_active": plugin.is_active,
                    "created_at": plugin.created_at,
                    "updated_at": plugin.updated_at,
                    "statistics": {
                        "codebundle_count": codebundle_count,
                        "total_tasks": total_tasks
                    }
                })
            
            return result
        finally:
            db.close()
    except Exception as e:
        logger.error(f"Error listing plugins: {e}")
        return []

@app.get("/api/v1/plugins/{plugin_slug}")
@app.get("/api/v1/registry/collections/{plugin_slug}")
async def get_plugin_by_slug(plugin_slug: str):
    """Get a specific plugin by slug with statistics (legacy `/registry/collections/{slug}` kept as an alias)."""
    try:
        from app.core.database import SessionLocal
        from app.models import Plugin, Codebundle
        from sqlalchemy import func
        
        db = SessionLocal()
        try:
            from app.core.visibility import public_only
            # Find the plugin — hidden Plugins are treated as 404 on the
            # public website even though PAPI can still see them via /catalog.
            plugin = public_only(
                db.query(Plugin).filter(
                    Plugin.slug == plugin_slug,
                    Plugin.is_active == True,
                )
            ).first()

            if not plugin:
                return JSONResponse(
                    status_code=404,
                    content={"detail": f"Plugin '{plugin_slug}' not found"}
                )
            
            # Calculate statistics for this plugin
            codebundle_stats = db.query(
                func.count(Codebundle.id).label('codebundle_count'),
                func.sum(Codebundle.task_count).label('total_tasks'),
                func.sum(Codebundle.sli_count).label('total_slis')
            ).filter(
                Codebundle.plugin_id == plugin.id,
                Codebundle.is_active == True
            ).first()
            
            codebundle_count = codebundle_stats.codebundle_count or 0
            total_tasks = (codebundle_stats.total_tasks or 0) + (codebundle_stats.total_slis or 0)
            
            return {
                "id": plugin.id,
                "name": plugin.name,
                "slug": plugin.slug,
                "git_url": plugin.git_url,
                "description": plugin.description,
                "owner": plugin.owner,
                "owner_email": plugin.owner_email,
                "owner_icon": plugin.owner_icon,
                "git_ref": plugin.git_ref,
                "last_synced": plugin.last_synced,
                "is_active": plugin.is_active,
                "created_at": plugin.created_at,
                "updated_at": plugin.updated_at,
                "statistics": {
                    "codebundle_count": codebundle_count,
                    "total_tasks": total_tasks
                }
            }
        finally:
            db.close()
    except Exception as e:
        logger.error(f"Error getting plugin: {e}")
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error"}
        )


@app.get("/api/v1/registry/tasks")
async def get_all_tasks(
    support_tags: str = None,  # Comma-separated list of tags
    search: str = None,
    collection_slug: str = None,  # legacy alias for plugin_slug
    plugin_slug: str = None,
    limit: int = 100,
    offset: int = 0
):
    """Search Tasks across all Skills (codebundles) with filtering and pagination.

    The path `/api/v1/registry/tasks` and the JSON field `tasks[]` are kept for backward
    compatibility. Each returned item carries a `type` field of `"TaskSet"` (Runbook) or
    `"SLI"` (Monitor). User-facing surfaces (UI, MCP markdown, chat) map these to the
    new vocabulary (Skill, Plugin, Task, Runbook, Monitor).

    Accepts both `plugin_slug` (canonical) and `collection_slug` (legacy alias)."""
    try:
        from app.core.database import SessionLocal
        from app.models import Plugin, Codebundle
        from sqlalchemy import func, and_, or_
        from sqlalchemy.dialects.postgresql import JSONB
        
        db = SessionLocal()
        try:
            from app.core.visibility import public_only
            # Build the query — always join Plugin so we can scope to
            # public-visibility plugins (hidden Plugins and their Skills
            # do not appear on the public registry website).
            query = (
                db.query(Codebundle)
                .join(Plugin, Codebundle.plugin_id == Plugin.id)
                .filter(Codebundle.is_active == True)
            )
            query = public_only(query)

            # Filter by plugin if specified. `plugin_slug` wins; fall back to
            # the legacy `collection_slug` alias.
            selected_slug = plugin_slug or collection_slug
            if selected_slug:
                query = query.filter(Plugin.slug == selected_slug)
            
            # Filter by support tags if specified (multiple tags)
            if support_tags:
                # Parse comma-separated tags
                tag_list = [tag.strip() for tag in support_tags.split(',') if tag.strip()]
                if tag_list:
                    # Use PostgreSQL JSON contains operator with OR logic (match ANY tag)
                    tag_conditions = [
                        func.cast(Codebundle.support_tags, JSONB).op('@>')([tag])
                        for tag in tag_list
                    ]
                    query = query.filter(or_(*tag_conditions))
            
            # Search in display names and descriptions
            if search:
                search_term = f"%{search}%"
                query = query.filter(
                    or_(
                        Codebundle.display_name.ilike(search_term),
                        Codebundle.description.ilike(search_term)
                    )
                )
            
            # Get total codebundle count before pagination
            codebundles_total = query.count()
            
            # Get the GLOBAL task count across ALL matching codebundles (not just the page).
            # Uses the authoritative task_count/sli_count integer fields set by the parser.
            global_task_stats = query.with_entities(
                func.coalesce(func.sum(Codebundle.task_count), 0).label('total_tasks'),
                func.coalesce(func.sum(Codebundle.sli_count), 0).label('total_slis')
            ).first()
            global_total_count = int(global_task_stats.total_tasks) + int(global_task_stats.total_slis)
            
            # Apply pagination
            codebundles = query.offset(offset).limit(limit).all()
            
            # Flatten tasks and SLIs from paginated codebundles
            all_tasks = []
            for codebundle in codebundles:
                # Clean up support tags - remove empty/whitespace-only tags
                clean_support_tags = []
                if codebundle.support_tags:
                    clean_support_tags = [tag.strip() for tag in codebundle.support_tags if tag and tag.strip()]
                
                # Add TaskSet tasks (handle both old string format and new V13 object format)
                if codebundle.tasks:
                    for task in codebundle.tasks:
                        task_desc = codebundle.description
                        read_only = None
                        task_tags = []
                        task_slug = None
                        task_title = None

                        # Handle both old string format and new object format
                        if isinstance(task, str):
                            # Old format - just task name
                            task_name = task
                            task_id = codebundle.task_index.get(task_name, f"{codebundle.id}_task_{hash(task_name) % 10000}")
                        elif isinstance(task, dict):
                            # V13 plugin task object
                            task_title = task.get('title')
                            task_slug = task.get('name')
                            task_name = task_title or task_slug or 'Unknown Task'
                            task_id = task.get('id', f"{codebundle.id}_task_{hash(task_name) % 10000}")
                            task_desc = task.get('description') or task.get('doc') or codebundle.description
                            read_only = task.get('readOnly', True)
                            task_tags = [t.strip() for t in (task.get('tags') or []) if t]
                        else:
                            continue
                        
                        all_tasks.append({
                            "id": task_id,
                            "name": task_name,
                            "title": task_title,
                            "slug": task_slug,
                            "type": "TaskSet",
                            "codebundle_id": codebundle.id,
                            "codebundle_name": codebundle.display_name or codebundle.name,
                            "codebundle_slug": codebundle.slug,
                            "collection_name": codebundle.plugin.name,
                            "collection_slug": codebundle.plugin.slug,
                            # Legacy `collection_*` keys are removed in the release after this one.
                            "plugin_id": codebundle.plugin.id,
                            "plugin_name": codebundle.plugin.name,
                            "plugin_slug": codebundle.plugin.slug,
                            "collection_id": codebundle.plugin.id,
                            "description": task_desc,
                            "read_only": read_only,
                            "task_tags": task_tags,
                            "script": task.get('script') if isinstance(task, dict) else None,
                            "platform": codebundle.discovery_platform,
                            "support_tags": clean_support_tags,
                            "categories": codebundle.categories or [],
                            "author": codebundle.author,
                            "runbook_path": codebundle.runbook_path,
                            "runbook_source_url": codebundle.runbook_source_url,
                            "git_url": codebundle.plugin.git_url,
                            "git_ref": codebundle.plugin.git_ref
                        })
                
                # Add SLI tasks (handle both old string format and new object format)
                if codebundle.slis:
                    for sli in codebundle.slis:
                        # Handle both old string format and new object format
                        if isinstance(sli, str):
                            # Old format - just SLI name
                            sli_name = sli
                        elif isinstance(sli, dict):
                            # New format - SLI object
                            sli_name = sli.get('name', 'Unknown SLI')
                        else:
                            continue
                            
                        # Generate unique SLI ID
                        sli_id = f"{codebundle.id}_sli_{hash(sli_name) % 10000}"
                        
                        all_tasks.append({
                            "id": sli_id,
                            "name": sli_name,
                            "type": "SLI",
                            "codebundle_id": codebundle.id,
                            "codebundle_name": codebundle.display_name or codebundle.name,
                            "codebundle_slug": codebundle.slug,
                            "collection_name": codebundle.plugin.name,
                            "collection_slug": codebundle.plugin.slug,
                            # Legacy `collection_*` keys are removed in the release after this one.
                            "plugin_id": codebundle.plugin.id,
                            "plugin_name": codebundle.plugin.name,
                            "plugin_slug": codebundle.plugin.slug,
                            "collection_id": codebundle.plugin.id,
                            "description": codebundle.description,
                            "script": sli.get('script') if isinstance(sli, dict) else None,
                            "platform": codebundle.discovery_platform,
                            "support_tags": clean_support_tags,
                            "categories": codebundle.categories or [],
                            "author": codebundle.author,
                            "runbook_path": codebundle.runbook_path,
                            "runbook_source_url": codebundle.runbook_source_url,
                            "git_url": codebundle.plugin.git_url,
                            "git_ref": codebundle.plugin.git_ref
                        })
            
            # Get all unique support tags for filtering
            all_support_tags = set()
            all_codebundles = db.query(Codebundle).filter(
                Codebundle.is_active == True,
                Codebundle.support_tags != None
            ).all()
            
            for cb in all_codebundles:
                if cb.support_tags:
                    # Clean up tags (remove empty/whitespace-only tags)
                    clean_tags = [tag.strip() for tag in cb.support_tags if tag and tag.strip()]
                    all_support_tags.update(clean_tags)
            
            return {
                "tasks": all_tasks,
                "total_count": global_total_count,
                "codebundles_count": codebundles_total,
                "support_tags": sorted(list(all_support_tags)),
                "pagination": {
                    "limit": limit,
                    "offset": offset,
                    "has_more": codebundles_total > offset + limit
                }
            }
        finally:
            db.close()
    except Exception as e:
        logger.error(f"Error getting tasks: {e}")
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error"}
        )

@app.get("/api/v1/codebundles")
async def list_codebundles(
    limit: int = Query(50, description="Number of codebundles to return"), 
    offset: int = Query(0, description="Offset for pagination"),
    search: Optional[str] = Query(None, description="Search in name, display_name, or description"),
    collection_id: Optional[int] = Query(None, description="Filter by collection ID (legacy alias for plugin_id)"),
    plugin_id: Optional[int] = Query(None, description="Filter by plugin ID"),
    tags: Optional[str] = Query(None, description="Filter by support tags (comma-separated)"),
    platform: Optional[str] = Query(None, description="Filter by platform"),
    access_level: Optional[str] = Query(None, description="Filter by access level"),
    has_auto_discovery: Optional[bool] = Query(None, description="Filter by auto-discovery capability"),
    sort_by: Optional[str] = Query("name", description="Sort by: name, updated, tasks")
):
    """List codebundles with pagination, search, and filters"""
    try:
        from app.core.database import SessionLocal
        from app.models import Codebundle, Plugin
        import sqlalchemy
        from sqlalchemy import or_, desc, func
        
        db = SessionLocal()
        try:
            from app.core.visibility import public_only
            # Build base query — join the parent CC so we can scope to
            # public-visibility collections.
            query = (
                db.query(Codebundle)
                .join(Plugin, Codebundle.plugin_id == Plugin.id)
                .filter(Codebundle.is_active == True)
            )
            query = public_only(query)

            # Apply search filter — supports natural language queries
            # by splitting into keywords and matching word-by-word
            if search:
                _STOP_WORDS = {
                    'a', 'an', 'the', 'is', 'are', 'was', 'were', 'be', 'been',
                    'am', 'do', 'does', 'did', 'have', 'has', 'had', 'having',
                    'i', 'me', 'my', 'we', 'our', 'you', 'your', 'he', 'she',
                    'it', 'its', 'they', 'them', 'their', 'there', 'here',
                    'and', 'or', 'but', 'if', 'so', 'yet', 'nor', 'not', 'no',
                    'at', 'by', 'for', 'from', 'in', 'into', 'of', 'on', 'to',
                    'up', 'out', 'off', 'with', 'as', 'than', 'too', 'very',
                    'how', 'what', 'when', 'where', 'why', 'which', 'who',
                    'whom', 'this', 'that', 'these', 'those', 'can', 'could',
                    'will', 'would', 'shall', 'should', 'may', 'might',
                    'about', 'over', 'just', 'also', 'some', 'any', 'all',
                }
                raw_words = [w.strip('?.,!:;()[]"\' ') for w in search.split()]
                keywords = [w for w in raw_words
                            if len(w) >= 2 and w.lower() not in _STOP_WORDS]
                # Fallback: if everything was filtered, keep the longest words
                if not keywords:
                    keywords = sorted(raw_words, key=len, reverse=True)[:3]
                
                # support_tags is a JSON column — cast to text for ILIKE
                tags_text = func.cast(Codebundle.support_tags, sqlalchemy.Text)
                
                def _kw_filter(kw):
                    """Match a keyword in any searchable field."""
                    t = f"%{kw}%"
                    return or_(
                        Codebundle.name.ilike(t),
                        Codebundle.display_name.ilike(t),
                        Codebundle.description.ilike(t),
                        Codebundle.doc.ilike(t),
                        tags_text.ilike(t),
                    )
                
                if len(keywords) == 1:
                    # Single keyword: simple substring search
                    query = query.filter(_kw_filter(keywords[0]))
                elif len(keywords) == 2:
                    # Two keywords: require BOTH to match (AND)
                    for kw in keywords:
                        query = query.filter(_kw_filter(kw))
                else:
                    # Natural-language query (4+ keywords):
                    # Use OR matching — a codebundle matches if ANY keyword
                    # appears in its searchable fields.  Results are scored
                    # by how many keywords match so the most relevant bubble up.
                    from sqlalchemy import case, literal
                    keyword_conditions = [_kw_filter(kw) for kw in keywords[:6]]
                    query = query.filter(or_(*keyword_conditions))
                    
                    # Build a weighted relevance score per keyword.
                    # Name/slug matches are much more specific than
                    # description matches (which often contain common words).
                    #   name match:         +4  (most specific)
                    #   display_name match: +3
                    #   tags match:         +3  (curated metadata)
                    #   description match:  +1
                    #   doc match:          +1  (long text, many false positives)
                    score_terms = []
                    for kw in keywords[:6]:
                        t = f"%{kw}%"
                        kw_score = (
                            case((Codebundle.name.ilike(t), literal(4)), else_=literal(0))
                            + case((Codebundle.display_name.ilike(t), literal(3)), else_=literal(0))
                            + case((tags_text.ilike(t), literal(3)), else_=literal(0))
                            + case((Codebundle.description.ilike(t), literal(1)), else_=literal(0))
                            + case((Codebundle.doc.ilike(t), literal(1)), else_=literal(0))
                        )
                        score_terms.append(kw_score)
                    relevance = score_terms[0]
                    for term in score_terms[1:]:
                        relevance = relevance + term
                    
                    # Override default sort: rank by relevance first
                    sort_by = "__relevance__"
                    query = query.order_by(relevance.desc(), Codebundle.name)
            
            # Apply plugin filter. `plugin_id` is canonical; `collection_id`
            # is the legacy alias and still accepted.
            selected_plugin_id = plugin_id or collection_id
            if selected_plugin_id:
                query = query.filter(Codebundle.plugin_id == selected_plugin_id)
            
            # Apply tags filter (match any of the provided tags)
            if tags:
                tag_list = [tag.strip().upper() for tag in tags.split(',')]
                # support_tags is a JSON column — cast to text for ILIKE matching
                tags_as_text = func.cast(Codebundle.support_tags, sqlalchemy.Text)
                tag_conditions = []
                for tag in tag_list:
                    tag_conditions.append(tags_as_text.ilike(f'%{tag}%'))
                if tag_conditions:
                    query = query.filter(or_(*tag_conditions))
            
            # Apply platform filter (case-insensitive: callers may send
            # "kubernetes", "Kubernetes", "POSTGRESQL", ...).
            if platform:
                query = query.filter(
                    func.lower(Codebundle.discovery_platform) == platform.strip().lower()
                )
            
            # Apply access level filter
            if access_level:
                query = query.filter(Codebundle.access_level == access_level)
            
            # Apply auto-discovery filter
            if has_auto_discovery is not None:
                query = query.filter(Codebundle.has_genrules == has_auto_discovery)
            
            # Get total count before pagination
            total_count = query.count()
            
            # Apply sorting (skip if relevance scoring already applied)
            if sort_by == "__relevance__":
                pass  # Already sorted by keyword-match relevance
            elif sort_by == "updated":
                query = query.order_by(desc(Codebundle.git_updated_at), desc(Codebundle.updated_at))
            elif sort_by == "tasks":
                query = query.order_by(desc(Codebundle.task_count))
            else:  # Default to name
                query = query.order_by(Codebundle.name)
            
            # Apply pagination
            codebundles = query.limit(limit).offset(offset).all()
            
            result = []
            for cb in codebundles:
                # Get plugin data separately to avoid lazy loading issues
                plugin = db.query(Plugin).filter(Plugin.id == cb.plugin_id).first()
                plugin_obj = {
                    "id": plugin.id,
                    "name": plugin.name,
                    "slug": plugin.slug,
                    "git_url": plugin.git_url,
                    "git_ref": plugin.git_ref,
                } if plugin else None
                
                result.append({
                    "id": cb.id,
                    "name": cb.name,
                    "slug": cb.slug,
                    "display_name": cb.display_name,
                    "description": cb.description,
                    "doc": cb.doc,
                    "readme": cb.readme,
                    "author": cb.author,
                    "support_tags": cb.support_tags,
                    "tasks": cb.tasks,
                    "slis": cb.slis,
                    "task_count": cb.task_count,
                    "sli_count": cb.sli_count,
                    "runbook_source_url": cb.runbook_source_url,
                    "created_at": cb.created_at,
                    # AI Enhancement fields
                    "enhancement_status": cb.enhancement_status or "pending",
                    "ai_enhanced_description": cb.ai_enhanced_description,
                    "access_level": cb.access_level or "unknown",
                    "data_classifications": cb.data_classifications or {},
                    "minimum_iam_requirements": cb.minimum_iam_requirements or [],
                    "ai_enhanced_metadata": cb.ai_enhanced_metadata or {},
                    "last_enhanced": cb.last_enhanced,
                    # Top-level platform for easy access by MCP / API consumers
                    "platform": cb.discovery_platform,
                    # Discovery information
                    "configuration_type": {
                        "type": "Automatically Discovered" if cb.has_genrules else "Manual",
                        "has_generation_rules": cb.has_genrules,
                        "platform": cb.discovery_platform,
                        "resource_types": cb.discovery_resource_types,
                        "match_patterns": cb.discovery_match_patterns,
                        "templates": cb.discovery_templates,
                        "output_items": cb.discovery_output_items,
                        "level_of_detail": cb.discovery_level_of_detail,
                        "runwhen_directory_path": cb.runwhen_directory_path
                    },
                    # `plugin` is canonical; `codecollection` is the legacy
                    # key, removed in the release after this one.
                    "plugin": plugin_obj,
                    "codecollection": plugin_obj
                })
            
            return {
                "codebundles": result,
                "total_count": total_count,
                "pagination": {
                    "limit": limit,
                    "offset": offset,
                    "has_more": total_count > offset + limit
                }
            }
        finally:
            db.close()
    except Exception as e:
        logger.error(f"Error listing codebundles: {e}")
        return {"codebundles": [], "total_count": 0, "pagination": {"limit": limit, "offset": offset, "has_more": False}}

@app.get("/api/v1/plugins/{plugin_slug}/skills/{skill_slug}")
@app.get("/api/v1/collections/{plugin_slug}/codebundles/{skill_slug}")
async def get_codebundle_by_slug(plugin_slug: str, skill_slug: str):
    """Get a specific skill by plugin slug and skill slug (legacy `/collections/{slug}/codebundles/{slug}` kept as an alias)."""
    try:
        from app.core.database import SessionLocal
        from app.models import Codebundle, Plugin
        
        db = SessionLocal()
        try:
            from app.core.visibility import public_only
            # First find the plugin. Hidden Plugins are treated as 404 from
            # the public website even though PAPI can still resolve them.
            plugin = public_only(
                db.query(Plugin).filter(
                    Plugin.slug == plugin_slug,
                    Plugin.is_active == True,
                )
            ).first()

            if not plugin:
                return JSONResponse(
                    status_code=404,
                    content={"detail": f"Plugin '{plugin_slug}' not found"}
                )
            
            # Then find the codebundle within that plugin
            codebundle = db.query(Codebundle).filter(
                Codebundle.plugin_id == plugin.id,
                Codebundle.slug == skill_slug,
                Codebundle.is_active == True
            ).first()
            
            if not codebundle:
                return JSONResponse(
                    status_code=404,
                    content={"detail": f"Codebundle '{skill_slug}' not found in plugin '{plugin_slug}'"}
                )
            
            return {
                "id": codebundle.id,
                "name": codebundle.name,
                "slug": codebundle.slug,
                "display_name": codebundle.display_name,
                "description": codebundle.description,
                "doc": codebundle.doc,
                "readme": codebundle.readme,
                "author": codebundle.author,
                "support_tags": codebundle.support_tags,
                "tasks": codebundle.tasks,
                "slis": codebundle.slis,
                "task_count": codebundle.task_count,
                "sli_count": codebundle.sli_count,
                "runbook_path": codebundle.runbook_path,
                "sli_path": codebundle.sli_path,
                "runbook_source_url": codebundle.runbook_source_url,
                "created_at": codebundle.created_at,
                "updated_at": codebundle.updated_at,
                "git_updated_at": codebundle.git_updated_at,
                # Configuration variables
                "user_variables": codebundle.user_variables or [],
                # AI Enhancement fields
                "enhancement_status": codebundle.enhancement_status or "pending",
                "ai_enhanced_description": codebundle.ai_enhanced_description,
                "access_level": codebundle.access_level or "unknown",
                "data_classifications": codebundle.data_classifications or {},
                "minimum_iam_requirements": codebundle.minimum_iam_requirements or [],
                "ai_enhanced_metadata": codebundle.ai_enhanced_metadata or {},
                "last_enhanced": codebundle.last_enhanced,
                # Top-level platform for easy access by MCP / API consumers
                "platform": codebundle.discovery_platform,
                # Discovery information
                "configuration_type": {
                    "type": "Automatically Discovered" if codebundle.has_genrules else "Manual",
                    "has_generation_rules": codebundle.has_genrules,
                    "platform": codebundle.discovery_platform,
                    "resource_types": codebundle.discovery_resource_types,
                    "match_patterns": codebundle.discovery_match_patterns,
                    "templates": codebundle.discovery_templates,
                    "output_items": codebundle.discovery_output_items,
                    "level_of_detail": codebundle.discovery_level_of_detail,
                    "runwhen_directory_path": codebundle.runwhen_directory_path
                },
                # `plugin` is canonical; `codecollection` is the legacy key,
                # removed in the release after this one.
                "plugin": {
                    "id": plugin.id,
                    "name": plugin.name,
                    "slug": plugin.slug,
                    "git_url": plugin.git_url,
                    "git_ref": plugin.git_ref,
                },
                "codecollection": {
                    "id": plugin.id,
                    "name": plugin.name,
                    "slug": plugin.slug,
                    "git_url": plugin.git_url,
                    "git_ref": plugin.git_ref,
                }
            }
        finally:
            db.close()
    except Exception as e:
        logger.error(f"Error getting codebundle: {e}")
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error"}
        )

@app.get("/api/v1/registry/recent-codebundles")
async def get_recent_codebundles():
    """Get the 10 most recently updated codebundles based on git update date"""
    try:
        from app.core.database import SessionLocal
        from app.models import Plugin, Codebundle
        from sqlalchemy import desc
        
        db = SessionLocal()
        try:
            from app.core.visibility import public_only
            # Get recent codebundles ordered by git_updated_at only,
            # excluding rw-generic-codecollection and any hidden CCs.
            codebundles = public_only(
                db.query(Codebundle).join(
                    Plugin, Codebundle.plugin_id == Plugin.id
                ).filter(
                    Codebundle.is_active == True,
                    Codebundle.git_updated_at.isnot(None),
                    Plugin.slug != 'rw-generic-codecollection',
                )
            ).order_by(
                desc(Codebundle.git_updated_at)
            ).limit(20).all()
            
            result = []
            for cb in codebundles:
                plugin = db.query(Plugin).filter(
                    Plugin.id == cb.plugin_id
                ).first()
                
                result.append({
                    "id": cb.id,
                    "name": cb.name,
                    "slug": cb.slug,
                    "display_name": cb.display_name or cb.name,
                    "description": cb.description[:150] + "..." if cb.description and len(cb.description) > 150 else cb.description,
                    # `plugin_*` are canonical; `collection_*` are legacy
                    # aliases removed in the release after this one.
                    "plugin_name": plugin.name if plugin else "Unknown",
                    "plugin_slug": plugin.slug if plugin else "",
                    "collection_name": plugin.name if plugin else "Unknown",
                    "collection_slug": plugin.slug if plugin else "",
                    "platform": cb.discovery_platform or "Unknown",
                    "task_count": cb.task_count or 0,
                    "git_updated_at": cb.git_updated_at.isoformat() if cb.git_updated_at else None,
                    "updated_at": cb.updated_at.isoformat() if cb.updated_at else None,
                })
            
            return result
        finally:
            db.close()
    except Exception as e:
        logger.error(f"Error getting recent codebundles: {e}")
        return []


@app.get("/api/v1/registry/recent-tasks")
async def get_recent_tasks():
    """Get the 10 most recently added Tasks (Runbooks / Monitors) based on git update date.

    Path and response field names retained for backward compatibility; `tasks` → `Tasks`."""
    try:
        from app.core.database import SessionLocal
        from app.models import Plugin, Codebundle
        from sqlalchemy import desc
        
        db = SessionLocal()
        try:
            from app.core.visibility import public_only
            # Get codebundles with tasks, ordered by git_updated_at,
            # excluding rw-generic-codecollection and hidden CCs.
            codebundles = public_only(
                db.query(Codebundle).join(
                    Plugin, Codebundle.plugin_id == Plugin.id
                ).filter(
                    Codebundle.is_active == True,
                    Codebundle.git_updated_at.isnot(None),
                    Codebundle.tasks.isnot(None),
                    Plugin.slug != 'rw-generic-codecollection',
                )
            ).order_by(
                desc(Codebundle.git_updated_at)
            ).limit(100).all()
            
            result: List[dict] = []
            task_lists = []
            for cb in codebundles:
                plugin = db.query(Plugin).filter(
                    Plugin.id == cb.plugin_id
                ).first()
                
                # Skip if somehow we got a generic plugin (shouldn't happen)
                if plugin and plugin.slug == 'rw-generic-codecollection':
                    continue
                
                # Extract task names from the codebundle. `title` is the
                # human-readable label; `name` remains the stable tool slug.
                entries = []
                if cb.tasks:
                    for task in cb.tasks:
                        if isinstance(task, str):
                            task_name = task
                            task_slug = task
                        elif isinstance(task, dict):
                            task_name = task.get('title') or task.get('name') or 'Unknown Task'
                            task_slug = task.get('name') or task_name
                        else:
                            continue
                        
                        entries.append({
                            "task_name": task_name,
                            "task_slug": task_slug,
                            "codebundle_name": cb.display_name or cb.name,
                            "codebundle_slug": cb.slug,
                            # `plugin_*` are canonical; `collection_*` are
                            # legacy aliases removed in the release after this one.
                            "plugin_id": plugin.id if plugin else None,
                            "plugin_name": plugin.name if plugin else "Unknown",
                            "plugin_slug": plugin.slug if plugin else "",
                            "collection_id": plugin.id if plugin else None,
                            "collection_name": plugin.name if plugin else "Unknown",
                            "collection_slug": plugin.slug if plugin else "",
                            "git_updated_at": cb.git_updated_at.isoformat() if cb.git_updated_at else None,
                        })
                if entries:
                    task_lists.append(entries)
            
            # Round-robin across skills so the flipboard shows diverse tools
            # instead of five consecutive tools from the same skill.
            index = 0
            while len(result) < 20 and any(index < len(entries) for entries in task_lists):
                for entries in task_lists:
                    if index < len(entries):
                        result.append(entries[index])
                        if len(result) >= 20:
                            break
                index += 1
            
            return result[:20]
        finally:
            db.close()
    except Exception as e:
        logger.error(f"Error getting recent tasks: {e}")
        return []


@app.get("/api/v1/registry/tag-icons")
async def get_tag_icons():
    """Get tag-to-icon mappings from map-tag-icons.yaml"""
    import yaml
    import os
    
    # Try multiple possible locations for the yaml file
    possible_paths = [
        "/app/map-tag-icons.yaml",
        "/workspaces/codecollection-registry/map-tag-icons.yaml",
        os.path.join(os.path.dirname(__file__), "..", "..", "..", "map-tag-icons.yaml"),
        "map-tag-icons.yaml"
    ]
    
    for path in possible_paths:
        if os.path.exists(path):
            try:
                with open(path, 'r') as f:
                    data = yaml.safe_load(f)
                    # Convert to a more usable format: {TAG: icon_url}
                    icon_map = {}
                    for item in data.get('icons', []):
                        url = item.get('url', '')
                        for tag in item.get('tags', []):
                            icon_map[tag.upper()] = url
                    return {"icons": icon_map}
            except Exception as e:
                logger.error(f"Error reading tag icons from {path}: {e}")
                continue
    
    # Fallback to hardcoded defaults if file not found
    logger.warning("map-tag-icons.yaml not found, using defaults")
    return {
        "icons": {
            "KUBERNETES": "https://storage.googleapis.com/runwhen-nonprod-shared-images/icons/kubernetes-icon-color.svg",
            "GKE": "https://storage.googleapis.com/runwhen-nonprod-shared-images/icons/gcp/google_kubernetes_engine/google_kubernetes_engine.svg",
            "AKS": "https://storage.googleapis.com/runwhen-nonprod-shared-images/icons/azure/containers/10023-icon-service-Kubernetes-Services.svg",
            "EKS": "https://storage.googleapis.com/runwhen-nonprod-shared-images/icons/amazon-eks.svg",
            "OPENSHIFT": "https://storage.googleapis.com/runwhen-nonprod-shared-images/icons/OpenShift-LogoType.svg",
            "GCP": "https://storage.googleapis.com/runwhen-nonprod-shared-images/icons/google-cloud-platform.svg",
            "AWS": "https://storage.googleapis.com/runwhen-nonprod-shared-images/icons/Amazon_Web_Services_Logo.svg",
            "AZURE": "https://storage.googleapis.com/runwhen-nonprod-shared-images/icons/azure-icon.svg",
        }
    }


@app.get("/api/v1/registry/stats")
async def get_registry_stats():
    """Get registry-wide statistics for the homepage"""
    try:
        from app.core.database import SessionLocal
        from app.models import Plugin, Codebundle
        from sqlalchemy import func
        
        db = SessionLocal()
        try:
            from app.core.visibility import public_only
            # Count public plugins only — homepage stats shouldn't expose
            # the existence of hidden Plugins.
            plugins_count = public_only(
                db.query(Plugin).filter(Plugin.is_active == True)
            ).count()

            # Count codebundles belonging to public plugins.
            cb_query = (
                db.query(Codebundle)
                .join(Plugin, Codebundle.plugin_id == Plugin.id)
                .filter(Codebundle.is_active == True)
            )
            codebundles_count = public_only(cb_query).count()

            # Count tasks and SLIs using the authoritative integer fields
            # (task_count, sli_count) set by the canonical parser. Scoped to
            # public Plugins so the homepage stays consistent.
            stats = public_only(
                db.query(
                    func.coalesce(func.sum(Codebundle.task_count), 0).label('total_tasks'),
                    func.coalesce(func.sum(Codebundle.sli_count), 0).label('total_slis')
                )
                .join(Plugin, Codebundle.plugin_id == Plugin.id)
                .filter(Codebundle.is_active == True)
            ).first()
            
            total_tasks = int(stats.total_tasks)
            total_slis = int(stats.total_slis)
            total_items = total_tasks + total_slis

            # NOTE: This endpoint intentionally does NOT return a
            # `tasks_over_time` field. Historical task growth is served
            # by /api/v1/analytics/tasks-by-week(-cached), backed by the
            # `compute_task_growth_analytics` Celery task which derives
            # real first-commit dates from each CC's git history. The
            # homepage's TaskGrowthChart consumes that endpoint directly.
            # The old `tasks_over_time` array here was a synthetic
            # 0.4×/0.5×/0.6× ramp left over from scaffolding and was
            # never displayed in the UI.
            return {
                # `plugins` is canonical; `collections` is the legacy alias,
                # removed in the release after this one.
                "plugins": plugins_count,
                "collections": plugins_count,
                "codebundles": codebundles_count,
                "tasks": total_items,
                "slis": total_slis,
            }
        finally:
            db.close()
    except Exception as e:
        logger.error(f"Error getting stats: {e}")
        return {"plugins": 0, "collections": 0, "codebundles": 0, "tasks": 0, "slis": 0}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8000,
        reload=settings.DEBUG,
        log_level="info"
    )
