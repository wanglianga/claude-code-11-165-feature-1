import { ReactNode, useCallback, useEffect, useState } from "react";

export function Card({ title, children, extra }: {
  title?: string; children: ReactNode; extra?: ReactNode;
}) {
  return (
    <section className="card">
      {title && (
        <header className="card-head">
          <h3>{title}</h3>
          {extra}
        </header>
      )}
      {children}
    </section>
  );
}

const STATE_COLORS: Record<string, string> = {
  passed: "ok", approved: "ok", success: "ok", CLOSED: "ok",
  failed: "bad", mismatch: "bad", isolation_failed: "bad",
  QA_REJECTED: "bad", failed_pending_info: "warn", NEED_INFO: "warn",
  timeout_pending: "warn", queued: "warn", PARTIALLY_CLOSED: "warn",
  running: "info", testing: "info", clearing_installing: "info",
  CANDIDATE_APPROVED: "info", OPEN: "info", REPRODUCED: "info",
  IN_FIX: "info", pending: "muted", none: "muted",
};

export function Badge({ value }: { value: string }) {
  const cls = STATE_COLORS[value] || "muted";
  return <span className={`badge ${cls}`}>{value}</span>;
}

export function ErrorBox({ error }: { error: string | null }) {
  if (!error) return null;
  return <div className="error-box">⛔ {error}</div>;
}

export function useRefreshable<T>(loader: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      setData(await loader());
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  useEffect(() => {
    refresh();
  }, [refresh]);

  return { data, error, setError, refresh, loading };
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="field">
      <span>{label}</span>
      {children}
    </label>
  );
}

export function Row({ children }: { children: ReactNode }) {
  return <div className="row">{children}</div>;
}
