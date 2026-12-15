import { useCallback, useEffect, useState } from "react";
import { Check, Copy, Globe, Link2, Loader2, Lock, RefreshCw, Trash2, UserPlus, X } from "lucide-react";
import { api } from "../../api/client";
import type { SharingData, Visibility } from "../../types/collab";

type Props = {
    workflowId?: number;
    open: boolean;
    onClose: () => void;
    onVisibilityChange?: (v: Visibility) => void;
    /** Что-то изменилось (решение по запросу, участники): обновить колокольчик и значки */
    onChanged?: () => void;
};

const MODES: { value: Visibility; icon: typeof Lock; title: string; text: string }[] = [
    { value: "private", icon: Lock, title: "Закрыт", text: "Видите только вы и те, кого вы пригласили." },
    { value: "link", icon: Link2, title: "По ссылке", text: "Любой, у кого есть ссылка, может смотреть и копировать себе. Ссылку можно обновить в любой момент." },
    { value: "public", icon: Globe, title: "Публичный", text: "Любой может найти сценарий по его ID, посмотреть и скопировать." },
];

/** Доступ к сценарию: кто может смотреть, ссылка, участники и запросы на редактирование. */
export default function ShareDialog({ workflowId, open, onClose, onVisibilityChange, onChanged }: Props) {
    const [data, setData] = useState<SharingData | null>(null);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [copied, setCopied] = useState<"link" | "id" | null>(null);
    const [email, setEmail] = useState("");
    const [role, setRole] = useState<"editor" | "viewer">("editor");

    const apply = (res: { data?: SharingData; error?: string }) => {
        setBusy(false);
        if (res.error) {
            setError(String(res.error));
            return false;
        }
        setError(null);
        setData(res.data as SharingData);
        onVisibilityChange?.((res.data as SharingData).visibility);
        onChanged?.();
        return true;
    };

    const load = useCallback(async () => {
        if (!workflowId) return;
        const res = await api.getSharing(workflowId);
        apply(res as any);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [workflowId]);

    useEffect(() => {
        if (open) load();
    }, [open, load]);

    useEffect(() => {
        if (!open) return;
        const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
        document.addEventListener("keydown", onKey);
        return () => document.removeEventListener("keydown", onKey);
    }, [open, onClose]);

    if (!open) return null;

    const full = (path: string) => `${window.location.origin}${path}`;
    const copy = async (text: string, what: "link" | "id") => {
        try {
            await navigator.clipboard.writeText(text);
            setCopied(what);
            window.setTimeout(() => setCopied(null), 1500);
        } catch {
            /* буфер недоступен: поле можно выделить и скопировать вручную */
        }
    };
    const act = async (fn: () => Promise<any>) => {
        setBusy(true);
        apply(await fn());
    };

    return (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-4" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
            <div role="dialog" aria-label="Доступ к сценарию" className="flex max-h-[90vh] w-full max-w-lg flex-col rounded-2xl bg-white shadow-2xl">
                <div className="flex items-center justify-between border-b px-5 py-3">
                    <h2 className="text-base font-semibold text-gray-900">Доступ к сценарию</h2>
                    <button type="button" onClick={onClose} aria-label="Закрыть" className="rounded p-1 text-gray-500 hover:bg-gray-100"><X className="h-4 w-4" /></button>
                </div>

                <div className="space-y-5 overflow-auto px-5 py-4">
                    {!data && !error && <div className="flex justify-center py-6"><Loader2 className="h-5 w-5 animate-spin text-gray-400" /></div>}
                    {error && <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}

                    {data && (
                        <>
                            <section className="space-y-2" aria-label="Режим доступа">
                                {MODES.map((m) => (
                                    <label key={m.value}
                                        className={`flex cursor-pointer items-start gap-3 rounded-xl border p-3 ${data.visibility === m.value ? "border-indigo-500 bg-indigo-50" : "border-gray-200 hover:bg-gray-50"}`}>
                                        <input type="radio" name="visibility" className="mt-1" checked={data.visibility === m.value} disabled={busy}
                                            onChange={() => act(() => api.setSharing(workflowId!, m.value))} />
                                        <m.icon className="mt-0.5 h-4 w-4 shrink-0 text-gray-600" />
                                        <span>
                                            <span className="block text-sm font-medium text-gray-900">{m.title}</span>
                                            <span className="block text-xs text-gray-500">{m.text}</span>
                                        </span>
                                    </label>
                                ))}
                            </section>

                            {data.visibility !== "private" && (
                                <section className="space-y-2">
                                    <div className="flex items-center gap-2 rounded-lg border border-gray-200 bg-gray-50 px-2 py-1.5">
                                        <input readOnly value={full(data.path)} onFocus={(e) => e.target.select()} aria-label="Ссылка на сценарий"
                                            className="min-w-0 flex-1 bg-transparent text-xs text-gray-700 outline-none" />
                                        <button type="button" onClick={() => copy(full(data.path), "link")}
                                            className="flex shrink-0 items-center gap-1 rounded px-2 py-1 text-xs font-medium text-indigo-700 hover:bg-indigo-50">
                                            {copied === "link" ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />} {copied === "link" ? "Скопировано" : "Копировать"}
                                        </button>
                                    </div>
                                    <div className="flex items-center justify-between text-xs text-gray-500">
                                        <span>
                                            ID сценария: <button type="button" onClick={() => copy(data.public_id, "id")} className="font-mono font-medium text-gray-800 hover:underline" title="Копировать ID">{data.public_id}</button>
                                            {copied === "id" && " · скопировано"}
                                        </span>
                                        {data.visibility === "link" && (
                                            <button type="button" disabled={busy}
                                                onClick={() => window.confirm("Старая ссылка перестанет работать, ID сценария останется прежним. Обновить ссылку?") && act(() => api.rotateShareLink(workflowId!))}
                                                className="flex items-center gap-1 font-medium text-gray-700 hover:text-indigo-700 disabled:opacity-50">
                                                <RefreshCw className="h-3.5 w-3.5" /> Обновить ссылку
                                            </button>
                                        )}
                                    </div>
                                    <p className={`rounded-lg px-3 py-2 text-xs ${data.shared_version ? "bg-gray-50 text-gray-600" : "bg-amber-50 text-amber-800"}`}>
                                        {data.shared_version
                                            ? `Посетители видят последнюю зафиксированную версию ветки main: №${data.shared_version.number} «${data.shared_version.message}». Секреты и подключения скрываются.`
                                            : "Пока нечего показывать: зафиксируйте версию в ветке main (История и ветки → Зафиксировать)."}
                                    </p>
                                </section>
                            )}

                            {data.requests.length > 0 && (
                                <section aria-label="Запросы на редактирование" className="space-y-2">
                                    <h3 className="text-sm font-semibold text-gray-900">Запросы на редактирование · {data.requests.length}</h3>
                                    {data.requests.map((r) => (
                                        <div key={r.id} className="rounded-xl border border-amber-200 bg-amber-50 p-3">
                                            <p className="text-sm font-medium text-gray-900">{r.user.name} <span className="font-normal text-gray-500">{r.user.email}</span></p>
                                            {r.message && <p className="mt-0.5 text-xs text-gray-600">«{r.message}»</p>}
                                            <div className="mt-2 flex gap-2">
                                                <button type="button" disabled={busy} onClick={() => act(() => api.approveAccess(workflowId!, r.id, "editor"))}
                                                    className="rounded-lg bg-indigo-600 px-3 py-1 text-xs font-medium text-white disabled:opacity-50">Разрешить редактировать</button>
                                                <button type="button" disabled={busy} onClick={() => act(() => api.denyAccess(workflowId!, r.id))}
                                                    className="rounded-lg border border-gray-300 px-3 py-1 text-xs font-medium text-gray-700 disabled:opacity-50">Отклонить</button>
                                            </div>
                                        </div>
                                    ))}
                                </section>
                            )}

                            <section aria-label="Участники" className="space-y-2">
                                <h3 className="text-sm font-semibold text-gray-900">Участники</h3>
                                {data.collaborators.length === 0 && <p className="text-xs text-gray-500">Пока только вы. Участник с ролью «редактор» правит рабочую копию вместе с вами, но не может включать сценарий в работу и менять доступ.</p>}
                                {data.collaborators.map((c) => (
                                    <div key={c.user_id} className="flex items-center gap-2 text-sm">
                                        <span className="min-w-0 flex-1 truncate">{c.name} <span className="text-xs text-gray-400">{c.email}</span></span>
                                        <select value={c.role} disabled={busy} aria-label={`Роль: ${c.name}`}
                                            onChange={(e) => act(() => api.setCollaboratorRole(workflowId!, c.user_id, e.target.value as "editor" | "viewer"))}
                                            className="rounded border border-gray-300 px-1.5 py-1 text-xs">
                                            <option value="editor">Редактор</option>
                                            <option value="viewer">Зритель</option>
                                        </select>
                                        <button type="button" disabled={busy} onClick={() => act(() => api.removeCollaborator(workflowId!, c.user_id))}
                                            aria-label={`Убрать: ${c.name}`} className="text-gray-400 hover:text-red-600"><Trash2 className="h-4 w-4" /></button>
                                    </div>
                                ))}
                                <form className="flex items-center gap-2" onSubmit={(e) => { e.preventDefault(); if (email.trim()) act(async () => { const r = await api.addCollaborator(workflowId!, email.trim(), role); if (!r.error) setEmail(""); return r; }); }}>
                                    <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Почта пользователя FlowMind"
                                        className="min-w-0 flex-1 rounded-lg border border-gray-300 px-2.5 py-1.5 text-sm" />
                                    <select value={role} onChange={(e) => setRole(e.target.value as "editor" | "viewer")} aria-label="Роль приглашённого" className="rounded-lg border border-gray-300 px-1.5 py-1.5 text-xs">
                                        <option value="editor">Редактор</option>
                                        <option value="viewer">Зритель</option>
                                    </select>
                                    <button type="submit" disabled={busy || !email.trim()} className="flex items-center gap-1 rounded-lg bg-gray-900 px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50">
                                        <UserPlus className="h-3.5 w-3.5" /> Добавить
                                    </button>
                                </form>
                            </section>
                        </>
                    )}
                </div>
            </div>
        </div>
    );
}
