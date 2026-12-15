// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { pathFromIdOrLink } from "../../utils/openById";
import { timeAgo } from "../../utils/timeAgo";

const history = {
    my_role: "owner",
    current_branch_id: "b1",
    shown_branch_id: "b1",
    published_version_id: "c2",
    has_uncommitted: true,
    branches: [
        { id: "b1", name: "main", head_version_id: "c2", is_current: true },
        { id: "b2", name: "эксперимент", head_version_id: "c1", is_current: false },
    ],
    commits: [
        { id: "c2", number: 2, message: "Добавил ответ", author: { id: 1, name: "Иван" }, created_at: new Date().toISOString(), parent_id: "c1", branch_id: "b1", branch_name: "main", is_head: true, is_live: true },
        { id: "c1", number: 1, message: "Первая версия", author: { id: 1, name: "Иван" }, created_at: new Date().toISOString(), parent_id: null, branch_id: "b1", branch_name: "main", is_head: false, is_live: false },
    ],
};

const sharing = (over = {}) => ({
    public_id: "k7x2m9qa4d",
    visibility: "link",
    path: "/p/k7x2m9qa4d?key=abc",
    has_key: true,
    shared_version: { id: "c2", number: 2, message: "Добавил ответ" },
    collaborators: [],
    requests: [{ id: 5, user: { id: 9, name: "Анна", email: "anna@example.org" }, message: "Хочу помочь", created_at: null }],
    ...over,
});

vi.mock("../../api/client", () => ({
    api: {
        getHistory: vi.fn(async () => ({ data: history })),
        commitWorkflow: vi.fn(async () => ({ data: {} })),
        checkoutVersion: vi.fn(async () => ({ data: { id: 1, nodes: [], edges: [] } })),
        discardChanges: vi.fn(),
        createBranch: vi.fn(async () => ({ data: { id: 1, nodes: [], edges: [] } })),
        switchBranch: vi.fn(async () => ({ data: { id: 1, nodes: [], edges: [] } })),
        deleteBranch: vi.fn(),
        publishWorkflow: vi.fn(async () => ({ data: {} })),
        getSharing: vi.fn(async () => ({ data: sharing() })),
        setSharing: vi.fn(async (_id: number, v: string) => ({ data: sharing({ visibility: v }) })),
        rotateShareLink: vi.fn(async () => ({ data: sharing({ path: "/p/k7x2m9qa4d?key=new" }) })),
        approveAccess: vi.fn(async () => ({ data: sharing({ requests: [] }) })),
        denyAccess: vi.fn(async () => ({ data: sharing({ requests: [] }) })),
        addCollaborator: vi.fn(),
        setCollaboratorRole: vi.fn(),
        removeCollaborator: vi.fn(),
    },
}));

import { api } from "../../api/client";
import HistoryPanel from "./HistoryPanel";
import ShareDialog from "./ShareDialog";

beforeEach(() => vi.clearAllMocks());
afterEach(cleanup);

const panel = (over = {}) => (
    <HistoryPanel workflowId={7} open onClose={() => {}} hasUnsavedEdits={false} onSaveFirst={async () => true}
        onWorkflowChanged={vi.fn()} onHistoryChanged={vi.fn()} canPublish {...over} />
);

describe("история и ветки", () => {
    it("показывает коммиты с автором, меткой «боевая» и ветками", async () => {
        render(panel());
        await waitFor(() => expect(screen.getByText("Добавил ответ")).toBeTruthy());
        expect(screen.getByText("боевая")).toBeTruthy();
        expect(screen.getAllByText(/Иван/).length).toBe(2);
        expect(screen.getByRole("combobox", { name: "Ветка" })).toBeTruthy();
    });

    it("фиксация требует сообщение и вызывает API с ним", async () => {
        render(panel());
        const btn = await screen.findByRole("button", { name: /Зафиксировать/ });
        expect((btn as HTMLButtonElement).disabled).toBe(true);
        fireEvent.change(screen.getByPlaceholderText(/Что изменилось/), { target: { value: "  Новый ответ  " } });
        fireEvent.click(screen.getByRole("button", { name: /Зафиксировать/ }));
        await waitFor(() => expect(api.commitWorkflow).toHaveBeenCalledWith(7, "Новый ответ"));
    });

    it("перед фиксацией сначала сохраняет несохранённые правки; если сохранить не вышло, не фиксирует", async () => {
        const onSaveFirst = vi.fn(async () => false);
        render(panel({ hasUnsavedEdits: true, onSaveFirst }));
        fireEvent.change(await screen.findByPlaceholderText(/Что изменилось/), { target: { value: "x" } });
        fireEvent.click(screen.getByRole("button", { name: /Зафиксировать/ }));
        await waitFor(() => expect(onSaveFirst).toHaveBeenCalled());
        expect(api.commitWorkflow).not.toHaveBeenCalled();
    });

    it("«Перейти» открывает версию и сообщает редактору, что холст нужно перерисовать", async () => {
        const onWorkflowChanged = vi.fn();
        render(panel({ onWorkflowChanged }));
        fireEvent.click((await screen.findAllByRole("button", { name: /Перейти/ }))[1]);
        await waitFor(() => expect(api.checkoutVersion).toHaveBeenCalledWith(7, "c1", false));
        await waitFor(() => expect(onWorkflowChanged).toHaveBeenCalled());
    });

    it("«Сделать боевой» только у владельца и только для не боевых версий", async () => {
        const { unmount } = render(panel());
        expect((await screen.findAllByRole("button", { name: /Сделать боевой/ })).length).toBe(1);
        unmount();
        render(panel({ canPublish: false }));
        await screen.findByText("Добавил ответ");
        expect(screen.queryByRole("button", { name: /Сделать боевой/ })).toBeNull();
    });

    it("переключение ветки зовёт API и обновляет холст", async () => {
        const onWorkflowChanged = vi.fn();
        render(panel({ onWorkflowChanged }));
        fireEvent.change(await screen.findByRole("combobox", { name: "Ветка" }), { target: { value: "b2" } });
        await waitFor(() => expect(api.switchBranch).toHaveBeenCalledWith(7, "b2"));
        await waitFor(() => expect(onWorkflowChanged).toHaveBeenCalled());
    });
});

describe("окно доступа", () => {
    it("показывает ссылку, ID и версию, которую увидят посетители", async () => {
        render(<ShareDialog workflowId={7} open onClose={() => {}} />);
        await waitFor(() => expect((screen.getByLabelText("Ссылка на сценарий") as HTMLInputElement).value).toContain("/p/k7x2m9qa4d?key=abc"));
        expect(screen.getByText("k7x2m9qa4d")).toBeTruthy();
        expect(screen.getByText(/последнюю зафиксированную версию/)).toBeTruthy();
    });

    it("смена режима идёт через API и сообщает редактору новый режим", async () => {
        const onVisibilityChange = vi.fn();
        render(<ShareDialog workflowId={7} open onClose={() => {}} onVisibilityChange={onVisibilityChange} />);
        fireEvent.click(await screen.findByRole("radio", { name: /Публичный/ }));
        await waitFor(() => expect(api.setSharing).toHaveBeenCalledWith(7, "public"));
        await waitFor(() => expect(onVisibilityChange).toHaveBeenLastCalledWith("public"));
    });

    it("обновление ссылки требует подтверждения и показывает новую ссылку", async () => {
        const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
        render(<ShareDialog workflowId={7} open onClose={() => {}} />);
        fireEvent.click(await screen.findByRole("button", { name: /Обновить ссылку/ }));
        await waitFor(() => expect(api.rotateShareLink).toHaveBeenCalledWith(7));
        await waitFor(() => expect((screen.getByLabelText("Ссылка на сценарий") as HTMLInputElement).value).toContain("key=new"));
        confirm.mockReturnValue(false);
        fireEvent.click(screen.getByRole("button", { name: /Обновить ссылку/ }));
        expect(api.rotateShareLink).toHaveBeenCalledTimes(1);
        confirm.mockRestore();
    });

    it("владелец одобряет запрос на редактирование", async () => {
        render(<ShareDialog workflowId={7} open onClose={() => {}} />);
        expect(await screen.findByText(/Хочу помочь/)).toBeTruthy();
        fireEvent.click(screen.getByRole("button", { name: /Разрешить редактировать/ }));
        await waitFor(() => expect(api.approveAccess).toHaveBeenCalledWith(7, 5, "editor"));
    });

    it("в закрытом режиме ссылки нет", async () => {
        (api.getSharing as any).mockResolvedValueOnce({ data: sharing({ visibility: "private", path: "/p/k7x2m9qa4d", has_key: false, requests: [] }) });
        render(<ShareDialog workflowId={7} open onClose={() => {}} />);
        await screen.findByRole("radio", { name: /Закрыт/ });
        expect(screen.queryByLabelText("Ссылка на сценарий")).toBeNull();
    });
});

describe("утилиты", () => {
    it("pathFromIdOrLink понимает ID и ссылку с ключом, отвергает мусор", () => {
        expect(pathFromIdOrLink("K7X2M9QA4D")).toBe("/p/k7x2m9qa4d");
        expect(pathFromIdOrLink("https://flowmind.example/p/k7x2m9qa4d?key=ab-_cd")).toBe("/p/k7x2m9qa4d?key=ab-_cd");
        expect(pathFromIdOrLink("  ")).toBeNull();
        expect(pathFromIdOrLink("ab")).toBeNull();
        expect(pathFromIdOrLink("DROP TABLE;")).toBeNull();
    });

    it("timeAgo даёт понятные подписи", () => {
        const now = Date.parse("2026-12-10T12:00:00Z");
        expect(timeAgo("2026-12-10T11:59:50Z", now)).toBe("только что");
        expect(timeAgo("2026-12-10T11:55:00Z", now)).toContain("5");
        expect(timeAgo(null)).toBe("");
    });
});
