import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { getAccessToken } from "../api/client";
import { CollabClient, type CollabStatus, type PeerInfo } from "../utils/collab/client";
import { normalizeGraph, type Graph } from "../utils/collab/graph";

/** Курсоры меняются десятки раз в секунду, поэтому лежат вне состояния React: перерисовывается только слой курсоров. */
export interface CursorStore {
    map: Map<string, { x: number; y: number; at: number }>;
    subs: Set<() => void>;
    set(id: string, x: number, y: number): void;
    remove(id: string): void;
    prune(maxAgeMs: number): void;
}

export function createCursorStore(): CursorStore {
    const store: CursorStore = {
        map: new Map(),
        subs: new Set(),
        set(id, x, y) { store.map.set(id, { x, y, at: Date.now() }); store.subs.forEach((f) => f()); },
        remove(id) { if (store.map.delete(id)) store.subs.forEach((f) => f()); },
        prune(maxAgeMs) {
            const now = Date.now();
            let changed = false;
            for (const [id, c] of store.map) if (now - c.at > maxAgeMs) { store.map.delete(id); changed = true; }
            if (changed) store.subs.forEach((f) => f());
        },
    };
    return store;
}

export interface LiveOptions {
    /** Подключаться ли вообще: облачный режим, сценарий сохранён и загружен */
    enabled: boolean;
    workflowId?: number;
    /** Меняется при каждой полной загрузке сценария (первая, переход к версии, смена ветки): клиент создаётся заново */
    generation: number;
    initial: Graph | null;
    getLocal: () => Graph;
    setLocal: (graph: Graph) => void;
    /** Любое изменение того, что на холсте */
    localVersion: unknown;
    selectedId: string | null;
    onSaved: (info: { inSync: boolean; updatedAt: string | null }) => void;
    onSaveError: (message: string) => void;
    onReload: () => void;
}

export function liveUrl(workflowId: number): string {
    const proto = window.location.protocol === "https:" ? "wss" : "ws";
    // ?w= позволяет прокси направлять всех участников одного сценария на один экземпляр сервера
    return `${proto}://${window.location.host}/api/ws/workflows/${workflowId}?w=${workflowId}`;
}

export function useLiveCollab(opts: LiveOptions) {
    const [status, setStatus] = useState<CollabStatus>("idle");
    const [peers, setPeers] = useState<PeerInfo[]>([]);
    const [me, setMe] = useState<{ id: string; color: string } | null>(null);
    const cursors = useRef<CursorStore>(createCursorStore());
    const clientRef = useRef<CollabClient | null>(null);
    const optsRef = useRef(opts);
    optsRef.current = opts;

    useEffect(() => {
        if (!opts.enabled || !opts.workflowId) {
            setStatus("idle");
            return;
        }
        const store = cursors.current;
        const client = new CollabClient({
            url: liveUrl(opts.workflowId),
            getToken: getAccessToken,
            initial: optsRef.current.initial,
            handlers: {
                getLocal: () => optsRef.current.getLocal(),
                setLocal: (g) => optsRef.current.setLocal(g),
                onStatus: setStatus,
                onPeers: (list, mine) => {
                    setPeers(list);
                    setMe(mine);
                    for (const id of [...store.map.keys()]) if (!list.some((p) => p.id === id)) store.remove(id);
                },
                onCursor: (id, x, y) => store.set(id, x, y),
                onSaved: (i) => optsRef.current.onSaved({ inSync: i.inSync, updatedAt: i.updatedAt }),
                onSaveError: (m) => optsRef.current.onSaveError(m),
                onReload: () => optsRef.current.onReload(),
            },
        });
        clientRef.current = client;
        client.start();
        return () => {
            client.stop();
            if (clientRef.current === client) clientRef.current = null;
            setPeers([]);
            setMe(null);
        };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [opts.enabled, opts.workflowId, opts.generation]);

    useEffect(() => { clientRef.current?.localChanged(); }, [opts.localVersion]);
    useEffect(() => { if (status === "live") clientRef.current?.sendSelect(opts.selectedId); }, [opts.selectedId, status]);
    useEffect(() => {
        const t = window.setInterval(() => cursors.current.prune(8000), 2000);
        return () => window.clearInterval(t);
    }, []);

    const sendCursor = useCallback((x: number, y: number) => clientRef.current?.sendCursor(x, y), []);
    const flush = useCallback(async () => (clientRef.current ? clientRef.current.flush() : false), []);

    const others = useMemo(() => peers.filter((p) => p.id !== me?.id), [peers, me]);
    /** шаг → кто его сейчас выбрал (для цветной рамки на холсте) */
    const remoteSelections = useMemo(() => {
        const out: Record<string, { name: string; color: string }[]> = {};
        for (const p of others) if (p.selection) (out[p.selection] ||= []).push({ name: p.name, color: p.color });
        return out;
    }, [others]);

    return { status, isLive: status === "live", peers, others, me, cursors: cursors.current, remoteSelections, sendCursor, flush };
}

export { normalizeGraph };
