// Typed client for the FastAPI backend. Keep in sync with /docs (OpenAPI).

export type JobState = "queued" | "running" | "succeeded" | "failed" | "cancelled";

export interface JobAccepted {
  job_id: string;
  kind: string;
  status_url: string;
}

export interface JobSummary {
  job_id: string;
  kind: string;
  state: JobState;
  progress: number;
  step: string;
  message: string;
  created_at: string;
  cancel_requested?: boolean;
}

export interface JobStatus extends JobSummary {
  result: Record<string, unknown> | null;
  error: string | null;
}

export interface Health {
  status: string;
  version: string;
  queue: "ok" | "unavailable" | "memory";
  data_dir_exists: boolean;
}

export class ApiError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, init);
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detail);
  }
  return (res.status === 204 ? undefined : await res.json()) as T;
}

export interface SceneSummary {
  scene_id: string;
  sensor: "EMIT" | "PRISMA" | "ENMAP" | "SENTINEL2";
  kind: "hsi" | "msi";
  acquired_at: string;
  crs: string;
  bands: { index: number; name: string; wavelength_nm: number; good: boolean }[];
}

export interface CoregistrationParams {
  band: "B04" | "B08";
  fc: number;
  window_px: number;
  export_cog: boolean;
  sharpening: "hybrid" | "bilinear" | "mhfu";
  hsi_bin: 1 | 2;
}

export interface SharpeningInfo {
  method: CoregistrationParams["sharpening"];
  backend?: string;
  vnir_bands?: number;
  swir_bands?: number;
  vnir_fit_rmse?: number | null;
}

export interface JobFile {
  name: string;
  size_bytes: number;
  url: string;
}

/** Subset of backend report.json actually rendered by the UI. */
export interface RegistrationReport {
  /** "hsi_direct": EMIT-only cube (no Sentinel-2, recalage or fusion): rmse & co. absent. */
  mode?: "hsi_direct";
  inputs: {
    hsi: { scene_id: string; sensor: string; acquired_at: string };
    msi: { scene_id: string; sensor: string; acquired_at: string };
    time_gap_hours: number;
    clear_fraction: number;
  };
  grid: { rows: number; cols: number; resolution_m: number };
  windows: { total: number; measured: number; reliable: number; rejected: number };
  model: { kind: string; selection: { affine_gain_pct: number; reason: string } };
  shift_at_center: { dy_px: number; dx_px: number; north_m: number; east_m: number; std_error_m: number };
  rmse: { before_px: number; after_px: number; before_m: number; after_m: number; windows_compared: number };
  holdout: { fit_windows: number; holdout_windows: number; holdout_residual_m: number } | null;
  correlation_mean: { before: number; after: number };
  limitations: string[];
  fusion: {
    file: string; band_count: number; msi_band_count: number; hsi_band_count: number; size_bytes: number;
    hsi_bin?: number; sharpening?: SharpeningInfo; backend?: string;
  } | null;
  absolute_accuracy?: { indicative_m: number | null; s2_geolocation_ce95_m?: number; note: string; reference?: string };
}

/** Module 5 — EMIT-only cube ("hyperspectral direct") and spectral unmixing. */
export interface HsiDirectParams { hsi_bin: 1 | 2; resolution_m?: number | null }

export interface HsiDirectReport {
  mode: "hsi_direct";
  inputs: { hsi: { scene_id: string; sensor: string; acquired_at: string } };
  fusion: { file: string; band_count: number; width: number; height: number; crs: string;
    size_bytes: number; hsi_bin: number; resolution_m: number };
  limitations: string[];
}

export interface UnmixingParams {
  n_endmembers: number | null; // null = estimated by HySime (capped)
  max_endmembers: number;
  spectral_range: "full" | "swir";
  /** "sedimentary": candidates limited to minerals of sedimentary (phosphate) basins. */
  mineral_context: "all" | "sedimentary";
}

export interface UnmixingCandidate { name: string; mineral: string; sam_deg: number; swir_cr_sam_deg: number | null }

export interface UnmixingEndmember {
  index: number;
  label: string;
  title: string;
  spectrum: number[];
  mean_abundance: number;
  swir_depth: number | null;
  diagnostic: boolean;
  absorption: { position_nm: number; depth: number; family: string; family_hint: string } | null;
  confidence: "forte" | "moyenne" | "faible";
  candidates: UnmixingCandidate[];
}

export interface UnmixingReport {
  job_id: string;
  cube_job_id: string;
  cube_mode: string;
  spectral_range: "full" | "swir";
  range_nm: [number, number];
  bands_used: number;
  wavelengths_nm: number[];
  processing: { width: number; height: number; overview_factor: number; resolution_m: number; crs: string };
  sample_pixels: number;
  hysime_estimate: number;
  n_endmembers: number;
  n_endmembers_source: string;
  endmembers: UnmixingEndmember[];
  rmse: { median: number | null; p95: number | null };
  library: string;
  library_size: number;
  mineral_context?: "all" | "sedimentary";
  files: { abundances: string; rmse: string; endmembers: string };
  limitations: string[];
}

export interface SpectrumBand {
  index: number;
  name: string;
  source: "Sentinel-2" | "HSI";
  wavelength_nm: number;
  fwhm_nm: number | null;
  reflectance: number | null;
}

export interface PixelSpectrum {
  cube: string;
  lon: number;
  lat: number;
  row: number;
  col: number;
  sentinel2: SpectrumBand[];
  hsi: SpectrumBand[];
  valid: boolean;
}

export interface RasterInfo {
  bounds_wgs84: [number, number, number, number];
  count: number;
  descriptions: (string | null)[];
}

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  health: () => request<Health>("/api/health"),
  scenes: () => request<SceneSummary[]>("/api/data/scenes"),
  startCoregistration: (hsi_scene_id: string, msi_scene_id: string, params: CoregistrationParams) =>
    request<JobAccepted>("/api/processing/coregistration", json({ hsi_scene_id, msi_scene_id, params })),
  coregistrationReport: (id: string) =>
    request<RegistrationReport>(`/api/processing/coregistration/${id}/report`),
  jobFiles: (id: string) => request<JobFile[]>(`/api/processing/files/${id}`),
  spectrum: (cube: string, lon: number, lat: number) =>
    request<PixelSpectrum>(`/api/processing/spectrum?cube=${cube}&lon=${lon}&lat=${lat}`),
  rasterInfo: (id: string, name: string) => request<RasterInfo>(`/api/processing/rasters/${id}/${name}`),
  tileUrl: (id: string, name: string, bands: string) =>
    `/api/processing/tiles/${id}/${name}/{z}/{x}/{y}.png?bands=${bands}`,
  startDemo: (seconds = 4, steps = 8) =>
    request<JobAccepted>(`/api/processing/demo?seconds=${seconds}&steps=${steps}`, { method: "POST" }),
  jobs: (signal: AbortSignal) => request<JobSummary[]>(`/api/processing/jobs${__DEV_INFO__ ? "?include_demo=true" : ""}`, { signal }),
  job: (id: string) => request<JobStatus>(`/api/processing/jobs/${id}`),
  cancelJob: (id: string) => request<void>(`/api/processing/jobs/${id}`, { method: "DELETE" }),
  cancelAllJobs: () => request<{ requested: number }>("/api/processing/jobs", { method: "DELETE" }),
};

export const m5Api = {
  startHsiDirect: (hsi_scene_id: string, params: HsiDirectParams) =>
    request<JobAccepted>("/api/processing/hsi-direct", json({ hsi_scene_id, params })),
  startUnmixing: (cube_job_id: string, params: UnmixingParams) =>
    request<JobAccepted>("/api/processing/unmixing", json({ cube_job_id, params })),
  unmixingReport: (id: string) => request<UnmixingReport>(`/api/processing/unmixing/${id}/report`),
  hsiDirectReport: (id: string) => request<HsiDirectReport>(`/api/processing/coregistration/${id}/report`),
};

export const isFinal = (s: JobState) => s === "succeeded" || s === "failed" || s === "cancelled";

export interface Seed {
  lon: number;
  lat: number;
  class_name: string;
  source: "click" | "csv";
  id?: string | null;
}

export interface LithologyPreset { name: string; color: string; hint: string }
export interface SegmentationPresets { lithologies: LithologyPreset[]; csv_crs: Record<string, string> }
export interface SeedCsvResult {
  seeds: Seed[];
  errors: { line: number; error: string }[];
  crs: string;
  rows_read: number;
}

export interface SegmentationParams {
  method: "region_growing" | "random_walker" | "svm";
  metric: "sam" | "weighted";
  sam_threshold_deg: number;
  sam_auto_coverage: number | null;   // site-adaptive SAM threshold (fraction of the zone), null = manual
  weighted_threshold: number;
  connectivity: 4 | 8;
  spectral_range: "full" | "swir";
  rw_components: number;
  rw_beta: number;
  rw_min_probability: number;
  svm_radius_px: number;        // seed neighbourhood taken as training examples
  svm_min_probability: number;  // below: pixel left unclassified
  ndvi_exclusion: boolean;
  ndvi_max: number;
  absorption_validation: boolean;
  absorption_keys: ("fe3_900" | "aloh_2205" | "sioh_2250" | "co3_2330" | "cfa_2150")[];
  absorption_k_mad: number;
  absorption_mad_floor: number;
  phosphate_preset: boolean;
  opening_radius_px: number;
  closing_radius_px: number;
  min_area_ha: number;
  simplify_m: number;
  margin_m: number;
  max_pixels: number;
}

export interface SegmentationClassResult {
  name: string; code: number; color: string;
  seeds_given: number; seeds_used: number;
  propagated_px: number; after_absorption_px: number; final_px: number;
  final_area_ha: number; polygons: number; mean_sam_deg: number | null;
}

export interface SegmentationReport {
  job_id: string; cube_job_id: string; generated_at: string;
  method: { method: string; metric: string; threshold_label: string };
  /** SVM only: training examples and accuracy by cross-validation grouped by seed. */
  svm?: {
    examples: Record<string, number>; seeds: Record<string, number>; c: number; gamma: number;
    cv_folds: number; cv: { folds: number; oa: number; kappa: number; f1: Record<string, number> } | null;
    notes: string[];
  } | null;
  window: {
    bounds_wgs84: [number, number, number, number]; resolution_m: number;
    width: number; height: number; overview_factor: number; hsi_bands_used: number; spectral_range: string;
  };
  classes: SegmentationClassResult[];
  seeds_rejected: { id?: string | null; class_name: string; lon: number; lat: number; reason: string }[];
  excluded: { ndvi_px: number; nodata_px: number; ndvi_fraction_by_threshold?: Record<string, number> };
  absorption: Record<string, unknown> | null;
  warnings: string[];
  limitations: string[];
  files: { geojson: string; gpkg: string; shp: string; mask: string; seeds: string; report: string };
}

export type SegmentationGeoJson = import("geojson").FeatureCollection<
  import("geojson").Polygon | import("geojson").MultiPolygon,
  { class: string; code: number; color: string; area_ha: number; mean_sam_deg: number | null }
>;

// M4 calls share the existing request/error handling and JSON helper.
export const annotationApi = {
  presets: () => request<SegmentationPresets>("/api/processing/segmentation/presets"),
  importSeeds: (file: File, crs: string, defaultClass: string) => {
    const body = new FormData();
    body.append("file", file);
    body.append("crs", crs);
    body.append("default_class", defaultClass);
    return request<SeedCsvResult>("/api/processing/seeds/csv", { method: "POST", body });
  },
  start: (cube_job_id: string, seeds: Seed[], params?: Partial<SegmentationParams>) =>
    request<JobAccepted>("/api/processing/segmentation", json({ cube_job_id, seeds, params })),
  report: (id: string) =>
    request<SegmentationReport>(`/api/processing/segmentation/${encodeURIComponent(id)}/report`),
  geojson: (id: string) =>
    request<SegmentationGeoJson>(`/api/processing/segmentation/${encodeURIComponent(id)}/geojson`),
  fileUrl: (id: string, name: string) =>
    `/api/processing/files/${encodeURIComponent(id)}/${encodeURIComponent(name)}`,
  startReport: (segmentationJobId: string, body: ReportRequest) =>
    request<JobAccepted>(`/api/processing/segmentation/${encodeURIComponent(segmentationJobId)}/rapport`, json(body)),
  reportUrl: (reportJobId: string) => `/api/processing/rapports/${encodeURIComponent(reportJobId)}`,
  validationPlanUrl: (id: string, design: ValidationDesign, format: "geojson" | "csv" | "gpx") => {
    const q = new URLSearchParams({
      per_class: String(design.per_class), min_distance_m: String(design.min_distance_m),
      boundary_buffer_m: String(design.boundary_buffer_m), include_unclassified: String(design.include_unclassified),
      seed: String(design.seed), format,
    });
    return `/api/processing/segmentation/${encodeURIComponent(id)}/validation-plan?${q}`;
  },
  validationPlan: (id: string, design: ValidationDesign) =>
    request<ValidationPlan>(annotationApi.validationPlanUrl(id, design, "geojson")),
  uploadValidation: (id: string, file: File) => {
    const body = new FormData();
    body.append("file", file);
    return request<ValidationResult>(`/api/processing/segmentation/${encodeURIComponent(id)}/validation`, { method: "POST", body });
  },
  validation: (id: string) =>
    request<ValidationResult>(`/api/processing/segmentation/${encodeURIComponent(id)}/validation`),
};

/** Validation de terrain (Olofsson et al. 2014) : plan d'échantillonnage stratifié et précisions. */
export interface ValidationDesign {
  per_class: number; min_distance_m: number; boundary_buffer_m: number; include_unclassified: boolean; seed: number;
}

export type ValidationPlan = import("geojson").FeatureCollection<import("geojson").Point,
  { id: string; stratum: string; x_lambert: number; y_lambert: number }> & {
  strata: { name: string; area_px: number; area_ha: number; points: number }[];
  warnings: string[];
  design: ValidationDesign & { resolution_m: number };
};

export interface ValidationClass {
  map_points: number; field_points: number;
  users_accuracy: number | null; users_accuracy_ci95: [number, number] | null;
  producers_accuracy: number | null;
  mapped_area_ha: number; estimated_area_ha: number | null; estimated_area_ci95_ha: number | null;
}

export interface ValidationResult {
  n_points: number; unvisited_points: number; source_file: string; assessed_at: string;
  matrix: Record<string, Record<string, number>>; map_classes: string[]; field_classes: string[];
  overall_accuracy: number | null; overall_accuracy_ci95: [number, number] | null;
  overall_accuracy_area_weighted: number | null; overall_accuracy_area_weighted_ci95: [number, number] | null;
  per_class: Record<string, ValidationClass>;
  target: number; meets_target: boolean | null;
  warnings: string[]; line_errors: { line: number; message: string }[];
}

/** Rapport géologique (HTML imprimable + dossier ZIP) généré depuis une segmentation. */
export interface ReportRequest { title: string; author: string; organisation: string; notes: string }

export interface ReportSummary {
  segmentation_job_id: string;
  title: string;
  author: string;
  figures: { number: number; key: string; title: string }[];
  files: { html: string; zip: string };
  zip_size_bytes: number;
}

// ---------------------------------------------------------------------------------------------
// PFE 1 — « Données » tab (T-010): site catalogue, EMIT × Sentinel-2 search, acquisition, library.
// Base `/api/data`. Shares `request`, `json` and `JobAccepted` above; acquisition jobs are polled
// with the existing `api.job` / `useJob` and cancelled with `api.cancelJob`.

export type Bbox = [number, number, number, number]; // [west, south, east, north] in EPSG:4326 degrees

/** Study site from the server catalogue (built-in + optional WEBSIG_SITES_FILE). */
export interface Site {
  id: string;
  name: string;
  basin: string;
  bbox: Bbox;
  /** "provisional": box still to be confirmed with the supervisor or the client. */
  status: "validated" | "provisional";
  date?: string; // reference EMIT acquisition, YYYY-MM-DD
  geology?: string;
  note?: string;
}

export interface CredentialsStatus { earthdata: "token" | "netrc" | "missing" }

export type SearchSensor = "EMIT" | "SENTINEL2";

export interface SearchRequest {
  bbox: Bbox;
  date_from: string; // YYYY-MM-DD
  date_to: string; // YYYY-MM-DD
  max_cloud: number;
  sensors: SearchSensor[];
  /** EMIT granules below this coverage of the area (%) are listed last, flagged ineligible. */
  min_emit_coverage: number;
  /** Sentinel-2 dates kept within ± this many days of EMIT… */
  s2_window_days: number;
  /** …widened up to ± this many days when fewer than 2 dates are found. */
  s2_max_window_days: number;
}

export interface EmitGranule {
  id: string;
  datetime: string;
  cloud_cover: number | null;
  coverage_pct: number;
  footprint: import("geojson").Polygon;
  size_bytes: number | null;
  requires_auth: true;
}

export interface S2Item {
  id: string;
  datetime: string;
  cloud_cover: number | null;
  coverage_pct: number;
  footprint: import("geojson").Polygon;
  mgrs: string;
  requires_auth: false;
}

/** EMIT-first recommendation, already ranked by the server (eligible, coverage, clouds). */
export interface ScenePair {
  emit_id: string;
  /** Every tile of every kept Sentinel-2 date: several dates → cloud-free composite. */
  s2_ids: string[];
  s2_dates: string[]; // YYYY-MM-DD, chronological
  window_days: number; // half-width of the Sentinel-2 window actually used
  gap_hours: number; // EMIT ↔ nearest Sentinel-2 acquisition
  emit_cloud: number | null;
  emit_coverage_pct: number;
  s2_cloud_max: number | null;
  coverage_pct: number; // area covered by EMIT and at least one Sentinel-2 date
  eligible: boolean;
}

export interface SearchResponse { emit: EmitGranule[]; sentinel2: S2Item[]; pairs: ScenePair[] }

export interface AcquireRequest {
  label: string; // short slug used in scene ids, e.g. "benguerir-center"
  bbox?: Bbox | null;
  /** Polygon drawn on the map (WGS 84): strict clipping, pixels outside → nodata. Bbox derived from it. */
  roi?: import("geojson").Polygon | null;
  emit_id?: string | null;
  s2_ids: string[];
  /** How several Sentinel-2 dates are combined per pixel (clouds removed with SCL). */
  s2_composite?: "median" | "mean";
}

/** `JobStatus.result` of a succeeded acquisition job. */
export interface AcquireResult { scenes: string[] }

export interface SceneInfo { bounds_wgs84: Bbox; count: number; descriptions: string[] }

const sceneUrl = (id: string) => `/api/data/scenes/${encodeURIComponent(id)}`;

export const dataApi = {
  sites: () => request<Site[]>("/api/data/sites"),
  credentials: () => request<CredentialsStatus>("/api/data/credentials/status"),
  search: (body: SearchRequest, signal?: AbortSignal) =>
    request<SearchResponse>("/api/data/search", { ...json(body), signal }),
  acquire: (body: AcquireRequest) => request<JobAccepted>("/api/data/acquire", json(body)),
  scenes: () => request<SceneSummary[]>("/api/data/scenes"),
  deleteScene: (id: string) => request<void>(sceneUrl(id), { method: "DELETE" }),
  sceneInfo: (id: string) => request<SceneInfo>(`${sceneUrl(id)}/info`),
  /** XYZ PNG template; `bands` = three 1-based indexes, e.g. "3,2,1". */
  sceneTileUrl: (id: string, bands: string) => `${sceneUrl(id)}/tiles/{z}/{x}/{y}.png?bands=${bands}`,
};
