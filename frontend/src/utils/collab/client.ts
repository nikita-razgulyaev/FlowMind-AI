/**
 * Клиент живого совместного редактирования. Не зависит от React: редактор даёт ему «что сейчас на холсте» (getLocal)
 * и «положи на холст вот это» (setLocal), а клиент сам решает, какие операции отправить и как применить чужие.
 *
 * Три состояния графа:
 *   confirmed  — то, что подтвердил сервер (с учётом всех чужих и наших принятых правок);
 *   optimistic — confirmed + наши отправленные, но ещё не подтверждённые операции;
 *   local      — то, что на холсте: optimistic + то, что пользователь изменил после последней отправки.
 * Благодаря этому после потери связи ничего не теряется: всё, что не подтверждено, пересчитывается заново поверх свежего состояния.
 */
import { applyOps, diffGraph, normalizeGraph, type Graph, type Op } from "./graph";

export type CollabStatus = "idle" | "connecting" | "live" | "offline" | "unavailable" | "denied";

export interface PeerInfo { id: string; user_id: number; name: string; color: string; selection: string | null }

export interface SocketLike {
    send(data: string): void;
    close(code?: number): void;
    onopen: ((ev?: any) => void) | null;
    onmessage: ((ev: { data: string }) => void) | null;
    onclose: ((ev: { code: number }) => void) | null;
    onerror: ((ev?: any) => void) | null;
}

export interface CollabHandlers {
    getLocal(): Graph;
    setLocal(graph: Graph, why: "ready" | "remote" | "snapshot"): void;
    onStatus?(status: CollabStatus): void;
    onPeers?(peers: PeerInfo[], me: { id: string; color: string } | null): void;
    onCursor?(peerId: string, x: number, y: number): void;
    /** inSync: на сервере сохранено ровно то, что сейчас на холсте */
    onSaved?(info: { rev: number; updatedAt: string | null; inSync: boolean }): void;
    onSaveError?(message: string): void;
    onReload?(reason: string): void;
    onError?(code: string, message: string): void;
}

export interface CollabOptions {
    url: string;
    getToken: () => string | null;
    handlers: CollabHandlers;
    /** Состояние сценария на момент загрузки страницы: от него считаются правки, сделанные до подключения */
    initial?: Graph | null;
    socketFactory?: (url: string) => SocketLike;
    syncDelayMs?: number;
    reconnectDelaysMs?: number[];
    pingEveryMs?: number;
}

const CHUNK = 200;

export class CollabClient {
    private opts: CollabOptions;
    private h: CollabHandlers;
    private socket: SocketLike | null = null;
    private status: CollabStatus = "idle";
    private confirmed: Graph | null = null;
    private optimistic: Graph | null = null;
    private inflight: Op[][] = [];
    private rev = 0;
    private me: { id: string; color: string } | null = null;
    private peers = new Map<string, PeerInfo>();
    private syncTimer: ReturnType<typeof setTimeout> | null = null;
    private pingTimer: ReturnType<typeof setInterval> | null = null;
    private retryTimer: ReturnType<typeof setTimeout> | null = null;
    private attempt = 0;
    private stopped = true;
    private waiters: Array<(ok: boolean) => void> = [];

    constructor(opts: CollabOptions) {
        this.opts = opts;
        this.h = opts.handlers;
        this.confirmed = opts.initial ? normalizeGraph(opts.initial) : null;
    }

    get isLive(): boolean { return this.status === "live"; }

    /** Состояние, от которого считаются правки: после загрузки или смены версии редактор передаёт его заново. */
    setInitial(graph: Graph | null): void {
        this.confirmed = graph ? normalizeGraph(graph) : null;
        this.optimistic = null;
        this.inflight = [];
    }

    start(): void {
        if (!this.stopped) return;
        this.stopped = false;
        this.attempt = 0;
        this.connect();
    }

    stop(): void {
        this.stopped = true;
        this.clearTimers();
        const s = this.socket;
        this.socket = null;
        if (s) {
            s.onclose = s.onmessage = s.onerror = s.onopen = null;
            try { s.close(1000); } catch { /* уже закрыт */ }
        }
        this.peers.clear();
        this.resolveWaiters(false);
        this.setStatus("idle");
    }

    // ----- исходящие -----
    localChanged(): void {
        if (this.syncTimer || !this.isLive) return;
        this.syncTimer = setTimeout(() => {
            this.syncTimer = null;
            this.syncOut();
        }, this.opts.syncDelayMs ?? 80);
    }

    sendCursor(x: number, y: number): void { this.send({ type: "cursor", x, y }); }
    sendSelect(nodeId: string | null): void { this.send({ type: "select", id: nodeId }); }

    /** Просит сервер сохранить рабочую копию прямо сейчас. true — сохранено, false — не вышло или нет связи. */
    flush(): Promise<boolean> {
        if (!this.isLive) return Promise.resolve(false);
        this.syncOut();
        return new Promise((resolve) => {
            this.waiters.push(resolve);
            this.send({ type: "flush" });
        });
    }

    // ----- внутреннее -----
    private connect(): void {
        if (this.stopped) return;
        this.setStatus("connecting");
        const factory = this.opts.socketFactory ?? ((u: string) => new WebSocket(u) as unknown as SocketLike);
        const socket = factory(this.opts.url);
        this.socket = socket;
        socket.onopen = () => socket.send(JSON.stringify({ type: "auth", token: this.opts.getToken() }));
        socket.onmessage = (ev) => {
            let msg: any;
            try { msg = JSON.parse(ev.data); } catch { return; }
            this.onMessage(msg);
        };
        socket.onerror = () => { /* подробности придут в onclose */ };
        socket.onclose = (ev) => {
            if (this.socket !== socket) return;
            this.socket = null;
            this.clearTimers();
            this.resolveWaiters(false);
            this.peers.clear();
            this.h.onPeers?.([], null);
            this.onClosed(ev.code);
        };
    }

    private onClosed(code: number): void {
        if (this.stopped) return;
        if (code === 4001) return this.setStatus("idle");              // «reload»: редактор сам перезагрузит сценарий и запустит нас заново
        if (code === 4003) return this.setStatus("denied");
        if (code === 4009) return this.setStatus("unavailable");
        this.setStatus("offline");
        const delays = this.opts.reconnectDelaysMs ?? [500, 1000, 2000, 5000, 10000, 15000];
        const delay = code === 4429 ? 30000 : delays[Math.min(this.attempt++, delays.length - 1)];
        this.retryTimer = setTimeout(() => this.connect(), delay);
    }

    private onMessage(msg: any): void {
        switch (msg.type) {
            case "ready":
                this.me = { id: msg.peer_id, color: msg.color };
                this.peers = new Map((msg.peers as PeerInfo[]).map((p) => [p.id, p]));
                this.attempt = 0;
                this.setStatus("live");                                // до разбора состояния: накопленные правки уходят сразу
                this.adoptServerState(msg.state, msg.rev, true);
                this.emitPeers();
                this.pingTimer = setInterval(() => this.send({ type: "ping" }), this.opts.pingEveryMs ?? 25000);
                break;
            case "snapshot":
                this.adoptServerState(msg.state, msg.rev, false);
                break;
            case "ops": {
                if (!this.confirmed || !this.optimistic) break;
                const remote = msg.ops as Op[];
                const unsent = diffGraph(this.optimistic, normalizeGraph(this.h.getLocal()));       // правки, которые мы ещё не успели отправить
                this.confirmed = applyOps(this.confirmed, remote);
                this.optimistic = this.inflight.reduce((g, batch) => applyOps(g, batch), this.confirmed);
                this.rev = msg.rev;
                this.h.setLocal(applyOps(this.optimistic, unsent), "remote");
                break;
            }
            case "ack": {
                const batch = this.inflight.shift();
                if (batch && this.confirmed) this.confirmed = applyOps(this.confirmed, batch);
                this.rev = Math.max(this.rev, msg.rev);
                break;
            }
            case "saved": {
                const local = normalizeGraph(this.h.getLocal());
                const inSync = this.inflight.length === 0 && !!this.optimistic && diffGraph(this.optimistic, local).length === 0 && msg.rev >= this.rev;
                this.h.onSaved?.({ rev: msg.rev, updatedAt: msg.updated_at ?? null, inSync });
                this.resolveWaiters(true);
                break;
            }
            case "save_error":
                this.h.onSaveError?.(msg.message);
                this.resolveWaiters(false);
                break;
            case "peer.join":
                this.peers.set(msg.peer.id, msg.peer);
                this.emitPeers();
                break;
            case "peer.leave":
                this.peers.delete(msg.id);
                this.emitPeers();
                break;
            case "select": {
                const p = this.peers.get(msg.id);
                if (p) {
                    this.peers.set(msg.id, { ...p, selection: msg.node ?? null });
                    this.emitPeers();
                }
                break;
            }
            case "cursor":
                this.h.onCursor?.(msg.id, msg.x, msg.y);
                break;
            case "reload":
                this.h.onReload?.(msg.reason);
                break;
            case "error":
                this.h.onError?.(msg.code, msg.message);
                break;
        }
    }

    /**
     * Сервер прислал полное состояние. При подключении (rebase=true) всё, что мы изменили локально и сервер ещё не подтвердил,
     * накладывается поверх свежего состояния. При «resync» после отказа сервера побеждает сервер.
     */
    private adoptServerState(raw: any, rev: number, rebase: boolean): void {
        const state = normalizeGraph(raw);
        this.rev = rev;
        if (rebase) {
            const local = normalizeGraph(this.h.getLocal());
            const pending = this.confirmed ? diffGraph(this.confirmed, local) : [];
            const merged = applyOps(state, pending);
            this.confirmed = state;
            this.inflight = [];
            this.optimistic = state;
            this.h.setLocal(merged, "ready");
            if (pending.length) this.sendOps(pending);
            return;
        }
        this.confirmed = state;
        this.optimistic = state;
        this.inflight = [];
        this.h.setLocal(state, "snapshot");
    }

    private syncOut(): void {
        if (!this.isLive || !this.optimistic) return;
        const ops = diffGraph(this.optimistic, normalizeGraph(this.h.getLocal()));
        if (ops.length) this.sendOps(ops);
    }

    private sendOps(ops: Op[]): void {
        for (let i = 0; i < ops.length; i += CHUNK) {
            const batch = ops.slice(i, i + CHUNK);
            this.inflight.push(batch);
            this.optimistic = applyOps(this.optimistic ?? this.confirmed!, batch);
            this.send({ type: "ops", ops: batch });
        }
    }

    private send(payload: object): void {
        if (this.socket && (this.status === "live" || (payload as any).type === "auth")) {
            try { this.socket.send(JSON.stringify(payload)); } catch { /* соединение закрывается */ }
        }
    }

    private emitPeers(): void {
        this.h.onPeers?.([...this.peers.values()], this.me);
    }

    private setStatus(s: CollabStatus): void {
        if (this.status === s) return;
        this.status = s;
        this.h.onStatus?.(s);
    }

    private resolveWaiters(ok: boolean): void {
        const list = this.waiters;
        this.waiters = [];
        list.forEach((r) => r(ok));
    }

    private clearTimers(): void {
        for (const t of [this.syncTimer, this.retryTimer]) if (t) clearTimeout(t);
        if (this.pingTimer) clearInterval(this.pingTimer);
        this.syncTimer = this.retryTimer = null;
        this.pingTimer = null;
    }
}
