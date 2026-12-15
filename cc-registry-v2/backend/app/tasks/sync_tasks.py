"""
Synchronization and scheduled tasks
"""
import logging
from typing import Dict, Any, List
from celery import current_task
from app.tasks.celery_app import celery_app
from app.core.database import SessionLocal
from app.models import Plugin, RawYamlData

logger = logging.getLogger(__name__)

@celery_app.task(bind=True)
def sync_collections_task(self, yaml_data: Dict[str, Any] = None):
    """Sync collections from YAML data"""
    try:
        db = SessionLocal()
        
        # Get YAML data from database if not provided
        if not yaml_data:
            raw_yaml = db.query(RawYamlData).filter(RawYamlData.source.in_(["plugins.yaml", "codecollections.yaml"])).first()
            if not raw_yaml:
                raise ValueError("No YAML data found")
            yaml_data = raw_yaml.parsed_data
        
        collections_data = yaml_data.get('codecollections', [])
        synced_plugins = []
        
        for plugin_data in collections_data:
            try:
                slug = plugin_data['slug']
                
                # Check if collection exists
                existing = db.query(Plugin).filter(Plugin.slug == slug).first()
                
                if existing:
                    # Update existing collection
                    existing.name = plugin_data['name']
                    existing.git_url = plugin_data['git_url']
                    existing.description = plugin_data.get('description', '')
                    existing.owner = plugin_data.get('owner', '')
                    existing.owner_email = plugin_data.get('owner_email', '')
                    existing.owner_icon = plugin_data.get('owner_icon', '')
                    existing.git_ref = plugin_data.get('git_ref', 'main')
                    existing.is_active = plugin_data.get('is_active', True)
                    
                    synced_plugins.append({'action': 'updated', 'slug': slug})
                else:
                    # Create new collection
                    plugin = Plugin(
                        name=plugin_data['name'],
                        slug=slug,
                        git_url=plugin_data['git_url'],
                        description=plugin_data.get('description', ''),
                        owner=plugin_data.get('owner', ''),
                        owner_email=plugin_data.get('owner_email', ''),
                        owner_icon=plugin_data.get('owner_icon', ''),
                        git_ref=plugin_data.get('git_ref', 'main'),
                        is_active=plugin_data.get('is_active', True)
                    )
                    db.add(plugin)
                    synced_plugins.append({'action': 'created', 'slug': slug})
                
            except Exception as e:
                logger.error(f"Failed to sync collection {plugin_data.get('slug', 'unknown')}: {e}")
                continue
        
        db.commit()
        
        return {
            'status': 'success',
            'synced_collections': synced_plugins,
            'total_synced': len(synced_plugins),
            'message': f'Successfully synced {len(synced_plugins)} collections'
        }
        
    except Exception as e:
        logger.error(f"Failed to sync collections: {e}")
        raise
    finally:
        db.close()

@celery_app.task(bind=True)
def scheduled_sync_task(self):
    """Scheduled task to sync all data"""
    try:
        logger.info("Starting scheduled sync")
        
        # Import data tasks to avoid circular imports
        from app.tasks.data_tasks import populate_registry_task
        
        # Trigger full registry population
        result = populate_registry_task.apply_async()
        # Note: Not waiting for completion to avoid blocking
        
        return {
            'status': 'success',
            'message': 'Scheduled sync initiated successfully'
        }
        
    except Exception as e:
        logger.error(f"Scheduled sync failed: {e}")
        raise

@celery_app.task(bind=True)
def health_check_task(self):
    """Health check task for monitoring"""
    try:
        db = SessionLocal()
        
        # Check database connection
        plugins_count = db.query(Plugin).count()
        
        # Check Redis connection (implicit through Celery)
        
        return {
            'status': 'healthy',
            'database': 'connected',
            'collections_count': plugins_count,
            'timestamp': str(current_task.request.id),
            'message': 'All systems operational'
        }
        
    except Exception as e:
        logger.error(f"Health check failed: {e}")
        return {
            'status': 'unhealthy',
            'error': str(e),
            'message': 'System health check failed'
        }
    finally:
        db.close()

# Periodic tasks configuration is now in app.tasks.celery_app
