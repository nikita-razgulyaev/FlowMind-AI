// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const request = (id: number, over: object = {}) => ({
    id, kind: "access_request", title: "Анна просит доступ к редактированию сценария «Бот»", body: "«Хочу помочь»",
    link: "/workflow/7?share=1", data: { workflow_id: 7, request_id: 100 + id }, read: false, created_at: new Date().toISOString(), ...over,
});

vi.mock("../api/client", () => ({
    api: {
        listNotifications: vi.fn(),
        markNotificationRead: vi.fn(async () => ({ data: { unread: 0 } })),
        markAllNotificationsRead: vi.fn(async () => ({ data: { unread: 0 } })),
        approveAccess: vi.fn(async () => ({ data: {} })),
        denyAccess: vi.fn(async () => ({ data: {} })),
    },
}));

import { api } from "../api/client";
import { useNotifications } from "../store/notifications";
import NotificationBell from "./NotificationBell";

function show(items: any[], unread = items.filter((n) => !n.read).length) {
    (api.listNotifications as any).mockResolvedValue({ data: { items, unread } });
    return render(
        <MemoryRouter initialEntries={["/"]}>
            <Routes>
                <Route path="/" element={<NotificationBell />} />
                <Route path="/workflow/:id" element={<div>страница сценария</div>} />
            </Routes>
        </MemoryRouter>,
    );
}

beforeEach(() => {
    vi.clearAllMocks();
    useNotifications.getState().reset();
});
afterEach(() => {
    cleanup();
    useNotifications.getState().stop();
});

describe("колокольчик", () => {
    it("показывает число новых; без новых — без числа", async () => {
        show([request(1), request(2), request(3, { read: true })]);
        expect(await screen.findByRole("button", { name: "Уведомления: 2 новых" })).toBeTruthy();
        cleanup();
        useNotifications.getState().reset();
        show([request(3, { read: true })]);
        expect(await screen.findByRole("button", { name: "Уведомления" })).toBeTruthy();
    });

    it("«Разрешить» сразу из списка: запрос обрабатывается, уведомление перестаёт быть новым", async () => {
        show([request(1)]);
        fireEvent.click(await screen.findByRole("button", { name: /Уведомления: 1/ }));
        fireEvent.click(await screen.findByRole("button", { name: /Разрешить/ }));
        await waitFor(() => expect(api.approveAccess).toHaveBeenCalledWith(7, 101, "editor"));
        expect(await screen.findByText("Разрешено")).toBeTruthy();
        expect(screen.queryByRole("button", { name: /Разрешить/ })).toBeNull();
        expect(useNotifications.getState().unread).toBe(0);
    });

    it("«Отклонить» тоже работает, а запрос, уже обработанный в другом месте, не считается ошибкой", async () => {
        show([request(1), request(2)]);
        fireEvent.click(await screen.findByRole("button", { name: /Уведомления: 2/ }));
        const deny = await screen.findAllByRole("button", { name: /Отклонить/ });
        fireEvent.click(deny[0]);
        await waitFor(() => expect(api.denyAccess).toHaveBeenCalled());
        (api.approveAccess as any).mockResolvedValueOnce({ error: "Запрос не найден", status: 404 });
        fireEvent.click(await screen.findByRole("button", { name: /Разрешить/ }));
        expect(await screen.findByText("Уже обработан")).toBeTruthy();
    });

    it("клик по уведомлению открывает ссылку и помечает прочитанным", async () => {
        show([request(1)]);
        fireEvent.click(await screen.findByRole("button", { name: /Уведомления: 1/ }));
        fireEvent.click(await screen.findByText(/Анна просит доступ/));
        expect(await screen.findByText("страница сценария")).toBeTruthy();
        expect(api.markNotificationRead).toHaveBeenCalledWith(1);
    });

    it("«Прочитать всё» обнуляет счётчик", async () => {
        const all = [request(1), request(2)];
        show(all);
        (api.markAllNotificationsRead as any).mockImplementationOnce(async () => {
            // сервер уже знает о прочтении: последующее обновление списка вернёт всё прочитанным
            (api.listNotifications as any).mockResolvedValue({ data: { items: all.map((n) => ({ ...n, read: true })), unread: 0 } });
            return { data: { unread: 0 } };
        });
        fireEvent.click(await screen.findByRole("button", { name: /Уведомления: 2/ }));
        fireEvent.click(screen.getByRole("button", { name: "Прочитать всё" }));
        await waitFor(() => expect(api.markAllNotificationsRead).toHaveBeenCalled());
        await waitFor(() => expect(useNotifications.getState().unread).toBe(0));
        expect(screen.getByRole("button", { name: "Уведомления" })).toBeTruthy();
    });

    it("ответы на ваши запросы не содержат кнопок решения", async () => {
        show([{ ...request(1), kind: "access_approved", title: "Вам разрешили редактировать сценарий «Бот»", body: "", data: { workflow_id: 7 } }]);
        fireEvent.click(await screen.findByRole("button", { name: /Уведомления: 1/ }));
        expect(await screen.findByText(/Вам разрешили/)).toBeTruthy();
        expect(screen.queryByRole("button", { name: /Разрешить/ })).toBeNull();
    });

    it("пустой список — понятная подпись", async () => {
        show([]);
        fireEvent.click(await screen.findByRole("button", { name: "Уведомления" }));
        expect(await screen.findByText("Пока ничего нового")).toBeTruthy();
    });
});

describe("устаревший ответ сервера", () => {
    it("обновление, начатое до клика «Прочитать всё», не возвращает прочитанное обратно", async () => {
        const all = [request(1)] as any[];
        let release: (v: unknown) => void = () => {};
        (api.listNotifications as any).mockImplementationOnce(() => new Promise((r) => { release = r; }));
        const stale = useNotifications.getState().refresh();                       // запрос ушёл, ответ придёт позже
        useNotifications.setState({ items: all, unread: 1 });
        (api.listNotifications as any).mockResolvedValue({ data: { items: all.map((n) => ({ ...n, read: true })), unread: 0 } });
        await useNotifications.getState().markAllRead();
        release({ data: { items: all, unread: 1 } });                               // устаревший ответ приходит после клика
        await stale;
        expect(useNotifications.getState().unread).toBe(0);
        expect(useNotifications.getState().items[0].read).toBe(true);
    });
});

describe("опрос", () => {
    it("обновляется раз в полминуты, пока вкладка видна", async () => {
        vi.useFakeTimers();
        try {
            (api.listNotifications as any).mockResolvedValue({ data: { items: [], unread: 0 } });
            const store = useNotifications.getState();
            store.start();
            await vi.advanceTimersByTimeAsync(0);
            expect((api.listNotifications as any).mock.calls.length).toBe(1);
            await vi.advanceTimersByTimeAsync(30_000);
            expect((api.listNotifications as any).mock.calls.length).toBe(2);
            store.stop();
            await vi.advanceTimersByTimeAsync(60_000);
            expect((api.listNotifications as any).mock.calls.length).toBe(2);
        } finally {
            vi.useRealTimers();
        }
    });
});
