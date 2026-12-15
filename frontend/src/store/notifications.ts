import { create } from "zustand";
import { api } from "../api/client";
import type { AppNotification } from "../types/notifications";

interface NotificationsState {
    items: AppNotification[];
    unread: number;
    loaded: boolean;
    refresh(): Promise<void>;
    markRead(id: number): Promise<void>;
    markAllRead(): Promise<void>;
    /** Запрос доступа обработан прямо в списке: убираем «новизну» без ожидания ответа сервера */
    resolveRequest(id: number): void;
    start(): void;
    stop(): void;
    reset(): void;
}

const POLL_MS = 30_000;
let timer: ReturnType<typeof setInterval> | null = null;
let onFocus: (() => void) | null = null;
/** Растёт при каждой локальной правке (прочитано, обработано). Ответ на обновление, начатое раньше, устарел и отбрасывается. */
let epoch = 0;

/** Уведомления опрашиваются раз в полминуты и при возвращении на вкладку: этого достаточно, а соединение держать не нужно. */
export const useNotifications = create<NotificationsState>((set, get) => ({
    items: [],
    unread: 0,
    loaded: false,

    async refresh() {
        const startedAt = epoch;
        const { data, error } = await api.listNotifications(30);
        if (startedAt !== epoch) return;                       // пока шёл запрос, пользователь что-то отметил: ответ мог быть старым
        if (!error && data) set({ items: data.items, unread: data.unread, loaded: true });
    },

    async markRead(id) {
        const item = get().items.find((n) => n.id === id);
        if (!item || item.read) return;
        epoch++;
        set((s) => ({ items: s.items.map((n) => (n.id === id ? { ...n, read: true } : n)), unread: Math.max(0, s.unread - 1) }));
        await api.markNotificationRead(id);
        void get().refresh();
    },

    async markAllRead() {
        epoch++;
        set((s) => ({ items: s.items.map((n) => ({ ...n, read: true })), unread: 0 }));
        await api.markAllNotificationsRead();
        void get().refresh();
    },

    resolveRequest(id) {
        epoch++;
        set((s) => {
            const was = s.items.find((n) => n.id === id);
            return { items: s.items.map((n) => (n.id === id ? { ...n, read: true } : n)), unread: Math.max(0, s.unread - (was && !was.read ? 1 : 0)) };
        });
    },

    start() {
        if (timer) return;
        void get().refresh();
        timer = setInterval(() => { if (document.visibilityState === "visible") void get().refresh(); }, POLL_MS);
        onFocus = () => { if (document.visibilityState === "visible") void get().refresh(); };
        document.addEventListener("visibilitychange", onFocus);
    },

    stop() {
        if (timer) clearInterval(timer);
        timer = null;
        if (onFocus) document.removeEventListener("visibilitychange", onFocus);
        onFocus = null;
    },

    reset() {
        get().stop();
        set({ items: [], unread: 0, loaded: false });
    },
}));
