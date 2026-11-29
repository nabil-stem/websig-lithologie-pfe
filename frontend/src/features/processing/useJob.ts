import { useEffect, useState } from "react";
import { api, isFinal, type JobStatus } from "../../api/client";

/** Polls a Celery job until it reaches a final state. Upgrade path: SSE on /jobs/{id}/events. */
export function useJob(jobId: string | null, intervalMs = 1000) {
  const [status, setStatus] = useState<JobStatus | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!jobId) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    setStatus(null);
    setError(null);

    const tick = async () => {
      try {
        const st = await api.job(jobId);
        if (stopped) return;
        setStatus(st);
        if (!isFinal(st.state)) timer = setTimeout(tick, intervalMs);
      } catch (e) {
        if (!stopped) setError(e instanceof Error ? e.message : String(e));
      }
    };
    void tick();
    return () => {
      stopped = true;
      if (timer) clearTimeout(timer);
    };
  }, [jobId, intervalMs]);

  return { status, error };
}
