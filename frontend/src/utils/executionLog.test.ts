import { describe, expect, it } from "vitest";
import { buildLines, splitBold } from "./executionLog";

describe("splitBold", () => {
    it("убирает звёздочки и помечает жирные куски", () => {
        expect(splitBold("**Саммари встречи:** релиз в среду. **Action items:**")).toEqual([
            { text: "Саммари встречи:", bold: true },
            { text: " релиз в среду. ", bold: false },
            { text: "Action items:", bold: true },
        ]);
    });

    it("оставляет текст без пары и пустые ** как есть", () => {
        expect(splitBold("2 ** 3 и **без пары")).toEqual([{ text: "2 ** 3 и **без пары", bold: false }]);
        expect(splitBold("")).toEqual([]);
    });
});

describe("buildLines", () => {
    const logs = [
        { node_id: "t", type: "manual", input: {}, output: { input: "Где мой заказ 5521?" } },
        { node_id: "l", type: "llm", input: {}, output: "Добрый день! Проверяем Ваш заказ." },
    ];

    it("показывает текст триггера и ответ нейросети, даже если вход запуска пустой", () => {
        const lines = buildLines("", logs);
        expect(lines).toEqual([
            { who: "Пользователь", text: "Где мой заказ 5521?", tone: "user" },
            { who: "Нейросеть", text: "Добрый день! Проверяем Ваш заказ.", tone: "agent" },
        ]);
    });

    it("не дублирует текст пользователя, если он пришёл во входе запуска", () => {
        const lines = buildLines("Привет", logs);
        expect(lines.filter((l) => l.who === "Пользователь")).toHaveLength(1);
        expect(lines[0].text).toBe("Привет");
    });

    it("пропускает шаги с пустым результатом", () => {
        expect(buildLines("", [{ node_id: "x", type: "llm", input: {}, output: "  " }])).toEqual([]);
    });
});
