import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CollabClient, type CollabStatus, type PeerInfo, type SocketLike } from "./client";
import { applyOps, normalizeGraph, type Graph, type Op } from "./graph";

class FakeSocket implements SocketLike {
    sent: any[] = [];
    closedWith: number | null = null;
    onopen: any = null; onmessage: any = null; onclose: any = null; onerror: any = null;
    send(d: string) { this.sent.push(JSON.parse(d)); }
    close(code?: number) { this.closedWith = code ?? 1000; }
    open() { this.onopen?.(); }
    recv(msg: object) { this.onmessage?.({ data: JSON.stringify(msg) }); }
    drop(code = 1006) { this.onclose?.({ code }); }
    ofType(t: string) { return this.sent.filter((m) => m.type === t); }
}

const graph = (over: Partial<Graph> = {}): Graph => normalizeGraph({
    name: "Бот", description: "",
    nodes: [
        { id: "a", type: "manual", config: {}, position: { x: 0, y: 0 } },
        { id: "b", type: "llm", config: { prompt: "один", temperature: 0.2 }, position: { x: 300, y: 0 } },
    ],
    edges: [{ id: "e1", from_node: "a", to_node: "b", type: "next" }],
    ...over,
});

function setup(initial: Graph | null = graph()) {
    let local = initial ? normalizeGraph(initial) : graph();
    const sockets: FakeSocket[] = [];
    const log = { statuses: [] as CollabStatus[], peers: [] as PeerInfo[][], saved: [] as any[], errors: [] as string[], reloads: [] as string[], cursors: [] as any[], saveErrors: [] as string[] };
    const client = new CollabClient({
        url: "ws://x/api/ws/workflows/1",
        getToken: () => "TOKEN",
        initial,
        syncDelayMs: 10,
        reconnectDelaysMs: [100, 200],
        pingEveryMs: 1000,
        socketFactory: () => { const s = new FakeSocket(); sockets.push(s); return s; },
        handlers: {
            getLocal: () => local,
            setLocal: (g) => { local = g; },
            onStatus: (s) => log.statuses.push(s),
            onPeers: (p) => log.peers.push(p),
            onSaved: (i) => log.saved.push(i),
            onSaveError: (m) => log.saveErrors.push(m),
            onReload: (r) => log.reloads.push(r),
            onError: (c) => log.errors.push(c),
            onCursor: (id, x, y) => log.cursors.push({ id, x, y }),
        },
    });
    const edit = (fn: (g: Graph) => void) => { const g = normalizeGraph(local); fn(g); local = g; client.localChanged(); };
    const ready = (s: FakeSocket, state: Graph = graph(), extra: object = {}) => s.recv({ type: "ready", peer_id: "me", color: "#3b82f6", rev: 1, saved_rev: 1, state, peers: [], ...extra });
    return { client, sockets, log, edit, ready, get local() { return local; }, set local(g: Graph) { local = g; } };
}

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

describe("подключение", () => {
    it("первым сообщением отправляет токен, после ready становится «в сети»", () => {
        const t = setup();
        t.client.start();
        const s = t.sockets[0];
        s.open();
        expect(s.sent[0]).toEqual({ type: "auth", token: "TOKEN" });
        t.ready(s);
        expect(t.client.isLive).toBe(true);
        expect(t.log.statuses).toEqual(["connecting", "live"]);
    });

    it("список участников обновляется при входе и выходе", () => {
        const t = setup();
        t.client.start();
        t.sockets[0].open();
        t.ready(t.sockets[0], graph(), { peers: [{ id: "p1", user_id: 2, name: "Анна", color: "#ef4444", selection: null }] });
        t.sockets[0].recv({ type: "peer.join", peer: { id: "p2", user_id: 3, name: "Борис", color: "#10b981", selection: null } });
        t.sockets[0].recv({ type: "select", id: "p1", node: "b" });
        t.sockets[0].recv({ type: "peer.leave", id: "p2" });
        const last = t.log.peers.at(-1)!;
        expect(last.map((p) => [p.name, p.selection])).toEqual([["Анна", "b"]]);
    });
});

describe("исходящие правки", () => {
    it("отправляет только изменённое поле и не повторяет уже отправленное", () => {
        const t = setup();
        t.client.start(); t.sockets[0].open(); t.ready(t.sockets[0]);
        t.edit((g) => { g.nodes[1].config.prompt = "два"; });
        vi.advanceTimersByTime(20);
        expect(t.sockets[0].ofType("ops")).toHaveLength(1);
        expect(t.sockets[0].ofType("ops")[0].ops).toEqual([{ t: "node.config", id: "b", set: { prompt: "два" }, unset: [] }]);
        t.sockets[0].recv({ type: "ack", rev: 2 });
        t.client.localChanged();
        vi.advanceTimersByTime(20);
        expect(t.sockets[0].ofType("ops")).toHaveLength(1);
    });

    it("серия быстрых правок объединяется в один пакет", () => {
        const t = setup();
        t.client.start(); t.sockets[0].open(); t.ready(t.sockets[0]);
        for (const x of [10, 20, 30]) t.edit((g) => { g.nodes[0].position = { x, y: 0 }; });
        vi.advanceTimersByTime(20);
        expect(t.sockets[0].ofType("ops")).toHaveLength(1);
        expect(t.sockets[0].ofType("ops")[0].ops).toEqual([{ t: "node.move", id: "a", position: { x: 30, y: 0 } }]);
    });
});

describe("чужие правки", () => {
    it("применяются на холст и не отправляются обратно", () => {
        const t = setup();
        t.client.start(); t.sockets[0].open(); t.ready(t.sockets[0]);
        t.sockets[0].recv({ type: "ops", from: "p9", rev: 2, ops: [{ t: "node.config", id: "b", set: { prompt: "от Анны" }, unset: [] }] });
        expect(t.local.nodes[1].config.prompt).toBe("от Анны");
        t.client.localChanged();
        vi.advanceTimersByTime(20);
        expect(t.sockets[0].ofType("ops")).toHaveLength(0);
    });

    it("не затирают то, что я ещё не успел отправить в другом поле", () => {
        const t = setup();
        t.client.start(); t.sockets[0].open(); t.ready(t.sockets[0]);
        t.edit((g) => { g.nodes[1].config.temperature = 0.9; });
        t.sockets[0].recv({ type: "ops", from: "p9", rev: 2, ops: [{ t: "node.config", id: "b", set: { prompt: "от Анны" }, unset: [] }] });
        expect(t.local.nodes[1].config).toEqual({ prompt: "от Анны", temperature: 0.9 });
        vi.advanceTimersByTime(20);
        expect(t.sockets[0].ofType("ops")[0].ops).toEqual([{ t: "node.config", id: "b", set: { temperature: 0.9 }, unset: [] }]);
    });

    it("порядок как на сервере: чужая правка пришла раньше моей — в том же поле побеждает моя", () => {
        const t = setup();
        t.client.start(); t.sockets[0].open(); t.ready(t.sockets[0]);
        t.edit((g) => { g.nodes[1].config.prompt = "моя"; });
        vi.advanceTimersByTime(20);                                                    // отправлено, подтверждения ещё нет
        t.sockets[0].recv({ type: "ops", from: "p9", rev: 2, ops: [{ t: "node.config", id: "b", set: { prompt: "чужая" }, unset: [] }] });
        expect(t.local.nodes[1].config.prompt).toBe("моя");
        t.sockets[0].recv({ type: "ack", rev: 3 });
        expect(t.local.nodes[1].config.prompt).toBe("моя");
    });

    it("курсоры передаются наружу", () => {
        const t = setup();
        t.client.start(); t.sockets[0].open(); t.ready(t.sockets[0]);
        t.sockets[0].recv({ type: "cursor", id: "p2", x: 5, y: 6 });
        expect(t.log.cursors).toEqual([{ id: "p2", x: 5, y: 6 }]);
    });
});

describe("потеря связи", () => {
    it("переподключается с нарастающей паузой и забирает свежее состояние", () => {
        const t = setup();
        t.client.start(); t.sockets[0].open(); t.ready(t.sockets[0]);
        t.sockets[0].drop();
        expect(t.log.statuses.at(-1)).toBe("offline");
        vi.advanceTimersByTime(100);
        expect(t.sockets).toHaveLength(2);
        t.sockets[1].drop();
        vi.advanceTimersByTime(150);
        expect(t.sockets).toHaveLength(2);                                               // вторая пауза длиннее
        vi.advanceTimersByTime(100);
        expect(t.sockets).toHaveLength(3);
    });

    it("правки, сделанные без связи, накладываются на свежее состояние и отправляются", () => {
        const t = setup();
        t.client.start(); t.sockets[0].open(); t.ready(t.sockets[0]);
        t.sockets[0].drop();
        t.local = (() => { const g = normalizeGraph(t.local); g.nodes[1].config.temperature = 0.7; return g; })();         // правка без связи
        vi.advanceTimersByTime(100);
        const s = t.sockets[1];
        s.open();
        const server = graph();
        server.nodes[1].config.prompt = "пока вас не было";
        t.ready(s, server, { rev: 7 });
        expect(t.local.nodes[1].config).toEqual({ prompt: "пока вас не было", temperature: 0.7 });
        expect(s.ofType("ops")[0].ops).toEqual([{ t: "node.config", id: "b", set: { temperature: 0.7 }, unset: [] }]);
    });

    it("отправленное, но не подтверждённое до обрыва, отправляется снова", () => {
        const t = setup();
        t.client.start(); t.sockets[0].open(); t.ready(t.sockets[0]);
        t.edit((g) => { g.nodes[1].config.prompt = "важное"; });
        vi.advanceTimersByTime(20);                                                    // ушло, ack не пришёл
        t.sockets[0].drop();
        vi.advanceTimersByTime(100);
        t.sockets[1].open();
        t.ready(t.sockets[1], graph());                                               // сервер этого не получил
        expect(t.sockets[1].ofType("ops")[0].ops).toEqual([{ t: "node.config", id: "b", set: { prompt: "важное" }, unset: [] }]);
        expect(t.local.nodes[1].config.prompt).toBe("важное");
    });

    it("коды закрытия: 4003 — нет доступа, 4009 — комната на другом узле, 4001 — перезагрузка; повторных попыток нет", () => {
        for (const [code, status] of [[4003, "denied"], [4009, "unavailable"], [4001, "idle"]] as const) {
            const t = setup();
            t.client.start(); t.sockets[0].open(); t.ready(t.sockets[0]);
            t.sockets[0].drop(code);
            vi.advanceTimersByTime(60000);
            expect(t.log.statuses.at(-1)).toBe(status);
            expect(t.sockets).toHaveLength(1);
        }
    });

    it("stop() закрывает соединение и не переподключается", () => {
        const t = setup();
        t.client.start(); t.sockets[0].open(); t.ready(t.sockets[0]);
        t.client.stop();
        expect(t.sockets[0].closedWith).toBe(1000);
        vi.advanceTimersByTime(60000);
        expect(t.sockets).toHaveLength(1);
    });
});

describe("сервер вернул полное состояние", () => {
    it("после отказа на плохой операции побеждает сервер", () => {
        const t = setup();
        t.client.start(); t.sockets[0].open(); t.ready(t.sockets[0]);
        t.edit((g) => { g.nodes[1].config.prompt = "плохая правка"; });
        vi.advanceTimersByTime(20);
        t.sockets[0].recv({ type: "error", code: "bad_op", message: "…" });
        t.sockets[0].recv({ type: "snapshot", reason: "resync", rev: 5, saved_rev: 1, state: graph() });
        expect(t.local.nodes[1].config.prompt).toBe("один");
        expect(t.log.errors).toEqual(["bad_op"]);
    });

    it("«reload» от сервера сообщается редактору", () => {
        const t = setup();
        t.client.start(); t.sockets[0].open(); t.ready(t.sockets[0]);
        t.sockets[0].recv({ type: "reload", reason: "working_copy_replaced" });
        expect(t.log.reloads).toEqual(["working_copy_replaced"]);
    });
});

describe("сохранение", () => {
    it("flush ждёт ответа сервера: saved → true, save_error → false, без связи → false", async () => {
        const t = setup();
        expect(await t.client.flush()).toBe(false);
        t.client.start(); t.sockets[0].open(); t.ready(t.sockets[0]);
        const ok = t.client.flush();
        expect(t.sockets[0].ofType("flush")).toHaveLength(1);
        t.sockets[0].recv({ type: "saved", rev: 1, updated_at: "2026-12-10T10:00:00Z" });
        expect(await ok).toBe(true);
        const bad = t.client.flush();
        t.sockets[0].recv({ type: "save_error", message: "Лимит тарифа" });
        expect(await bad).toBe(false);
        expect(t.log.saveErrors).toEqual(["Лимит тарифа"]);
    });

    it("inSync только когда на холсте ровно то, что сохранил сервер", () => {
        const t = setup();
        t.client.start(); t.sockets[0].open(); t.ready(t.sockets[0]);
        t.sockets[0].recv({ type: "saved", rev: 1, updated_at: null });
        expect(t.log.saved.at(-1).inSync).toBe(true);
        t.edit((g) => { g.nodes[0].position = { x: 5, y: 5 }; });
        t.sockets[0].recv({ type: "saved", rev: 1, updated_at: null });                  // сохранено старое состояние
        expect(t.log.saved.at(-1).inSync).toBe(false);
    });
});

// Сходимость: два клиента и «сервер», который применяет операции в порядке прихода.
describe("два редактора и сервер", () => {
    it("после обмена у всех один и тот же граф", () => {
        const a = setup(), b = setup();
        let server = graph();
        let rev = 1;
        const clients = [a, b];
        for (const c of clients) { c.client.start(); c.sockets[0].open(); c.ready(c.sockets[0], server, { rev }); }
        const pump = () => {
            clients.forEach((c, i) => {
                const s = c.sockets[0];
                while (s.sent.length) {
                    const m = s.sent.shift();
                    if (m.type !== "ops") continue;
                    const applied: Op[] = m.ops;
                    server = applyOps(server, applied);
                    rev += 1;
                    s.recv({ type: "ack", rev });
                    clients.forEach((o, j) => { if (j !== i) o.sockets[0].recv({ type: "ops", from: `c${i}`, rev, ops: applied }); });
                }
            });
        };
        a.sockets[0].sent.length = 0; b.sockets[0].sent.length = 0;
        a.edit((g) => { g.nodes[1].config.prompt = "правка Анны"; });
        b.edit((g) => { g.nodes[1].config.temperature = 0.5; g.nodes[0].position = { x: 40, y: 40 }; });
        vi.advanceTimersByTime(20);
        pump();
        vi.advanceTimersByTime(20);
        pump();
        expect(normalizeGraph(a.local)).toEqual(normalizeGraph(b.local));
        expect(normalizeGraph(a.local)).toEqual(server);
        expect(server.nodes[1].config).toEqual({ prompt: "правка Анны", temperature: 0.5 });
    });
});
