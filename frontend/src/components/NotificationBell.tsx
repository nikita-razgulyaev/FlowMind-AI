import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Bell, Check, UserPlus, X } from "lucide-react";
import { api } from "../api/client";
import { useNotifications } from "../store/notifications";
import type { AppNotification } from "../types/notifications";
import { timeAgo } from "../utils/timeAgo";

/** Колокольчик: новые запросы доступа и ответы на ваши запросы. Запрос можно разрешить или отклонить, не открывая сценарий. */
export default function NotificationBell() {
    const { items, unread, start, stop, markRead, markAllRead, resolveRequest, refresh } = useNotifications();
    const [open, setOpen] = useState(false);
    const [done, setDone] = useState<Record<number, string>>({});
    const [busy, setBusy] = useState<number | null>(null);
    const rootRef = useRef<HTMLDivElement>(null);
    const navigate = useNavigate();

    useEffect(() => {
        start();
        return () => stop();
    }, [start, stop]);

    useEffect(() => {
        if (!open) return;
        void refresh();
        const onPointer = (e: MouseEvent) => !rootRef.current?.contains(e.target as Node) && setOpen(false);
        const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
        document.addEventListener("mousedown", onPointer);
        document.addEventListener("keydown", onKey);
        return () => {
            document.removeEventListener("mousedown", onPointer);
            document.removeEventListener("keydown", onKey);
        };
    }, [open, refresh]);

    const go = (n: AppNotification) => {
        void markRead(n.id);
        if (n.link) {
            setOpen(false);
            navigate(n.link);
        }
    };

    const decide = async (n: AppNotification, approve: boolean) => {
        const { workflow_id, request_id } = n.data;
        if (!workflow_id || !request_id) return;
        setBusy(n.id);
        const res = approve ? await api.approveAccess(workflow_id, request_id, "editor") : await api.denyAccess(workflow_id, request_id);
        setBusy(null);
        // 404 — запрос уже обработан в другом месте; для списка это тоже «готово»
        if (res.error && res.status !== 404) {
            setDone((d) => ({ ...d, [n.id]: "Не удалось: " + res.error }));
            return;
        }
        setDone((d) => ({ ...d, [n.id]: res.error ? "Уже обработан" : approve ? "Разрешено" : "Отклонено" }));
        resolveRequest(n.id);
    };

    return (
        <div ref={rootRef} className="relative">
            <button
                type="button"
                onClick={() => setOpen((v) => !v)}
                aria-label={unread ? `Уведомления: ${unread} новых` : "Уведомления"}
                aria-haspopup="dialog"
                aria-expanded={open}
                title="Уведомления"
                className={`relative flex h-9 w-9 items-center justify-center rounded-lg transition-colors ${open ? "bg-gray-100 text-gray-900" : "text-gray-600 hover:bg-gray-100 hover:text-gray-900"}`}
            >
                <Bell className="h-5 w-5" />
                {unread > 0 && (
                    <span className="absolute -right-0.5 -top-0.5 min-w-[18px] rounded-full bg-red-500 px-1 text-center text-[10px] font-semibold leading-[18px] text-white">
                        {unread > 99 ? "99+" : unread}
                    </span>
                )}
            </button>

            {open && (
                <div role="dialog" aria-label="Уведомления" className="absolute right-0 top-full z-50 mt-2 w-96 max-w-[92vw] overflow-hidden rounded-xl border border-gray-200 bg-white shadow-xl">
                    <div className="flex items-center justify-between border-b px-4 py-2.5">
                        <span className="text-sm font-semibold text-gray-900">Уведомления</span>
                        <button type="button" onClick={() => void markAllRead()} disabled={!unread} className="text-xs font-medium text-indigo-700 hover:underline disabled:text-gray-300 disabled:no-underline">
                            Прочитать всё
                        </button>
                    </div>
                    <ul className="max-h-[28rem] divide-y divide-gray-100 overflow-auto">
                        {items.length === 0 && <li className="px-4 py-8 text-center text-sm text-gray-400">Пока ничего нового</li>}
                        {items.map((n) => {
                            const pending = n.kind === "access_request" && !n.read && !done[n.id];
                            return (
                                <li key={n.id} className={`px-4 py-3 ${n.read ? "" : "bg-indigo-50/40"}`}>
                                    <div className="flex items-start gap-2">
                                        {!n.read && <span aria-label="новое" className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-indigo-500" />}
                                        <button type="button" onClick={() => go(n)} className="min-w-0 flex-1 text-left">
                                            <span className="block text-sm font-medium leading-snug text-gray-900">{n.title}</span>
                                            {n.body && <span className="mt-0.5 block truncate text-xs text-gray-500">{n.body}</span>}
                                            <span className="mt-0.5 block text-[11px] text-gray-400">{timeAgo(n.created_at)}</span>
                                        </button>
                                    </div>
                                    {pending && (
                                        <div className="mt-2 flex gap-2 pl-4">
                                            <button type="button" disabled={busy === n.id} onClick={() => decide(n, true)}
                                                className="flex items-center gap-1 rounded-lg bg-indigo-600 px-3 py-1 text-xs font-medium text-white disabled:opacity-50">
                                                <Check className="h-3.5 w-3.5" /> Разрешить
                                            </button>
                                            <button type="button" disabled={busy === n.id} onClick={() => decide(n, false)}
                                                className="flex items-center gap-1 rounded-lg border border-gray-300 px-3 py-1 text-xs font-medium text-gray-700 disabled:opacity-50">
                                                <X className="h-3.5 w-3.5" /> Отклонить
                                            </button>
                                        </div>
                                    )}
                                    {done[n.id] && (
                                        <p className="mt-2 flex items-center gap-1 pl-4 text-xs text-gray-500"><UserPlus className="h-3.5 w-3.5" /> {done[n.id]}</p>
                                    )}
                                </li>
                            );
                        })}
                    </ul>
                </div>
            )}
        </div>
    );
}
