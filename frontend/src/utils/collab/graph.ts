/**
 * Граф сценария как набор операций — та же модель, что на сервере (backend/app/services/collab.py).
 * diffGraph(base, target) даёт минимальный набор операций, applyOps(base, ops) их применяет.
 * Операции мелкие (одно поле шага, одна карточка, одна связь), поэтому правки разных людей почти не конфликтуют.
 */

export interface Pos { x: number; y: number }
export interface GNode { id: string; type: string; config: Record<string, any>; position?: Pos }
export interface GEdge { id: string; from_node: string; to_node: string; type: string; condition?: string }
export interface Graph { name: string; description: string; nodes: GNode[]; edges: GEdge[] }

export type Op =
    | { t: "meta"; name?: string; description?: string }
    | { t: "node.add"; node: GNode }
    | { t: "node.remove"; id: string }
    | { t: "node.config"; id: string; set: Record<string, any>; unset: string[] }
    | { t: "node.move"; id: string; position: Pos }
    | { t: "edge.add"; edge: GEdge }
    | { t: "edge.remove"; id: string };

const round1 = (n: number) => Math.round(n * 10) / 10;

/** Копия через JSON: убирает undefined и функции, так что то, что мы сравниваем, совпадает с тем, что уходит по сети. */
const clone = <T,>(v: T): T => (v === undefined ? v : (JSON.parse(JSON.stringify(v)) as T));

export function deepEqual(a: any, b: any): boolean {
    if (a === b) return true;
    if (typeof a !== typeof b || a === null || b === null || typeof a !== "object") return false;
    if (Array.isArray(a) !== Array.isArray(b)) return false;
    if (Array.isArray(a)) return a.length === b.length && a.every((v, i) => deepEqual(v, b[i]));
    const ka = Object.keys(a).filter((k) => a[k] !== undefined);
    const kb = Object.keys(b).filter((k) => b[k] !== undefined);
    return ka.length === kb.length && ka.every((k) => Object.prototype.hasOwnProperty.call(b, k) && deepEqual(a[k], b[k]));
}

export function normNode(n: any): GNode {
    const node: GNode = { id: String(n.id), type: String(n.type), config: clone(n.config ?? {}) };
    if (n.position && Number.isFinite(n.position.x) && Number.isFinite(n.position.y)) {
        node.position = { x: round1(n.position.x), y: round1(n.position.y) };
    }
    return node;
}

export function normEdge(e: any): GEdge {
    const edge: GEdge = { id: String(e.id), from_node: String(e.from_node), to_node: String(e.to_node), type: e.type || "next" };
    if (e.condition) edge.condition = String(e.condition);
    return edge;
}

export function normalizeGraph(g: { name?: string; description?: string; nodes?: any[]; edges?: any[] }): Graph {
    return {
        name: g.name ?? "",
        description: g.description ?? "",
        nodes: (g.nodes ?? []).map(normNode),
        edges: (g.edges ?? []).map(normEdge),
    };
}

export function graphsEqual(a: Graph, b: Graph): boolean {
    return diffGraph(a, b).length === 0;
}

/** Операции, превращающие base в target. Порядок важен: сначала удаления, потом добавления шагов, в конце связи. */
export function diffGraph(base: Graph, target: Graph): Op[] {
    const ops: Op[] = [];
    const meta: { t: "meta"; name?: string; description?: string } = { t: "meta" };
    if (base.name !== target.name) meta.name = target.name;
    if (base.description !== target.description) meta.description = target.description;
    if (meta.name !== undefined || meta.description !== undefined) ops.push(meta);

    const baseNodes = new Map(base.nodes.map((n) => [n.id, n]));
    const targetNodes = new Map(target.nodes.map((n) => [n.id, n]));
    const baseEdges = new Map(base.edges.map((e) => [e.id, e]));
    const targetEdges = new Map(target.edges.map((e) => [e.id, e]));

    for (const e of base.edges) if (!targetEdges.has(e.id)) ops.push({ t: "edge.remove", id: e.id });
    for (const n of base.nodes) if (!targetNodes.has(n.id)) ops.push({ t: "node.remove", id: n.id });

    for (const n of target.nodes) {
        const old = baseNodes.get(n.id);
        if (!old || old.type !== n.type) {
            ops.push({ t: "node.add", node: clone(n) });
            continue;
        }
        const set: Record<string, any> = {};
        const unset: string[] = [];
        for (const k of Object.keys(n.config)) if (n.config[k] !== undefined && !deepEqual(old.config[k], n.config[k])) set[k] = clone(n.config[k]);
        for (const k of Object.keys(old.config)) if (!(k in n.config) || n.config[k] === undefined) unset.push(k);
        if (Object.keys(set).length || unset.length) ops.push({ t: "node.config", id: n.id, set, unset });
        if (n.position && (!old.position || old.position.x !== n.position.x || old.position.y !== n.position.y)) {
            ops.push({ t: "node.move", id: n.id, position: { ...n.position } });
        }
    }

    for (const e of target.edges) {
        const old = baseEdges.get(e.id);
        if (!old || !deepEqual(old, e)) ops.push({ t: "edge.add", edge: { ...e } });
    }
    return ops;
}

/** Применяет операции к графу и возвращает новый граф (исходный не меняется). Повторяет правила сервера. */
export function applyOps(graph: Graph, ops: Op[]): Graph {
    const nodes = new Map(graph.nodes.map((n) => [n.id, n]));
    const edges = new Map(graph.edges.map((e) => [e.id, e]));
    let name = graph.name;
    let description = graph.description;

    for (const op of ops) {
        switch (op.t) {
            case "meta":
                if (op.name !== undefined) name = op.name;
                if (op.description !== undefined) description = op.description;
                break;
            case "node.add":
                nodes.set(op.node.id, normNode(op.node));
                break;
            case "node.remove":
                if (!nodes.has(op.id)) break;
                nodes.delete(op.id);
                for (const [id, e] of [...edges]) if (e.from_node === op.id || e.to_node === op.id) edges.delete(id);
                break;
            case "node.config": {
                const n = nodes.get(op.id);
                if (!n) break;
                const config = { ...n.config, ...clone(op.set ?? {}) };
                for (const k of op.unset ?? []) delete config[k];
                nodes.set(op.id, { ...n, config });
                break;
            }
            case "node.move": {
                const n = nodes.get(op.id);
                if (n) nodes.set(op.id, { ...n, position: { x: round1(op.position.x), y: round1(op.position.y) } });
                break;
            }
            case "edge.add":
                if (nodes.has(op.edge.from_node) && nodes.has(op.edge.to_node)) edges.set(op.edge.id, normEdge(op.edge));
                break;
            case "edge.remove":
                edges.delete(op.id);
                break;
        }
    }
    return { name, description, nodes: [...nodes.values()], edges: [...edges.values()] };
}
