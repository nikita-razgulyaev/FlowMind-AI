// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import EditorToolbar, { type EditorToolbarProps } from "./EditorToolbar";

afterEach(cleanup);

function props(over: Partial<EditorToolbarProps> = {}): EditorToolbarProps {
    return {
        name: "Бот поддержки",
        onNameChange: vi.fn(),
        description: "",
        onEditDescription: vi.fn(),
        isEditing: true,
        isDirty: false,
        isSaving: false,
        onSave: vi.fn(),
        hasListener: false,
        isActive: false,
        isToggling: false,
        onToggleActive: vi.fn(),
        isRunning: false,
        onRun: vi.fn(),
        onStop: vi.fn(),
        checkLevel: "ok",
        checkCount: 0,
        onCheck: vi.fn(),
        showAiChat: false,
        onToggleAiChat: vi.fn(),
        showLog: false,
        onToggleLog: vi.fn(),
        onOpenPanel: vi.fn(),
        onImport: vi.fn(),
        onExport: vi.fn(),
        ...over,
    };
}

describe("шапка редактора", () => {
    it("главные действия видны сразу, редкие спрятаны в меню «Ещё»", () => {
        render(<EditorToolbar {...props()} />);
        for (const name of ["Запустить", "Сохранить", "Проверить", "ИИ помощник", "Журнал"]) {
            expect(screen.getByRole("button", { name })).toBeTruthy();
        }
        expect(screen.queryByRole("menuitem")).toBeNull();
        fireEvent.click(screen.getByRole("button", { name: /Ещё/ }));
        expect(screen.getAllByRole("menuitem").map((m) => m.textContent)).toEqual(
            expect.arrayContaining([expect.stringContaining("История и ветки"), expect.stringContaining("Переменные"), expect.stringContaining("Тест-кейсы"), expect.stringContaining("Импорт"), expect.stringContaining("Экспорт"), expect.stringContaining("Маркетплейс")]),
        );
    });

    it("пункт меню вызывает нужное действие и закрывает меню; Esc тоже закрывает", () => {
        const p = props();
        render(<EditorToolbar {...p} />);
        fireEvent.click(screen.getByRole("button", { name: /Ещё/ }));
        fireEvent.click(screen.getByRole("menuitem", { name: /История и ветки/ }));
        expect(p.onOpenPanel).toHaveBeenCalledWith("versions");
        expect(screen.queryByRole("menu")).toBeNull();
        fireEvent.click(screen.getByRole("button", { name: /Ещё/ }));
        fireEvent.keyDown(document, { key: "Escape" });
        expect(screen.queryByRole("menu")).toBeNull();
    });

    it("показывает состояние сохранения: новый → не сохранено → сохранено", () => {
        const { rerender } = render(<EditorToolbar {...props({ isEditing: false })} />);
        expect(screen.getByRole("status").textContent).toContain("Новый");
        rerender(<EditorToolbar {...props({ isDirty: true })} />);
        expect(screen.getByRole("status").textContent).toContain("Не сохранено");
        rerender(<EditorToolbar {...props()} />);
        expect(screen.getByRole("status").textContent).toContain("Сохранено");
    });

    it("запуск недоступен у несохранённого сценария; во время запуска кнопка останавливает", () => {
        const { rerender } = render(<EditorToolbar {...props({ isEditing: false })} />);
        expect((screen.getByRole("button", { name: "Запустить" }) as HTMLButtonElement).disabled).toBe(true);
        const p = props({ isRunning: true });
        rerender(<EditorToolbar {...p} />);
        fireEvent.click(screen.getByRole("button", { name: "Остановить" }));
        expect(p.onStop).toHaveBeenCalled();
    });

    it("у сценария со слушателем вместо запуска — «Включить», счётчик проверки виден", () => {
        render(<EditorToolbar {...props({ hasListener: true, checkLevel: "error", checkCount: 3 })} />);
        expect(screen.getByRole("button", { name: "Включить" })).toBeTruthy();
        expect(screen.queryByRole("button", { name: "Запустить" })).toBeNull();
        expect(screen.getByRole("button", { name: "Проверить" }).textContent).toContain("3");
    });

    it("описание не занимает место, пока пустое, но его можно добавить через меню «Ещё»", () => {
        const p = props();
        const { rerender } = render(<EditorToolbar {...p} />);
        expect(screen.queryByTitle("Изменить описание")).toBeNull();
        fireEvent.click(screen.getByRole("button", { name: /Ещё/ }));
        fireEvent.click(screen.getByRole("menuitem", { name: /Добавить описание/ }));
        expect(p.onEditDescription).toHaveBeenCalled();
        rerender(<EditorToolbar {...props({ description: "Отвечает клиентам" })} />);
        expect(screen.getByTitle("Изменить описание").textContent).toBe("Отвечает клиентам");
    });

    it("рядом с названием видны ветка и режим доступа; клик открывает историю или доступ", () => {
        const p = props({ branchName: "main", hasUncommitted: true, visibility: "link" });
        render(<EditorToolbar {...p} />);
        fireEvent.click(screen.getByTitle(/незафиксированные изменения/));
        expect(p.onOpenPanel).toHaveBeenCalledWith("versions");
        fireEvent.click(screen.getByTitle("Доступ к сценарию"));
        expect(p.onOpenPanel).toHaveBeenCalledWith("share");
        expect(screen.getByText("По ссылке")).toBeTruthy();
    });

    it("редактор: видит свою роль, не видит доступ и не может запускать", () => {
        render(<EditorToolbar {...props({ role: "editor", branchName: "main" })} />);
        expect(screen.getByText("Вы редактор")).toBeTruthy();
        expect(screen.queryByTitle("Доступ к сценарию")).toBeNull();
        expect((screen.getByRole("button", { name: "Запустить" }) as HTMLButtonElement).disabled).toBe(true);
        fireEvent.click(screen.getByRole("button", { name: /Ещё/ }));
        expect(screen.queryByRole("menuitem", { name: /Доступ и участники/ })).toBeNull();
    });

    it("у несохранённого сценария ветки и доступа нет", () => {
        render(<EditorToolbar {...props({ isEditing: false, branchName: "main" })} />);
        expect(screen.queryByTitle("История и ветки")).toBeNull();
        expect(screen.queryByTitle("Доступ к сценарию")).toBeNull();
    });

    it("на значке доступа видно число запросов, ждущих решения; колокольчик встраивается в шапку", () => {
        render(<EditorToolbar {...props({ visibility: "public", pendingRequests: 3, notifications: <button aria-label="Колокольчик" /> })} />);
        expect(screen.getByLabelText("запросов на доступ: 3").textContent).toBe("3");
        expect(screen.getByRole("button", { name: "Колокольчик" })).toBeTruthy();
    });

    it("без ожидающих запросов число не показывается", () => {
        render(<EditorToolbar {...props({ visibility: "public", pendingRequests: 0 })} />);
        expect(screen.queryByLabelText(/запросов на доступ/)).toBeNull();
    });
});
