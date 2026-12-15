import axios from 'axios';

const API_BASE_URL = process.env.REACT_APP_API_URL || 'http://localhost:8001/api/v1';
console.log('API_BASE_URL:', API_BASE_URL);

const api = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json',
  },
});

// Helper function to get auth token
const getAuthToken = (): string | null => {
  return localStorage.getItem('auth_token');
};

// Add request interceptor for debugging and auth
api.interceptors.request.use(
  (config) => {
    const timestamp = new Date().toISOString().substring(11, 23);
    console.log(`[${timestamp}] 🚀 API Request:`, config.method?.toUpperCase(), config.url);
    
    // Add auth token for admin and tasks endpoints
    if (config.url?.includes('/admin') || config.url?.includes('/tasks')) {
      const token = getAuthToken();
      if (token) {
        config.headers.Authorization = `Bearer ${token}`;
      }
    }
    
    return config;
  },
  (error) => {
    console.error('❌ API Request Error:', error);
    return Promise.reject(error);
  }
);

// Add response interceptor for debugging
api.interceptors.response.use(
  (response) => {
    const timestamp = new Date().toISOString().substring(11, 23);
    const duration = (response.config as any).metadata?.startTime 
      ? Date.now() - (response.config as any).metadata.startTime 
      : '?';
    console.log(`[${timestamp}] ✅ API Response:`, response.status, response.config.url, `(${duration}ms)`);
    return response;
  },
  (error) => {
    const timestamp = new Date().toISOString().substring(11, 23);
    console.error(`[${timestamp}] ❌ API Error:`, error.response?.status, error.config?.url, error.response?.data || error.message);
    return Promise.reject(error);
  }
);

export interface Plugin {
  id: number;
  name: string;
  slug: string;
  git_url: string;
  description: string;
  owner: string;
  owner_email: string;
  owner_icon: string;
  git_ref: string;
  last_synced: string | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
  statistics?: {
    codebundle_count: number;
    total_tasks: number;
  };
  versions?: PluginVersion[];
}

/**
 * A Skill as it appeared inside a single Plugin version.
 * Renamed from `VersionCodebundle`; the "codebundle" identifier only
 * survives in the Skill/Task layer, not in the Plugin layer.
 */
export interface VersionSkill {
  id: number;
  name: string;
  slug: string;
  display_name: string | null;
  description: string | null;
  author: string | null;
  support_tags: string[];
  categories: string[];
  task_count: number;
  sli_count: number;
  runbook_path: string | null;
  runbook_source_url: string | null;
  added_in_version: boolean;
  modified_in_version: boolean;
  removed_in_version: boolean;
  discovery_info: any;
}

export interface PluginVersion {
  id: number;
  version_name: string;
  git_ref: string;
  display_name: string | null;
  description: string | null;
  version_type: string;
  is_latest: boolean;
  is_prerelease: boolean;
  version_date: string | null;
  synced_at: string | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
  codebundle_count: number;
  codebundles?: VersionSkill[];
  plugin?: {
    id: number;
    name: string;
    slug: string;
    description: string;
    repository_url: string;
  };
  /**
   * @deprecated Legacy key returned by older backend builds. Read `plugin`
   * first and fall back to this. Removed in a later release.
   */
  codecollection?: {
    id: number;
    name: string;
    slug: string;
    description: string;
    repository_url: string;
  };
}

export interface ConfigurationType {
  type: 'Automatically Discovered' | 'Manual';
  has_generation_rules: boolean;
  platform: string | null;
  resource_types: string[];
  match_patterns: any[];
  templates: string[];
  output_items: any[];
  level_of_detail: string | null;
  runwhen_directory_path: string | null;
}

// Backwards compatibility alias
export type DiscoveryInfo = ConfigurationType;

export interface CodeBundle {
  id: number;
  name: string;
  slug: string;
  display_name: string;
  description: string;
  doc: string;
  readme: string | null;
  author: string;
  support_tags: string[];
  tasks: Array<{
    id?: string;
    name: string;
    title?: string;
    doc?: string;
    description?: string;
    tags?: string[];
    readOnly?: boolean;
    destructive?: boolean;
    dryRun?: boolean;
    idempotent?: boolean | null;
    script?: string;
    timeout?: string;
    permissions?: string[];
    inputs?: Record<string, any>;
    settings?: Record<string, any>;
    outputs?: Record<string, any>;
  } | string> | null;
  slis: Array<{name: string; doc: string; tags: string[]} | string> | null;
  task_count: number;
  sli_count: number;
  runbook_source_url: string;
  created_at: string;
  updated_at: string;
  git_updated_at: string | null;
  configuration_type: ConfigurationType;
  discovery_platform?: string;
  // Backwards compatibility
  discovery?: DiscoveryInfo;
  // AI Enhancement fields
  ai_enhanced_description?: string;
  access_level?: 'read-only' | 'read-write' | 'unknown';
  data_classifications?: Record<string, { label: string; count: number }>;
  minimum_iam_requirements?: string[];
  enhancement_status?: 'pending' | 'processing' | 'completed' | 'failed';
  last_enhanced?: string;
  ai_enhanced_metadata?: {
    enhanced_tasks?: Array<{
      name: string;
      description: string;
      documentation: string;
      tags: string[];
      steps: string[];
      ai_purpose?: string;
      ai_function?: string;
      ai_requirements?: string[];
    }>;
    model_used?: string;
    enhanced_at?: string;
    service_provider?: string;
    [key: string]: any;
  };
  plugin?: {
    id: number;
    name: string;
    slug: string;
    git_url: string;
    git_ref?: string;
  } | null;
  /**
   * @deprecated Legacy key returned by older backend builds. Read `plugin`
   * first and fall back to this. Removed in a later release.
   */
  codecollection?: {
    id: number;
    name: string;
    slug: string;
    git_url: string;
    git_ref?: string;
  } | null;
  user_variables?: Array<{
    name: string;
    type: string;
    description: string;
    pattern?: string;
    example?: string;
    default?: string | null;
    scope?: 'setting' | 'input' | string;
    task?: string | null;
    required?: boolean;
  }>;
}

export interface Task {
  id: string;
  name: string;
  title?: string | null;
  slug?: string | null;
  type: 'TaskSet' | 'SLI' | 'CodeBundle';
  codebundle_id: number;
  codebundle_name: string;
  codebundle_slug: string;
  plugin_id?: number;
  plugin_name?: string;
  plugin_slug?: string;
  /**
   * @deprecated Legacy keys returned by older backend builds. Read the
   * `plugin_*` keys first and fall back to these. Removed in a later release.
   */
  collection_name?: string;
  collection_slug?: string;
  description: string;
  read_only?: boolean | null;
  task_tags?: string[];
  script?: string | null;
  platform?: string | null;
  support_tags: string[];
  categories: string[];
  author: string;
  runbook_path: string;
  runbook_source_url: string;
  git_url: string;
  git_ref?: string;
}

export interface HelmChart {
  id: number;
  name: string;
  description: string;
  repository_url: string;
  home_url?: string;
  source_urls: string[];
  maintainers: any[];
  keywords: string[];
  last_synced_at?: string;
  version_count: number;
  latest_version?: {
    version: string;
    app_version?: string;
    created_date?: string;
  };
}

export interface HelmChartVersion {
  id: number;
  version: string;
  app_version?: string;
  description?: string;
  created_date?: string;
  digest?: string;
  is_latest: boolean;
  is_prerelease: boolean;
  is_deprecated: boolean;
  synced_at?: string;
  values_schema?: any;
  default_values?: any;
  chart?: {
    id: number;
    name: string;
    description: string;
    repository_url: string;
  };
}

export interface HelmChartTemplate {
  id: number;
  name: string;
  description: string;
  category: string;
  template_values: any;
  required_fields: string[];
  is_default: boolean;
  sort_order: number;
}

export interface TasksResponse {
  tasks: Task[];
  total_count: number;
  codebundles_count: number;
  support_tags: string[];
  pagination: {
    limit: number;
    offset: number;
    has_more: boolean;
  };
}

export const apiService = {
  // Health check - tests frontend to backend connectivity
  async getHealth() {
    console.log('API: Testing frontend to backend connectivity...');
    try {
      const response = await api.get('/health');
      console.log('API: Backend health response:', response.data);
      
      // Return frontend-specific health info
      return {
        frontend_status: 'connected',
        backend_status: response.data.status,
        backend_database: response.data.database,
        api_base_url: API_BASE_URL,
        connection_test: 'success',
        timestamp: new Date().toISOString()
      };
    } catch (error) {
      console.error('API: Frontend to backend connection failed:', error);
      return {
        frontend_status: 'disconnected',
        backend_status: 'unreachable',
        backend_database: 'unknown',
        api_base_url: API_BASE_URL,
        connection_test: 'failed',
        error: error instanceof Error ? error.message : String(error),
        timestamp: new Date().toISOString()
      };
    }
  },

  // Registry Stats
  // NOTE: historical task growth is served separately by
  // /api/v1/analytics/tasks-by-week (see getTasksByWeek below), backed
  // by real git-history analysis. This endpoint is just live counts.
  async getRegistryStats(): Promise<{
    plugins?: number;
    /**
     * @deprecated Legacy alias for `plugins`, returned by older backend
     * builds. Removed in a later release.
     */
    collections: number;
    codebundles: number;
    tasks: number;
    slis: number;
  }> {
    const response = await api.get('/registry/stats');
    return response.data;
  },

  // Recent Codebundles
  async getRecentCodebundles(): Promise<Array<{
    id: number;
    name: string;
    slug: string;
    display_name: string;
    description: string;
    plugin_name?: string;
    plugin_slug?: string;
    /**
     * @deprecated Legacy aliases for `plugin_name` / `plugin_slug`. Removed
     * in a later release.
     */
    collection_name: string;
    collection_slug: string;
    platform: string;
    task_count: number;
    git_updated_at: string | null;
    updated_at: string | null;
  }>> {
    const response = await api.get('/registry/recent-codebundles');
    return response.data;
  },

  // Recent Tasks
  async getRecentTasks(): Promise<Array<{
    task_name: string;
    codebundle_name: string;
    codebundle_slug: string;
    plugin_id?: number | null;
    plugin_name?: string;
    plugin_slug?: string;
    /**
     * @deprecated Legacy aliases for the `plugin_*` keys. Removed in a later
     * release.
     */
    collection_id?: number | null;
    collection_name: string;
    collection_slug: string;
    git_updated_at: string | null;
  }>> {
    const response = await api.get('/registry/recent-tasks');
    return response.data;
  },

  // Tag Icons (from map-tag-icons.yaml)
  async getTagIcons(): Promise<{ icons: Record<string, string> }> {
    const response = await api.get('/registry/tag-icons');
    return response.data;
  },

  // Plugins
  async getPlugins(): Promise<Plugin[]> {
    console.log('API: Getting plugins from', `${API_BASE_URL}/plugins`);
    const response = await api.get('/plugins');
    console.log('API: Plugins response:', response.data);
    return response.data;
  },

  async getPlugin(id: number): Promise<Plugin> {
    const response = await api.get(`/plugins/${id}`);
    return response.data;
  },

  async getPluginBySlug(slug: string): Promise<Plugin> {
    console.log('API: Getting plugin by slug', `${API_BASE_URL}/plugins/${slug}`);
    const response = await api.get(`/plugins/${slug}`);
    console.log('API: Plugin response:', response.data);
    return response.data;
  },

  // Deprecated Plugin aliases (the CodeCollection layer was renamed to
  // Plugin). Each alias is removed in a later release.
  /** @deprecated Use `getPlugins`. Removed in a later release. */
  async getCodeCollections(): Promise<Plugin[]> {
    return this.getPlugins();
  },

  /** @deprecated Use `getPlugin`. Removed in a later release. */
  async getCodeCollection(id: number): Promise<Plugin> {
    return this.getPlugin(id);
  },

  /** @deprecated Use `getPluginBySlug`. Removed in a later release. */
  async getCodeCollectionBySlug(slug: string): Promise<Plugin> {
    return this.getPluginBySlug(slug);
  },

  // CodeBundles
  async getCodeBundles(params?: {
    skip?: number;
    limit?: number;
    plugin_id?: number;
    /** @deprecated Legacy alias for `plugin_id`. Removed in a later release. */
    collection_id?: number;
    search?: string;
    tags?: string;
    platform?: string;
    access_level?: string;
    has_auto_discovery?: boolean;
    sort_by?: string;
  }): Promise<{codebundles: CodeBundle[], total_count: number, pagination: {limit: number, offset: number, has_more: boolean}}> {
    // Send the canonical `plugin_id`; fall back to the legacy `collection_id`.
    const { collection_id, ...rest } = params || {};
    const requestParams = {
      ...rest,
      ...((params?.plugin_id ?? collection_id) != null
        ? { plugin_id: params?.plugin_id ?? collection_id }
        : {}),
    };
    console.log('API: Getting codebundles from', `${API_BASE_URL}/codebundles`, 'with params:', requestParams);
    const response = await api.get('/codebundles', { params: requestParams });
    console.log('API: Codebundles response:', response.data);
    return response.data;
  },

  async getCodeBundle(id: number): Promise<CodeBundle> {
    const response = await api.get(`/codebundles/${id}`);
    return response.data;
  },

  async getSkillBySlug(pluginSlug: string, skillSlug: string): Promise<CodeBundle> {
    console.log('API: Getting skill by slug', `${API_BASE_URL}/plugins/${pluginSlug}/skills/${skillSlug}`);
    const response = await api.get(`/plugins/${pluginSlug}/skills/${skillSlug}`);
    console.log('API: Skill response:', response.data);
    return response.data;
  },

  /** @deprecated Use `getSkillBySlug`. Removed in a later release. */
  async getCodeBundleBySlug(collectionSlug: string, codebundleSlug: string): Promise<CodeBundle> {
    return this.getSkillBySlug(collectionSlug, codebundleSlug);
  },

  // Tasks
  async getAllTasks(params?: {
    support_tags?: string[];
    search?: string;
    plugin_slug?: string;
    /** @deprecated Legacy alias for `plugin_slug`. Removed in a later release. */
    collection_slug?: string;
    limit?: number;
    offset?: number;
  }): Promise<TasksResponse> {
    console.log('API: Getting all tasks from', `${API_BASE_URL}/registry/tasks`, 'with params:', params);
    const searchParams = new URLSearchParams();
    if (params?.support_tags && params.support_tags.length > 0) {
      searchParams.append('support_tags', params.support_tags.join(','));
    }
    if (params?.search) searchParams.append('search', params.search);
    // Send the canonical `plugin_slug`; fall back to the legacy `collection_slug`.
    const pluginSlug = params?.plugin_slug ?? params?.collection_slug;
    if (pluginSlug) searchParams.append('plugin_slug', pluginSlug);
    if (params?.limit) searchParams.append('limit', params.limit.toString());
    if (params?.offset) searchParams.append('offset', params.offset.toString());
    
    const queryString = searchParams.toString();
    const response = await api.get(`/registry/tasks${queryString ? `?${queryString}` : ''}`);
    console.log('API: Tasks response:', response.data);
    return response.data;
  },

  // Admin endpoints
  async getPopulationStatus(token: string) {
    const response = await api.get('/admin/population-status', {
      headers: { Authorization: `Bearer ${token}` }
    });
    return response.data;
  },

  async getAiEnhancementStatus(token: string) {
    const response = await api.get('/admin/ai-enhancement/status', {
      headers: { Authorization: `Bearer ${token}` }
    });
    return response.data;
  },

  async runAiEnhancement(token: string, limit: number = 10) {
    const response = await api.post(`/admin/ai-enhancement/run?limit=${limit}`, {}, {
      headers: { Authorization: `Bearer ${token}` }
    });
    return response.data;
  },

  async triggerDataPopulation(token: string) {
    const response = await api.post('/admin/populate-data', {}, {
      headers: { Authorization: `Bearer ${token}` }
    });
    return response.data;
  },

  async clearAllData(token: string) {
    const response = await api.post('/admin/clear-data', {}, {
      headers: { Authorization: `Bearer ${token}` }
    });
    return response.data;
  },

  // NOTE: The legacy /api/v1/tasks/* trigger surface was removed.
  // All task triggers now flow through /api/v1/schedules/{name}/trigger
  // (configured in schedules.yaml + exposed by the Schedules admin tab).
  // For task observability use /api/v1/task-management/tasks/{running,history}.

  // Admin CRUD endpoints
  async getAdminPlugins(token: string, includeInactive: boolean = false) {
    const response = await api.get('/admin/plugins', {
      params: { include_inactive: includeInactive },
      headers: { Authorization: `Bearer ${token}` }
    });
    return response.data;
  },

  async getAdminPlugin(token: string, pluginId: number) {
    const response = await api.get(`/admin/plugins/${pluginId}`, {
      headers: { Authorization: `Bearer ${token}` }
    });
    return response.data;
  },

  async createAdminPlugin(token: string, pluginData: any) {
    const response = await api.post('/admin/plugins', pluginData, {
      headers: { Authorization: `Bearer ${token}` }
    });
    return response.data;
  },

  async updateAdminPlugin(token: string, pluginId: number, pluginData: any) {
    const response = await api.put(`/admin/plugins/${pluginId}`, pluginData, {
      headers: { Authorization: `Bearer ${token}` }
    });
    return response.data;
  },

  async deleteAdminPlugin(token: string, pluginId: number, hardDelete: boolean = false) {
    const response = await api.delete(`/admin/plugins/${pluginId}`, {
      params: { hard_delete: hardDelete },
      headers: { Authorization: `Bearer ${token}` }
    });
    return response.data;
  },

  // Deprecated Plugin aliases. Each is removed in a later release.
  /** @deprecated Use `getAdminPlugins`. Removed in a later release. */
  async getCollections(token: string, includeInactive: boolean = false) {
    return this.getAdminPlugins(token, includeInactive);
  },

  /** @deprecated Use `getAdminPlugin`. Removed in a later release. */
  async getCollection(token: string, collectionId: number) {
    return this.getAdminPlugin(token, collectionId);
  },

  /** @deprecated Use `createAdminPlugin`. Removed in a later release. */
  async createCollection(token: string, collectionData: any) {
    return this.createAdminPlugin(token, collectionData);
  },

  /** @deprecated Use `updateAdminPlugin`. Removed in a later release. */
  async updateCollection(token: string, collectionId: number, collectionData: any) {
    return this.updateAdminPlugin(token, collectionId, collectionData);
  },

  /** @deprecated Use `deleteAdminPlugin`. Removed in a later release. */
  async deleteCollection(token: string, collectionId: number, hardDelete: boolean = false) {
    return this.deleteAdminPlugin(token, collectionId, hardDelete);
  },

  async getAdminMetrics(token: string, days: number = 7) {
    const response = await api.get('/admin/metrics', {
      params: { days },
      headers: { Authorization: `Bearer ${token}` }
    });
    return response.data;
  },

  // AI Configuration: Now managed via environment variables (az.secret)
  // See: AZURE_OPENAI_API_KEY, AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_DEPLOYMENT_NAME

  // Admin Inventory endpoints
  async getInventoryStats(token: string) {
    const response = await api.get('/admin/inventory/stats', {
      headers: { Authorization: `Bearer ${token}` }
    });
    return response.data;
  },

  async getInventoryCodebundles(token: string, params: any = {}) {
    // Send the canonical `plugin_slug`; fall back to the legacy `collection_slug`.
    const { collection_slug, ...rest } = params || {};
    const pluginSlug = params?.plugin_slug ?? collection_slug;
    const requestParams = pluginSlug ? { ...rest, plugin_slug: pluginSlug } : rest;
    const response = await api.get('/admin/inventory/codebundles', {
      headers: { Authorization: `Bearer ${token}` },
      params: requestParams
    });
    return response.data;
  },

  async getInventoryPlugins(token: string, params: any = {}) {
    const response = await api.get('/admin/inventory/plugins', {
      headers: { Authorization: `Bearer ${token}` },
      params
    });
    return response.data;
  },

  /** @deprecated Use `getInventoryPlugins`. Removed in a later release. */
  async getInventoryCollections(token: string, params: any = {}) {
    return this.getInventoryPlugins(token, params);
  },

  async getInventoryCodebundle(token: string, codebundleId: number) {
    const response = await api.get(`/admin/inventory/codebundles/${codebundleId}`, {
      headers: { Authorization: `Bearer ${token}` }
    });
    return response.data;
  },

  // Plugin Image Catalog (PAPI-facing, public/unauthenticated).
  // These mirror app/routers/plugin_catalog.py — read-only views of what
  // the image-sync task has discovered in each Plugin's OCI registry.
  async getCatalogList(params: {
    visibility?: 'public' | 'hidden';
    only_with_image?: boolean;
  } = {}) {
    const response = await api.get('/catalog/plugins', { params });
    return response.data;
  },

  async getCatalogDetail(slug: string) {
    const response = await api.get(`/catalog/plugins/${slug}`);
    return response.data;
  },

  // Version management endpoints
  async triggerSyncAllVersions(token: string) {
    const response = await api.post('/admin/sync-all-versions', {}, {
      headers: { Authorization: `Bearer ${token}` }
    });
    return response.data;
  },

  async triggerSyncPluginVersions(token: string, pluginId: number) {
    const response = await api.post(`/admin/sync-collection-versions/${pluginId}`, {}, {
      headers: { Authorization: `Bearer ${token}` }
    });
    return response.data;
  },

  /** @deprecated Use `triggerSyncPluginVersions`. Removed in a later release. */
  async triggerSyncCollectionVersions(token: string, collectionId: number) {
    return this.triggerSyncPluginVersions(token, collectionId);
  },

  async getVersionsStatus(token: string) {
    const response = await api.get('/admin/versions-status', {
      headers: { Authorization: `Bearer ${token}` }
    });
    return response.data;
  },

  // Version endpoints
  async getPluginVersions(
    pluginSlug: string, 
    includeInactive: boolean = false
  ): Promise<PluginVersion[]> {
    console.log('API: Getting versions for plugin', pluginSlug);
    const params = new URLSearchParams();
    if (includeInactive) params.append('include_inactive', 'true');
    
    const response = await api.get(`/plugins/${pluginSlug}/versions?${params.toString()}`);
    console.log('API: Versions response:', response.data);
    return response.data;
  },

  /** @deprecated Use `getPluginVersions`. Removed in a later release. */
  async getCollectionVersions(
    collectionSlug: string, 
    includeInactive: boolean = false
  ): Promise<PluginVersion[]> {
    return this.getPluginVersions(collectionSlug, includeInactive);
  },

  async getVersionByName(
    pluginSlug: string, 
    versionName: string
  ): Promise<PluginVersion> {
    console.log('API: Getting version by name', pluginSlug, versionName);
    
    const response = await api.get(`/plugins/${pluginSlug}/versions/${versionName}`);
    console.log('API: Version response:', response.data);
    return response.data;
  },

  async getLatestVersion(
    pluginSlug: string, 
    versionType?: string
  ): Promise<PluginVersion> {
    console.log('API: Getting latest version for plugin', pluginSlug);
    const params = new URLSearchParams();
    if (versionType) params.append('version_type', versionType);
    
    const response = await api.get(`/plugins/${pluginSlug}/latest-version?${params.toString()}`);
    console.log('API: Latest version response:', response.data);
    return response.data;
  },

  async getPluginsWithVersions(
    includeInactive: boolean = false
  ): Promise<Plugin[]> {
    console.log('API: Getting plugins with versions');
    const params = new URLSearchParams();
    if (includeInactive) params.append('include_inactive', 'true');
    
    // No canonical `/plugins/...-with-versions` path exists yet, so this
    // still uses the legacy `/registry/collections-with-versions` endpoint.
    const response = await api.get(`/registry/collections-with-versions?${params.toString()}`);
    console.log('API: Plugins with versions response:', response.data);
    return response.data;
  },

  /** @deprecated Use `getPluginsWithVersions`. Removed in a later release. */
  async getCollectionsWithVersions(
    includeInactive: boolean = false
  ): Promise<Plugin[]> {
    return this.getPluginsWithVersions(includeInactive);
  },

  async getVersionSkills(
    pluginSlug: string, 
    versionName: string,
    limit?: number,
    offset?: number
  ): Promise<{version: PluginVersion, codebundles: VersionSkill[]}> {
    console.log('API: Getting skills for version', pluginSlug, versionName);
    const params = new URLSearchParams();
    if (limit) params.append('limit', limit.toString());
    if (offset) params.append('offset', offset.toString());
    
    const response = await api.get(`/plugins/${pluginSlug}/versions/${versionName}/skills?${params.toString()}`);
    console.log('API: Version skills response:', response.data);
    return response.data;
  },

  /** @deprecated Use `getVersionSkills`. Removed in a later release. */
  async getVersionCodebundles(
    collectionSlug: string, 
    versionName: string,
    limit?: number,
    offset?: number
  ): Promise<{version: PluginVersion, codebundles: VersionSkill[]}> {
    return this.getVersionSkills(collectionSlug, versionName, limit, offset);
  },

  // Task Management endpoints
  async getTaskHistory(
    token: string,
    limit: number = 50,
    offset: number = 0,
    taskType?: string,
    status?: string
  ) {
    console.log('API: Getting task history');
    const params = new URLSearchParams();
    params.append('limit', limit.toString());
    params.append('offset', offset.toString());
    if (taskType) params.append('task_type', taskType);
    if (status) params.append('status', status);
    
    const response = await api.get(`/task-management/tasks?${params.toString()}`, {
      headers: { Authorization: `Bearer ${token}` }
    });
    console.log('API: Task history response:', response.data);
    return response.data;
  },

  async getRunningTasks(token: string) {
    console.log('API: Getting running tasks');
    const response = await api.get('/task-management/tasks/running', {
      headers: { Authorization: `Bearer ${token}` }
    });
    console.log('API: Running tasks response:', response.data);
    return response.data;
  },

  async getTaskStatus(token: string, taskId: string) {
    console.log('API: Getting task status for', taskId);
    const response = await api.get(`/task-management/tasks/${taskId}`, {
      headers: { Authorization: `Bearer ${token}` }
    });
    console.log('API: Task status response:', response.data);
    return response.data;
  },

  async getTaskStats(token: string, days: number = 7) {
    console.log('API: Getting task stats');
    const response = await api.get(`/task-management/stats?days=${days}`, {
      headers: { Authorization: `Bearer ${token}` }
    });
    console.log('API: Task stats response:', response.data);
    return response.data;
  },

  // Helm Chart endpoints
  async getHelmCharts(includeInactive: boolean = false): Promise<HelmChart[]> {
    console.log('API: Getting helm charts');
    const params = new URLSearchParams();
    if (includeInactive) params.append('include_inactive', 'true');
    
    const response = await api.get(`/helm-charts?${params.toString()}`);
    console.log('API: Helm charts response:', response.data);
    return response.data;
  },

  async getHelmChart(chartName: string): Promise<HelmChart & { versions: HelmChartVersion[] }> {
    console.log('API: Getting helm chart', chartName);
    const response = await api.get(`/helm-charts/${chartName}`);
    console.log('API: Helm chart response:', response.data);
    return response.data;
  },

  async getHelmChartVersion(
    chartName: string, 
    version: string, 
    includeSchema: boolean = true, 
    includeDefaults: boolean = true
  ): Promise<HelmChartVersion> {
    console.log('API: Getting helm chart version', chartName, version);
    const params = new URLSearchParams();
    if (!includeSchema) params.append('include_schema', 'false');
    if (!includeDefaults) params.append('include_defaults', 'false');
    
    const response = await api.get(`/helm-charts/${chartName}/versions/${version}?${params.toString()}`);
    console.log('API: Helm chart version response:', response.data);
    return response.data;
  },

  async getLatestHelmChartVersion(
    chartName: string, 
    includePrerelease: boolean = false,
    includeSchema: boolean = true, 
    includeDefaults: boolean = true
  ): Promise<HelmChartVersion> {
    console.log('API: Getting latest helm chart version', chartName);
    const params = new URLSearchParams();
    if (includePrerelease) params.append('include_prerelease', 'true');
    if (!includeSchema) params.append('include_schema', 'false');
    if (!includeDefaults) params.append('include_defaults', 'false');
    
    const response = await api.get(`/helm-charts/${chartName}/latest?${params.toString()}`);
    console.log('API: Latest helm chart version response:', response.data);
    return response.data;
  },

  async getHelmChartTemplates(
    chartName: string, 
    version: string, 
    category?: string
  ): Promise<HelmChartTemplate[]> {
    console.log('API: Getting helm chart templates', chartName, version);
    const params = new URLSearchParams();
    if (category) params.append('category', category);
    
    const response = await api.get(`/helm-charts/${chartName}/versions/${version}/templates?${params.toString()}`);
    console.log('API: Helm chart templates response:', response.data);
    return response.data;
  },

  async validateHelmValues(
    chartName: string, 
    values: any, 
    version?: string
  ): Promise<{
    valid: boolean;
    errors: string[];
    warnings: string[];
    chart_version: string;
    validated_at: string;
  }> {
    console.log('API: Validating helm values', chartName, version);
    const params = new URLSearchParams();
    if (version) params.append('version', version);
    
    const response = await api.post(`/helm-charts/${chartName}/validate-values?${params.toString()}`, values);
    console.log('API: Helm values validation response:', response.data);
    return response.data;
  },

  // Schedule Configuration API
  async getSchedules(token: string): Promise<any> {
    const response = await api.get('/schedule/schedules', {
      headers: { Authorization: `Bearer ${token}` }
    });
    return response.data;
  },

  async getSchedule(scheduleName: string, token: string): Promise<any> {
    const response = await api.get(`/schedule/schedules/${scheduleName}`, {
      headers: { Authorization: `Bearer ${token}` }
    });
    return response.data;
  },

  async updateSchedule(scheduleName: string, scheduleData: any, token: string): Promise<any> {
    const response = await api.put(`/schedule/schedules/${scheduleName}`, scheduleData, {
      headers: { Authorization: `Bearer ${token}` }
    });
    return response.data;
  },

  async triggerScheduleNow(scheduleName: string, token: string): Promise<any> {
    const response = await api.post(`/schedule/schedules/${scheduleName}/trigger`, {}, {
      headers: { Authorization: `Bearer ${token}` }
    });
    return response.data;
  },

  async cleanupOldTasks(days: number, token: string): Promise<any> {
    const response = await api.post('/task-management/cleanup', null, {
      params: { days },
      headers: { Authorization: `Bearer ${token}` }
    });
    return response.data;
  },

  // Analytics - Get task growth by week
  async getTasksByWeek(): Promise<any> {
    console.log('API: Getting tasks by week analytics');
    const response = await api.get('/analytics/tasks-by-week-cached');
    console.log('API: Tasks by week response:', response.data);
    return response.data;
  }
};

// Chat API interfaces and functions
export interface ConversationMessage {
  role: 'user' | 'assistant';
  content: string;
}

export interface ChatQuery {
  question: string;
  context_limit?: number;
  include_enhanced_descriptions?: boolean;
  conversation_history?: ConversationMessage[];
}

export interface ChatResponse {
  answer: string;
  no_match?: boolean;  // True when no relevant codebundle was found
  answer_source?: string;  // "documentation", "codebundles", or "mixed"
  relevant_tasks: Array<{
    id: number;
    codebundle_name: string;
    codebundle_slug: string;
    plugin_name?: string;
    plugin_slug?: string;
    /**
     * @deprecated Legacy keys returned by older backend builds. Read the
     * `plugin_*` keys first and fall back to these. Removed in a later release.
     */
    collection_name: string;
    collection_slug: string;
    description: string;
    support_tags: string[];
    tasks: string[];
    slis: string[];
    author: string;
    access_level: string;
    minimum_iam_requirements: string[];
    runbook_source_url: string;
    relevance_score: number;
    platform: string;
    resource_types: string[];
  }>;
  confidence_score?: number;
  sources_used: string[];
  query_metadata: {
    query_processed_at: string;
    context_tasks_count: number;
    ai_model: string;
  };
}

export interface ChatHealth {
  status: string;
  ai_enabled: boolean;
  ai_provider?: string;
  model?: string;
}

export interface ExampleQueries {
  examples: Array<{
    category: string;
    queries: string[];
  }>;
}

export interface TaskRequestIssue {
  user_query: string;
  task_description: string;
  use_case: string;
  platform?: string;
  priority?: string;
  user_email?: string;
}

export interface IssueResponse {
  issue_url: string;
  issue_number: number;
  message: string;
}

export interface IssueTemplate {
  user_query: string;
  task_description: string;
  use_case: string;
  platform: string;
  priority: string;
}

export const chatApi = {
  // Query the chat system (MCP-powered semantic search)
  async query(queryData: ChatQuery): Promise<ChatResponse> {
    console.log('API: Sending chat query', queryData);
    const response = await api.post('/chat/query', queryData);
    console.log('API: Chat query response:', response.data);
    return response.data;
  },

  // Simple chat query (now routes to main MCP query)
  async simpleQuery(question: string): Promise<{answer: string, relevant_codebundles: any[]}> {
    console.log('API: Sending simple chat query', question);
    // Route to main query endpoint - MCP handles all search types
    const response = await api.post('/chat/query', { 
      question,
      context_limit: 5,
      include_enhanced_descriptions: true
    });
    // Convert response format - preserve all fields for proper display
    return {
      answer: response.data.answer,
      relevant_codebundles: response.data.relevant_tasks.map((task: any) => ({
        name: task.codebundle_name,
        description: task.description,
        collection: task.plugin_name ?? task.collection_name,
        support_tags: task.support_tags || [],
        // Preserve these fields for proper display
        relevance_score: task.relevance_score,
        platform: task.platform,
        runbook_source_url: task.runbook_source_url,
        access_level: task.access_level
      }))
    };
  },

  // Keyword/library usage help (new MCP endpoint)
  async keywordHelp(question: string, category: string = 'all'): Promise<{answer: string, query_metadata: any}> {
    console.log('API: Sending keyword help query', question);
    const response = await api.post('/chat/keywords', { question, category });
    console.log('API: Keyword help response:', response.data);
    return response.data;
  },

  // Check chat service health
  async health(): Promise<ChatHealth> {
    console.log('API: Checking chat health');
    const response = await api.get('/chat/health');
    console.log('API: Chat health response:', response.data);
    return response.data;
  },

  // Get example queries
  async getExamples(): Promise<ExampleQueries> {
    console.log('API: Getting example queries');
    const response = await api.get('/chat/examples');
    console.log('API: Example queries response:', response.data);
    return response.data;
  }
};

// =============================================================================
// Intake Wizard API
// =============================================================================

export interface IntakeSearchMatch {
  display_name: string;
  slug: string;
  plugin_slug?: string;
  /** @deprecated Legacy alias for `plugin_slug`. Removed in a later release. */
  collection_slug: string;
  platform: string;
  description: string;
  tasks: string[];
  tags: string[];
  relevance_score: number;
  source_url: string;
}

export interface IntakeExistingRequest {
  number: number;
  title: string;
  url: string;
  created_at: string;
}

export interface IntakeSearchResponse {
  matches: IntakeSearchMatch[];
  existing_requests: IntakeExistingRequest[];
  suggested_platform: string;
  query_used: string;
}

export interface IntakeSubmitRequest {
  title: string;
  description: string;
  extra_context?: string;
  contact_email?: string;
  contact_ok?: boolean;
  matches: IntakeSearchMatch[];
  existing_requests: IntakeExistingRequest[];
}

export interface IntakeSubmitResponse {
  issue_url: string;
  issue_number: number;
  message: string;
}

export const intakeApi = {
  async getPlatforms(): Promise<{ platforms: string[] }> {
    const response = await api.get('/intake/platforms');
    return response.data;
  },

  async search(description: string, platform?: string): Promise<IntakeSearchResponse> {
    const response = await api.post('/intake/search', { description, platform });
    return response.data;
  },

  async submit(payload: IntakeSubmitRequest): Promise<IntakeSubmitResponse> {
    const response = await api.post('/intake/submit', payload);
    return response.data;
  },
};

export const githubApi = {
  // Get issue template for a query
  async getIssueTemplate(userQuery: string): Promise<IssueTemplate> {
    console.log('API: Getting GitHub issue template for:', userQuery);
    const response = await api.get('/github/issue-template', { 
      params: { user_query: userQuery } 
    });
    console.log('API: Issue template response:', response.data);
    return response.data;
  },

  // Create GitHub issue for task request
  async createTaskRequest(issueData: TaskRequestIssue): Promise<IssueResponse> {
    console.log('API: Creating GitHub issue:', issueData);
    const response = await api.post('/github/create-task-request', issueData);
    console.log('API: GitHub issue created:', response.data);
    return response.data;
  }
};

export default api;