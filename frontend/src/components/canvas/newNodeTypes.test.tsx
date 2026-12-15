// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { NODE_META, preview } from "./CanvasNode";
import { TABS } from "./NodePalette";
import { NODE_INFO } from "../../utils/glossary";

vi.mock("../../api/client", () => ({
    api: {
        listMarketplacePackages: vi.fn(async () => ({
            data: {
                items: [
                    {
                        slug: "bitrix24",
                        name: "Bitrix24",
                        version: "0.1.0",
                        actions: [{ key: "crm_lead_add", name: "Добавить лид", description: "Создаёт лид в CRM" }],
                    },
                ],
            },
        })),
    },
}));

import MarketplacePanel from "./MarketplacePanel";

afterEach(cleanup);

describe("шаги из вкладок палитры", () => {
    it("у каждого шага палитры есть оформление и русское описание, иначе он рисуется пустой рамкой", () => {
        const types = TABS.flatMap((t) => t.groups.flatMap((g) => g.items));
        expect(types.length).toBeGreaterThan(20);
        for (const type of types) {
            expect(NODE_META[type], `NODE_META.${type}`).toBeTruthy();
            expect(NODE_INFO[type], `NODE_INFO.${type}`).toBeTruthy();
        }
    });

    it("карточка показывает сводку настроек для кода, цикла, ожидания и расширения", () => {
        expect(preview("code", { code: "\n return 1 + 1;" })).toBe("JS: return 1 + 1;");
        expect(preview("code", {})).toBe("Напишите код шага");
        expect(preview("loop", { items: "{orders}" })).toBe("по элементам: {orders}");
        expect(preview("wait", { seconds: 90 })).toBe("ждать 1.5 мин");
        expect(preview("wait", { seconds: 5 })).toBe("ждать 5 с");
        expect(preview("merge", { policy: "any" })).toBe("ждёт первую готовую ветку");
        expect(preview("subworkflow", {})).toBe("выберите вложенный сценарий");
        expect(preview("integration", { integration: "bitrix24", action: "crm_lead_add" })).toBe("bitrix24 · crm_lead_add");
        expect(preview("integration", {})).toBe("выберите расширение");
    });
});

describe("каталог расширений", () => {
    it("«Добавить» передаёт расширение и действие, чтобы шаг появился на холсте", async () => {
        const onUse = vi.fn();
        render(<MarketplacePanel open onClose={() => {}} onUse={onUse} />);
        await waitFor(() => expect(screen.getByText("Добавить лид")).toBeTruthy());
        expect(screen.getByText("Создаёт лид в CRM")).toBeTruthy();
        fireEvent.click(screen.getByRole("button", { name: /Добавить$/ }));
        expect(onUse).toHaveBeenCalledWith("bitrix24", "crm_lead_add");
    });

    it("Esc закрывает панель", async () => {
        const onClose = vi.fn();
        render(<MarketplacePanel open onClose={onClose} />);
        await waitFor(() => expect(screen.getByText("Bitrix24")).toBeTruthy());
        fireEvent.keyDown(document, { key: "Escape" });
        expect(onClose).toHaveBeenCalled();
    });
});
