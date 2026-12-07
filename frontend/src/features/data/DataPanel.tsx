// PFE 1 « Données » tab (T-010): zone → search → recommended EMIT × S2 pairs → acquisition job → scene library.
import type { Map as MlMap } from "maplibre-gl";
import type { Polygon } from "geojson";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  dataApi,
  type Bbox,
  type CredentialsStatus,
  type ScenePair,
  type SceneSummary,
  type SearchRequest,
  type SearchResponse,
  type Site,
} from "../../api/client";
import { useKeydown } from "../../shortcuts";
import { AcquisitionBox, type AcquisitionDraft } from "./AcquisitionBox";
import { CredentialsBanner } from "./CredentialsBanner";
import {
  useFootprintLayer, usePolygonDraw, useRoiLayer, useScenePreviews, type FootprintCollection, type ScenePreview,
} from "./DataLayers";
import { compactDate, dataError, featuresBbox, fitBbox, fmtDateTime, polygonBbox, rgbBands, sameBbox } from "./dataUtils";
import { SceneLibrary, type SceneCouple } from "./SceneLibrary";
import { criteriaError, DEFAULT_CRITERIA, SearchForm, type SearchCriteria } from "./SearchForm";
import { SearchResults } from "./SearchResults";
import { ZoneSection, type DrawMode } from "./ZoneSection";

const NO_FOOTPRINTS: FootprintCollection = { type: "FeatureCollection", features: [] };

export function DataPanel({ map, active, onUseForCoregistration }: {
  map: MlMap | null;
  active: boolean;
  onUseForCoregistration: (hsiSceneId: string, msiSceneId: string) => void;
}) {
  // 1. Zone
  const [sites, setSites] = useState<Site[]>([]);
  const [sitesError, setSitesError] = useState<string | null>(null);
  const [siteId, setSiteId] = useState("");
  const [bbox, setBbox] = useState<Bbox | null>(null);
  const [roi, setRoi] = useState<Polygon | null>(null); // drawn polygon (bbox = its bounds)
  const [drawing, setDrawing] = useState<DrawMode | null>(null);
  const [polygonProgress, setPolygonProgress] = useState<{ vertices: number; error: string | null }>(
    { vertices: 0, error: null });
  // 2–3. Search
  const [criteria, setCriteria] = useState<SearchCriteria>(DEFAULT_CRITERIA);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [search, setSearch] = useState<{ request: SearchRequest; siteId: string; roi: Polygon | null; response: SearchResponse } | null>(null);
  const [shown, setShown] = useState<{ key: string; emit: string[]; s2: string[] } | null>(null);
  const abort = useRef<AbortController | null>(null);
  // 4–5. Credentials and acquisition
  const [credentials, setCredentials] = useState<CredentialsStatus | null>(null);
  const [credentialsError, setCredentialsError] = useState<string | null>(null);
  const [draft, setDraft] = useState<AcquisitionDraft | null>(null);
  const [acquiring, setAcquiring] = useState(false);
  const [acquired, setAcquired] = useState<string[]>([]);
  const [toast, setToast] = useState<string | null>(null);
  // 6. Library
  const [scenes, setScenes] = useState<SceneSummary[] | null>(null);
  const [scenesLoading, setScenesLoading] = useState(false);
  const [libraryError, setLibraryError] = useState<string | null>(null);
  const [previews, setPreviews] = useState<ScenePreview[]>([]);
  const [previewBusy, setPreviewBusy] = useState<Set<string>>(() => new Set());

  useEffect(() => {
    let alive = true;
    dataApi.sites()
      .then((list) => alive && setSites(list))
      .catch((e) => alive && setSitesError(dataError(e, "Catalogue des sites indisponible.")));
    dataApi.credentials()
      .then((c) => alive && setCredentials(c))
      .catch((e) => alive && setCredentialsError(dataError(e, "vérification impossible")));
    return () => {
      alive = false;
      abort.current?.abort();
    };
  }, []);

  const refreshScenes = useCallback(async (): Promise<SceneSummary[] | null> => {
    setScenesLoading(true);
    setLibraryError(null);
    try {
      const list = await dataApi.scenes();
      setScenes(list);
      setPreviews((current) => current.filter((p) => list.some((s) => s.scene_id === p.sceneId)));
      return list;
    } catch (e) {
      setLibraryError(dataError(e, "Impossible de lister les scènes préparées."));
      return null;
    } finally {
      setScenesLoading(false);
    }
  }, []);
  useEffect(() => { void refreshScenes(); }, [refreshScenes]);

  // Leaving the tab ends the drawing mode (the map is shared with the other tabs).
  useEffect(() => { if (!active) setDrawing(null); }, [active]);

  // ---- Map layers ----
  const onDrawn = useCallback((b: Bbox) => {
    setBbox(b);
    setRoi(null);
    setSiteId("");
    setDrawing(null);
  }, []);
  const onPolygonDrawn = useCallback((p: Polygon) => {
    setRoi(p);
    setBbox(polygonBbox(p));
    setSiteId("");
    setDrawing(null);
  }, []);
  const onDrawCancel = useCallback(() => setDrawing(null), []);
  // R / P start (or stop) drawing the area; the polygon session handles Échap, Entrée, Ctrl+Z, Suppr.
  useKeydown((e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const mode = { r: "rect", p: "polygon" }[e.key.toLowerCase()] as DrawMode | undefined;
    if (!mode) return;
    setDrawing((d) => (d === mode ? null : mode));
    return true;
  }, active && !searching);
  const onPolygonProgress = useCallback((vertices: number, error: string | null) =>
    setPolygonProgress({ vertices, error }), []);
  useScenePreviews(map, previews, active);
  const footprints = useMemo<FootprintCollection>(() => {
    if (!shown || !search) return NO_FOOTPRINTS;
    const { emit, sentinel2 } = search.response;
    return {
      type: "FeatureCollection",
      features: [
        ...emit.filter((g) => shown.emit.includes(g.id)).map((g) => ({
          type: "Feature" as const, geometry: g.footprint,
          properties: { sensor: "EMIT" as const, label: `EMIT · ${fmtDateTime(g.datetime)} · ${g.id}` },
        })),
        ...sentinel2.filter((i) => shown.s2.includes(i.id)).map((i) => ({
          type: "Feature" as const, geometry: i.footprint,
          properties: { sensor: "SENTINEL2" as const, label: `Sentinel-2 ${i.mgrs} · ${fmtDateTime(i.datetime)} · ${i.id}` },
        })),
      ],
    };
  }, [shown, search]);
  useFootprintLayer(map, footprints, active);
  useRoiLayer(map, { bbox, roi, visible: active && drawing !== "polygon", drawing: drawing === "rect" && active,
    onDrawn, onCancel: onDrawCancel });
  const polygonDraw = usePolygonDraw(map, { drawing: drawing === "polygon" && active, onDrawn: onPolygonDrawn,
    onCancel: onDrawCancel, onProgress: onPolygonProgress });

  // Framing requested before MapLibre's `load` event (map still null, e.g. slow basemap) is kept and
  // applied as soon as the map is ready; otherwise ROI / previews are drawn off-screen (found by E2E).
  const [pendingFit, setPendingFit] = useState<Bbox | null>(null);
  const frame = useCallback((b: Bbox) => {
    if (map) fitBbox(map, b);
    else setPendingFit(b);
  }, [map]);
  useEffect(() => {
    if (map && pendingFit) {
      fitBbox(map, pendingFit);
      setPendingFit(null);
    }
  }, [map, pendingFit]);

  // ---- Handlers ----
  const selectSite = (site: Site | null) => {
    setDrawing(null);
    setSiteId(site?.id ?? "");
    if (!site) return;
    setRoi(null);
    setBbox(site.bbox);
    frame(site.bbox);
  };

  const formError = criteriaError(criteria);
  const blockedReason = !bbox ? "Choisissez un site ou dessinez une emprise pour lancer la recherche."
    : drawing ? "Terminez ou annulez le dessin de l'emprise." : formError;

  const runSearch = async () => {
    if (!bbox || formError) return;
    abort.current?.abort();
    const controller = new AbortController();
    abort.current = controller;
    const request: SearchRequest = { bbox, ...criteria };
    setSearching(true);
    setSearchError(null);
    setShown(null);
    try {
      const response = await dataApi.search(request, controller.signal);
      if (controller.signal.aborted) return;
      setSearch({ request, siteId, roi, response });
    } catch (e) {
      if (!controller.signal.aborted) setSearchError(dataError(e, "La recherche a échoué."));
    } finally {
      if (abort.current === controller) {
        abort.current = null;
        setSearching(false);
      }
    }
  };
  const abortSearch = () => {
    abort.current?.abort();
    abort.current = null;
    setSearching(false);
  };

  const showFootprints = (key: string, emit: string[], s2: string[]) => {
    if (shown?.key === key) {
      setShown(null);
      return;
    }
    setShown({ key, emit, s2 });
    if (!search) return;
    const geoms = [
      ...search.response.emit.filter((g) => emit.includes(g.id)).map((g) => g.footprint),
      ...search.response.sentinel2.filter((i) => s2.includes(i.id)).map((i) => i.footprint),
    ].map((geometry) => ({ type: "Feature" as const, geometry, properties: {} }));
    const b = featuresBbox(geoms);
    if (b) frame(b);
  };

  const openAcquisition = (pair: ScenePair) => {
    if (!search) return;
    const emit = search.response.emit.find((g) => g.id === pair.emit_id);
    const site = sites.find((s) => s.id === search.siteId);
    const defaultLabel = site && !search.roi && sameBbox(site.bbox, search.request.bbox)
      ? site.id
      : `zone-${compactDate(emit?.datetime ?? new Date().toISOString())}`;
    setDraft({
      key: `${pair.emit_id}:${pair.s2_ids.join("+")}`,
      pair,
      bbox: search.request.bbox,
      roi: search.roi,
      defaultLabel,
      emit,
      s2: search.response.sentinel2.filter((i) => pair.s2_ids.includes(i.id)),
    });
  };

  const onAcquired = useCallback(async (ids: string[]) => {
    setAcquired(ids);
    setToast(`Acquisition terminée — ${ids.length} scène(s) préparée(s) dans la bibliothèque.`);
    await refreshScenes();
  }, [refreshScenes]);

  const togglePreview = async (scene: SceneSummary) => {
    if (previews.some((p) => p.sceneId === scene.scene_id)) {
      setPreviews((current) => current.filter((p) => p.sceneId !== scene.scene_id));
      return;
    }
    setPreviewBusy((s) => new Set(s).add(scene.scene_id));
    setLibraryError(null);
    try {
      const info = await dataApi.sceneInfo(scene.scene_id);
      setPreviews((current) => [...current.filter((p) => p.sceneId !== scene.scene_id),
        { sceneId: scene.scene_id, bands: rgbBands(scene), bounds: info.bounds_wgs84 }]);
      frame(info.bounds_wgs84);
    } catch (e) {
      setLibraryError(dataError(e, `Aperçu indisponible pour ${scene.scene_id}`));
    } finally {
      setPreviewBusy((s) => {
        const next = new Set(s);
        next.delete(scene.scene_id);
        return next;
      });
    }
  };

  const deleteScene = async (scene: SceneSummary): Promise<boolean> => {
    setLibraryError(null);
    try {
      await dataApi.deleteScene(scene.scene_id);
      setPreviews((current) => current.filter((p) => p.sceneId !== scene.scene_id));
      setAcquired((ids) => ids.filter((id) => id !== scene.scene_id));
      setToast(`Scène supprimée : ${scene.scene_id}`);
      await refreshScenes();
      return true;
    } catch (e) {
      setLibraryError(dataError(e, `Suppression impossible de ${scene.scene_id}`));
      return false;
    }
  };

  const sendCouple = (c: SceneCouple) => onUseForCoregistration(c.hsi.scene_id, c.msi.scene_id);
  const acquiredCouple = useMemo(() => {
    const list = (scenes ?? []).filter((s) => acquired.includes(s.scene_id));
    const hsi = list.find((s) => s.kind === "hsi");
    const msi = list.find((s) => s.kind === "msi");
    return hsi && msi ? { hsi, msi } : null;
  }, [scenes, acquired]);
  const previewed = useMemo(() => new Set(previews.map((p) => p.sceneId)), [previews]);

  return (
    <section className="panel data-panel" aria-label="Données : recherche, acquisition et bibliothèque de scènes">
      <h2>Données EMIT × Sentinel-2</h2>
      {__DEV_INFO__ && <p className="muted small">
        Recherche dans les catalogues NASA CMR (EMIT) et Earth Search (Sentinel-2 L2A), acquisition et préparation
        en tâche de fond, puis envoi d'un couple au recalage.
      </p>}
      <CredentialsBanner status={credentials} error={credentialsError} />

      <ZoneSection sites={sites} sitesError={sitesError} siteId={siteId} bbox={bbox} roi={roi} drawing={drawing}
        polygonProgress={polygonProgress} disabled={searching} onSelectSite={selectSite}
        onToggleDraw={(mode) => setDrawing((d) => (d === mode ? null : mode))}
        onFinishPolygon={polygonDraw.finish} onUndoVertex={polygonDraw.undo} />

      <SearchForm criteria={criteria} onChange={setCriteria} canSearch={!!bbox && !drawing && !formError}
        searching={searching} blockedReason={blockedReason} onSearch={() => void runSearch()} onAbort={abortSearch} />
      {searchError && <p className="error" role="alert">{searchError}</p>}

      {search && (
        <SearchResults result={search.response} request={search.request} shownKey={shown?.key ?? null}
          acquireDisabled={acquiring} onShow={showFootprints} onAcquire={openAcquisition} />
      )}

      {draft && (
        <AcquisitionBox key={draft.key} draft={draft} credentials={credentials} onRunningChange={setAcquiring}
          onSucceeded={(ids) => void onAcquired(ids)} onClose={() => setDraft(null)} />
      )}
      {acquired.length > 0 && (
        <div className="data-done" role="status">
          <p className="small">Scènes produites par la dernière acquisition :</p>
          <ul className="files">
            {acquired.map((id) => <li key={id} className="mono data-id">{id}</li>)}
          </ul>
          {acquiredCouple && (
            <button type="button" className="btn" onClick={() => sendCouple(acquiredCouple)}>
              Utiliser pour le recalage
            </button>
          )}
        </div>
      )}
      <div role="status" aria-live="polite" className="data-live">
        {toast && (
          <button type="button" className="toast data-toast" onClick={() => setToast(null)} title="Fermer">
            {toast}
          </button>
        )}
      </div>

      <SceneLibrary scenes={scenes} loading={scenesLoading} error={libraryError} highlight={acquired}
        previewed={previewed} previewBusy={previewBusy} onRefresh={() => void refreshScenes()}
        onTogglePreview={(s) => void togglePreview(s)} onDelete={deleteScene} onUseCouple={sendCouple} />
    </section>
  );
}
