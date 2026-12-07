import {
  api, Build, Defect, EventLog, Installation, Product, ProtocolInfo,
  Run, Slot, User,
} from "./api";
import { useCallback, useEffect, useState } from "react";

export interface PlatformData {
  me: User;
  users: User[];
  products: Product[];
  defects: Defect[];
  builds: Build[];
  runs: Run[];
  slots: Slot[];
  installations: Installation[];
  events: EventLog[];
  protocol: ProtocolInfo;
  clock: number;
}

export function usePlatformData(userName: string) {
  const [data, setData] = useState<PlatformData | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    if (!userName) return;
    try {
      const [me, users, products, defects, builds, runs, slots,
        installations, events, protocol, clock] = await Promise.all([
        api.get<User>("/api/me"),
        api.get<User[]>("/api/users"),
        api.get<Product[]>("/api/products"),
        api.get<Defect[]>("/api/defects"),
        api.get<Build[]>("/api/builds"),
        api.get<Run[]>("/api/runs"),
        api.get<Slot[]>("/api/slots"),
        api.get<Installation[]>("/api/installations"),
        api.get<EventLog[]>("/api/events?limit=300"),
        api.get<ProtocolInfo>("/api/protocol"),
        api.get<{ sim_minute: number }>("/api/clock"),
      ]);
      setData({
        me, users, products, defects, builds, runs, slots,
        installations, events, protocol, clock: clock.sim_minute,
      });
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [userName]);

  useEffect(() => {
    refresh();
    const t = setInterval(refresh, 2000);
    return () => clearInterval(t);
  }, [refresh]);

  return { data, error, refresh };
}

export async function tick(minutes: number) {
  return api.post<{ sim_minute: number }>("/api/clock/tick", { minutes });
}
