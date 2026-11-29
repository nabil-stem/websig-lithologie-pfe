// Typed client for the FastAPI backend. Keep in sync with /docs (OpenAPI).

export type JobState = "queued" | "running" | "succeeded" | "failed" | "cancelled";

export interface JobAccepted {
  job_id: string;
  kind: string;
  status_url: string;
}

export interface JobStatus {
  job_id: string;
  kind: string;
  state: JobState;
  progress: number;
  step: string;
  message: string;
  created_at: string;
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
}

export interface JobFile {
  name: string;
  size_bytes: number;
  url: string;
}

/** Subset of backend report.json actually rendered by the UI. */
export interface RegistrationReport {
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
  fusion: { file: string; band_count: number; msi_band_count: number; hsi_band_count: number; size_bytes: number } | null;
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
  job: (id: string) => request<JobStatus>(`/api/processing/jobs/${id}`),
  cancelJob: (id: string) => request<void>(`/api/processing/jobs/${id}`, { method: "DELETE" }),
};

export const isFinal = (s: JobState) => s === "succeeded" || s === "failed" || s === "cancelled";
