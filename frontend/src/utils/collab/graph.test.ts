import { describe, expect, it } from "vitest";
import { applyOps, diffGraph, graphsEqual, normalizeGraph, type Graph } from "./graph";

const base = (): Graph => normalizeGraph({
    name: "Бот", description: "",
    nodes: [
        { id: "a", type: "manual", config: { test_input: "привет" }, position: { x: 0, y: 0 } },
        { id: "b", type: "llm", config: { prompt: "Ответь: {input}", temperature: 0.2 }, position: { x: 300, y: 0 } },
    ],
    edges: [{ id: "e1", from_node: "a", to_node: "b", type: "next" }],
});

describe("diffGraph / applyOps", () => {
    it("одинаковые графы дают пустой список операций", () => {
        expect(diffGraph(base(), base())).toEqual([]);
    });

    it("меняется только то поле шага, которое изменили", () => {
        const t = base();
        t.nodes[1].config.prompt = "Новый промпт";
        const ops = diffGraph(base(), t);
        expect(ops).toEqual([{ t: "node.config", id: "b", set: { prompt: "Новый промпт" }, unset: [] }]);
    });

    it("убранное поле уходит в unset, вложенные значения заменяются целиком", () => {
        const t = base();
        delete t.nodes[1].config.temperature;
        t.nodes[0].config.items = { list: [1, 2] };
        expect(diffGraph(base(), t)).toEqual([
            { t: "node.config", id: "a", set: { items: { list: [1, 2] } }, unset: [] },
            { t: "node.config", id: "b", set: {}, unset: ["temperature"] },
        ]);
    });

    it("перемещение — отдельная операция, координаты округляются до десятых", () => {
        const t = base();
        t.nodes[0].position = { x: 10.04, y: 20.96 };
        const t2 = normalizeGraph(t);
        expect(diffGraph(base(), t2)).toEqual([{ t: "node.move", id: "a", position: { x: 10, y: 21 } }]);
    });

    it("удаление шага убирает его связи, добавление — сначала шаг, потом связь", () => {
        const removed = applyOps(base(), [{ t: "node.remove", id: "b" }]);
        expect(removed.edges).toEqual([]);
        const t = base();
        t.nodes.push({ id: "c", type: "print", config: {} });
        t.edges.push({ id: "e2", from_node: "b", to_node: "c", type: "next" });
        const ops = diffGraph(base(), t);
        expect(ops.map((o) => o.t)).toEqual(["node.add", "edge.add"]);
        expect(graphsEqual(applyOps(base(), ops), t)).toBe(true);
    });

    it("смена типа шага — это замена шага", () => {
        const t = base();
        t.nodes[1].type = "agent";
        expect(diffGraph(base(), t)[0]).toMatchObject({ t: "node.add", node: { id: "b", type: "agent" } });
    });

    it("название и описание", () => {
        const t = base();
        t.name = "Другое";
        expect(diffGraph(base(), t)).toEqual([{ t: "meta", name: "Другое" }]);
    });

    it("операции над исчезнувшими шагами игнорируются, а не ломают граф", () => {
        const g = applyOps(base(), [
            { t: "node.remove", id: "b" },
            { t: "node.config", id: "b", set: { x: 1 }, unset: [] },
            { t: "node.move", id: "b", position: { x: 1, y: 1 } },
            { t: "edge.add", edge: { id: "e9", from_node: "a", to_node: "b", type: "next" } },
        ]);
        expect(g.nodes.map((n) => n.id)).toEqual(["a"]);
        expect(g.edges).toEqual([]);
    });

    it("правки разных людей в разных полях складываются в любом порядке", () => {
        const anna = base(); anna.nodes[1].config.prompt = "от Анны";
        const boris = base(); boris.nodes[1].config.temperature = 0.9; boris.nodes[0].position = { x: 50, y: 60 };
        const a = diffGraph(base(), anna), b = diffGraph(base(), boris);
        const ab = applyOps(applyOps(base(), a), b);
        const ba = applyOps(applyOps(base(), b), a);
        expect(graphsEqual(ab, ba)).toBe(true);
        expect(ab.nodes[1].config).toEqual({ prompt: "от Анны", temperature: 0.9 });
    });

    it("в одном и том же поле выигрывает последняя операция", () => {
        const anna = base(); anna.nodes[1].config.prompt = "А";
        const boris = base(); boris.nodes[1].config.prompt = "Б";
        const g = applyOps(applyOps(base(), diffGraph(base(), anna)), diffGraph(base(), boris));
        expect(g.nodes[1].config.prompt).toBe("Б");
    });
});

// Случайные графы: что бы ни изменили, diff + apply обязаны дать ровно целевой граф.
function rng(seed: number) {
    let s = seed >>> 0;
    return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 2 ** 32);
}

function randomGraph(r: () => number): Graph {
    const n = 1 + Math.floor(r() * 7);
    const nodes = Array.from({ length: n }, (_, i) => ({
        id: `n${i}`, type: ["manual", "llm", "print", "agent"][Math.floor(r() * 4)],
        config: Object.fromEntries(Array.from({ length: Math.floor(r() * 4) }, (_, k) => [`k${k}`, r() < 0.5 ? `v${Math.floor(r() * 5)}` : { a: Math.floor(r() * 3) }])),
        position: { x: Math.floor(r() * 1000) / 10, y: Math.floor(r() * 1000) / 10 },
    }));
    const edges: any[] = [];
    for (let i = 0; i < n * 2; i++) {
        const f = Math.floor(r() * n), t = Math.floor(r() * n);
        if (f !== t && !edges.some((e) => e.id === `e${f}-${t}`)) edges.push({ id: `e${f}-${t}`, from_node: `n${f}`, to_node: `n${t}`, type: r() < 0.2 ? "tool" : "next", ...(r() < 0.3 ? { condition: "да" } : {}) });
    }
    return normalizeGraph({ name: `g${Math.floor(r() * 3)}`, description: r() < 0.5 ? "" : "описание", nodes, edges });
}

describe("diff → apply на случайных графах", () => {
    it("всегда восстанавливает целевой граф", () => {
        const r = rng(12345);
        for (let i = 0; i < 400; i++) {
            const a = randomGraph(r), b = randomGraph(r);
            const result = applyOps(a, diffGraph(a, b));
            expect(graphsEqual(result, b), `итерация ${i}`).toBe(true);
            expect(new Set(result.nodes.map((n) => n.id))).toEqual(new Set(b.nodes.map((n) => n.id)));
        }
    });

    it("применение повторно тех же операций ничего не меняет (идемпотентность)", () => {
        const r = rng(777);
        for (let i = 0; i < 150; i++) {
            const a = randomGraph(r), b = randomGraph(r);
            const ops = diffGraph(a, b);
            const once = applyOps(a, ops);
            expect(graphsEqual(applyOps(once, ops), once), `итерация ${i}`).toBe(true);
        }
    });
});
