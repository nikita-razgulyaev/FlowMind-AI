// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./WorkflowEditor", () => ({ nodeTypes: {}, toFlowNode: (n: any) => ({ id: n.id, type: "default", position: { x: 0, y: 0 }, data: {} }), toFlowEdge: (e: any) => ({ id: e.id, source: e.from_node, target: e.to_node }) }));
vi.mock("@xyflow/react", () => ({
    ReactFlow: ({ nodes, children }: any) => <div data-testid="flow">{nodes.length} шагов{children}</div>,
    Background: () => null, Controls: () => null, MiniMap: () => null,
}));
vi.mock("@xyflow/react/dist/style.css", () => ({}));
vi.mock("../components/canvas/CanvasNode", () => ({ MINIMAP_COLORS: {} }));

const base = {
    public_id: "k7x2m9qa4d", name: "Бот поддержки", description: "", visibility: "link", owner: null, forked_from: null,
    version: { id: "c1", number: 3, message: "Ответы клиентам", created_at: null },
    nodes: [{ id: "a", type: "manual", config: {} }, { id: "b", type: "print", config: {} }],
    edges: [{ id: "e", from_node: "a", to_node: "b" }],
    my_role: null, workflow_id: null, request_status: null, signed_in: true,
};

vi.mock("../api/client", () => ({
    api: { getPublicWorkflow: vi.fn(), requestEditAccess: vi.fn(async () => ({ data: { ok: true } })), forkPublicWorkflow: vi.fn(async () => ({ data: { id: 55, name: "x" } })) },
}));
import { api } from "../api/client";
import PublicWorkflowPage from "./PublicWorkflowPage";

const show = (data: any, error?: any) => {
    (api.getPublicWorkflow as any).mockResolvedValue(error ? { error: error.text, code: error.code } : { data });
    return render(
        <MemoryRouter initialEntries={["/p/k7x2m9qa4d?key=abc"]}>
            <Routes>
                <Route path="/p/:publicId" element={<PublicWorkflowPage />} />
                <Route path="/workflow/:id" element={<div>редактор</div>} />
            </Routes>
        </MemoryRouter>,
    );
};

beforeEach(() => vi.clearAllMocks());
afterEach(cleanup);

describe("страница просмотра по ссылке", () => {
    it("зритель видит сценарий только для чтения и может запросить доступ или скопировать", async () => {
        show(base);
        expect(await screen.findByText("Бот поддержки")).toBeTruthy();
        expect(screen.getByText("Только просмотр")).toBeTruthy();
        expect(screen.getByTestId("flow").textContent).toContain("2 шагов");
        expect(screen.getByRole("button", { name: /Запросить доступ к редактированию/ })).toBeTruthy();
        expect(screen.getByRole("button", { name: /Скопировать себе/ })).toBeTruthy();
        expect(screen.queryByText(/Открыть в редакторе/)).toBeNull();
    });

    it("запрос доступа уходит с ключом ссылки и сообщением", async () => {
        show(base);
        fireEvent.click(await screen.findByRole("button", { name: /Запросить доступ/ }));
        fireEvent.change(screen.getByPlaceholderText(/Например/), { target: { value: "Хочу помочь" } });
        fireEvent.click(screen.getByRole("button", { name: "Отправить запрос" }));
        await waitFor(() => expect(api.requestEditAccess).toHaveBeenCalledWith("k7x2m9qa4d", "abc", "Хочу помочь"));
    });

    it("копирование ведёт в редактор нового сценария", async () => {
        show(base);
        fireEvent.click(await screen.findByRole("button", { name: /Скопировать себе/ }));
        await waitFor(() => expect(api.forkPublicWorkflow).toHaveBeenCalledWith("k7x2m9qa4d", "abc"));
        expect(await screen.findByText("редактор")).toBeTruthy();
    });

    it("после одобрения — кнопка открыть в редакторе; ожидание решения — отдельная подпись", async () => {
        const { unmount } = show({ ...base, my_role: "editor", workflow_id: 12 });
        expect(await screen.findByText(/Открыть в редакторе/)).toBeTruthy();
        expect(screen.queryByRole("button", { name: /Запросить доступ/ })).toBeNull();
        unmount();
        show({ ...base, request_status: "pending" });
        expect(await screen.findByText(/ждём решения владельца/)).toBeTruthy();
    });

    it("без входа предлагает войти, а не показывает кнопки", async () => {
        show({ ...base, signed_in: false });
        expect(await screen.findByText(/Войдите/)).toBeTruthy();
        expect(screen.queryByRole("button", { name: /Скопировать себе/ })).toBeNull();
    });

    it("закрытый или обновлённый ключ — понятное сообщение, ничего лишнего не раскрывается", async () => {
        show(null, { text: "Сценарий не найден или доступ закрыт", code: "not_found" });
        expect(await screen.findByText("Сценарий не найден")).toBeTruthy();
        expect(screen.getByText(/владелец мог её обновить/)).toBeTruthy();
    });
});
