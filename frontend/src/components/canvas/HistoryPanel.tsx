import { useCallback, useEffect, useRef, useState } from "react";
import { GitBranch, GitCommitHorizontal, Loader2, Plus, RotateCcw, Rocket, Trash2, Undo2, X } from "lucide-react";
import { api } from "../../api/client";
import type { Workflow } from "../../types/workflow";
import type { Commit, HistoryData } from "../../types/collab";
import { timeAgo } from "../../utils/timeAgo";

type Props = {
    workflowId?: number;
    open: boolean;
    onClose: () => void;
    /** В редакторе есть правки, ещё не сохранённые на сервере */
    hasUnsavedEdits: boolean;
    /** Сохранить рабочую копию перед фиксацией; false — не получилось */
    onSaveFirst: () => Promise<boolean>;
    /** Рабочая копия на сервере изменилась (переход к версии, ветка): перерисовать холст */
    onWorkflowChanged: (wf: Workflow) => void;
    /** История изменилась: обновить метку ветки и счётчик изменений в шапке */
    onHistoryChanged: () => void;
    canPublish: boolean;
};

/** История как в Git, но проще: зафиксировать, перейти к версии, создать ветку, сделать версию боевой. */
export default function HistoryPanel({ workflowId, open, onClose, hasUnsavedEdits, onSaveFirst, onWorkflowChanged, onHistoryChanged, canPublish }: Props) {
    const [data, setData] = useState<HistoryData | null>(null);
    const [message, setMessage] = useState("");
    const [busy, setBusy] = useState(false);
    const [notice, setNotice] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
    const [newBranch, setNewBranch] = useState<{ from?: string; name: string } | null>(null);
    const lastErrorCode = useRef<string | undefined>(undefined);

    const load = useCallback(async (branchId?: string) => {
        if (!workflowId) return;
        const { data: h, error } = await api.getHistory(workflowId, branchId);
        if (error) setNotice({ kind: "error", text: String(error) });
        else setData(h);
    }, [workflowId]);

    useEffect(() => {
        if (open) {
            setNotice(null);
            load();
        }
    }, [open, load]);

    useEffect(() => {
        if (!open) return;
        const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
        document.addEventListener("keydown", onKey);
        return () => document.removeEventListener("keydown", onKey);
    }, [open, onClose]);

    if (!open) return null;

    const run = async <T,>(action: () => Promise<{ data?: T; error?: string; code?: string }>, ok?: string) => {
        setBusy(true);
        setNotice(null);
        const res = await action();
        setBusy(false);
        lastErrorCode.current = res.error ? res.code : undefined;
        if (res.error) {
            setNotice({ kind: "error", text: String(res.error) });
            return null;
        }
        if (ok) setNotice({ kind: "ok", text: ok });
        return res;
    };

    const dirty = !!data?.has_uncommitted || hasUnsavedEdits;
    const current = data?.branches.find((b) => b.is_current);

    const commit = async () => {
        if (!workflowId || !message.trim()) return;
        if (hasUnsavedEdits && !(await onSaveFirst())) return;
        const res = await run(() => api.commitWorkflow(workflowId, message.trim()), "Версия зафиксирована");
        if (res) {
            setMessage("");
            await load();
            onHistoryChanged();
        }
    };

    const discard = async () => {
        if (!workflowId) return;
        if (!window.confirm("Отменить все изменения с последней зафиксированной версии? Это нельзя вернуть.")) return;
        const res = await run(() => api.discardChanges(workflowId));
        if (res?.data) {
            onWorkflowChanged(res.data as Workflow);
            await load();
            onHistoryChanged();
        }
    };

    const goTo = async (c: Commit) => {
        if (!workflowId) return;
        let res = await run(() => api.checkoutVersion(workflowId, c.id, false));
        if (!res && lastErrorCode.current === "uncommitted_changes") {
            // сервер отказал из-за незафиксированных правок: спрашиваем один раз и повторяем
            if (!window.confirm("В рабочей копии есть незафиксированные изменения, они будут потеряны. Перейти к версии?")) return;
            res = await run(() => api.checkoutVersion(workflowId, c.id, true), `Открыта версия №${c.number}`);
        } else if (res) {
            setNotice({ kind: "ok", text: `Открыта версия №${c.number}` });
        }
        if (res?.data) {
            onWorkflowChanged(res.data as Workflow);
            await load();
            onHistoryChanged();
        }
    };

    const makeLive = async (c: Commit) => {
        if (!workflowId) return;
        if (!window.confirm(`Сделать версию №${c.number} боевой? Telegram, webhook и расписание начнут работать по ней, и сценарий будет включён.`)) return;
        const res = await run(() => api.publishWorkflow(workflowId, c.id), `Боевая версия: №${c.number}`);
        if (res) {
            await load();
            onHistoryChanged();
        }
    };

    const createBranch = async () => {
        if (!workflowId || !newBranch?.name.trim()) return;
        if (hasUnsavedEdits && !newBranch.from && !(await onSaveFirst())) return;
        const res = await run(() => api.createBranch(workflowId, newBranch.name.trim(), newBranch.from), `Ветка «${newBranch.name.trim()}» создана`);
        if (res?.data) {
            setNewBranch(null);
            onWorkflowChanged(res.data as Workflow);
            await load();
            onHistoryChanged();
        }
    };

    const switchTo = async (branchId: string) => {
        if (!workflowId || branchId === current?.id) return;
        if (hasUnsavedEdits && !(await onSaveFirst())) return;
        const res = await run(() => api.switchBranch(workflowId, branchId));
        if (res?.data) {
            onWorkflowChanged(res.data as Workflow);
            await load();
            onHistoryChanged();
        }
    };

    const removeBranch = async () => {
        if (!workflowId || !data) return;
        const others = data.branches.filter((b) => !b.is_current && b.name !== "main");
        const name = window.prompt(`Какую ветку удалить? Коммиты останутся в истории.\n${others.map((b) => b.name).join(", ") || "нет подходящих веток"}`);
        const target = others.find((b) => b.name === (name || "").trim());
        if (!target) return;
        const res = await run(() => api.deleteBranch(workflowId, target.id), `Ветка «${target.name}» удалена`);
        if (res) await load();
    };

    return (
        <aside role="dialog" aria-label="История и ветки" className="fixed inset-y-0 right-0 z-40 flex w-full max-w-md flex-col border-l border-gray-200 bg-white shadow-xl">
            <div className="flex items-center justify-between border-b px-4 py-3">
                <div className="flex items-center gap-2 text-sm font-semibold text-gray-800">
                    <GitBranch className="h-4 w-4 text-indigo-600" /> История и ветки
                </div>
                <button type="button" onClick={onClose} aria-label="Закрыть" className="rounded p-1 text-gray-500 hover:bg-gray-100">
                    <X className="h-4 w-4" />
                </button>
            </div>

            {!workflowId ? (
                <p className="p-4 text-sm text-gray-500">Сначала сохраните сценарий: история начнётся с первой фиксации.</p>
            ) : (
                <>
                    {/* ветка */}
                    <div className="space-y-2 border-b px-4 py-3">
                        <div className="flex items-center gap-2">
                            <select
                                aria-label="Ветка"
                                value={current?.id ?? ""}
                                onChange={(e) => switchTo(e.target.value)}
                                disabled={busy || !data}
                                className="min-w-0 flex-1 rounded-lg border border-gray-300 bg-white px-2 py-1.5 text-sm"
                            >
                                {data?.branches.map((b) => (
                                    <option key={b.id} value={b.id}>
                                        {b.name}
                                    </option>
                                ))}
                            </select>
                            <button type="button" onClick={() => setNewBranch({ name: "" })} title="Новая ветка из текущего состояния"
                                className="flex items-center gap-1 rounded-lg border border-gray-300 px-2.5 py-1.5 text-xs font-medium text-gray-700 hover:bg-gray-50">
                                <Plus className="h-3.5 w-3.5" /> Ветка
                            </button>
                            {(data?.branches.length ?? 0) > 1 && (
                                <button type="button" onClick={removeBranch} title="Удалить ветку" aria-label="Удалить ветку"
                                    className="rounded-lg border border-gray-300 p-1.5 text-gray-500 hover:bg-gray-50 hover:text-red-600">
                                    <Trash2 className="h-3.5 w-3.5" />
                                </button>
                            )}
                        </div>
                        {newBranch && (
                            <div className="flex items-center gap-2 rounded-lg bg-indigo-50 p-2">
                                <input
                                    autoFocus
                                    value={newBranch.name}
                                    onChange={(e) => setNewBranch({ ...newBranch, name: e.target.value })}
                                    onKeyDown={(e) => e.key === "Enter" && createBranch()}
                                    placeholder={newBranch.from ? "Название ветки от этой версии" : "Название новой ветки"}
                                    className="min-w-0 flex-1 rounded border border-indigo-200 bg-white px-2 py-1 text-sm"
                                />
                                <button type="button" onClick={createBranch} disabled={busy || !newBranch.name.trim()}
                                    className="rounded bg-indigo-600 px-2.5 py-1 text-xs font-medium text-white disabled:opacity-50">Создать</button>
                                <button type="button" onClick={() => setNewBranch(null)} aria-label="Отмена" className="text-gray-400 hover:text-gray-700"><X className="h-4 w-4" /></button>
                            </div>
                        )}
                        <p className="text-xs text-gray-500">У каждой ветки своя рабочая копия: переключение ничего не теряет.</p>
                    </div>

                    {/* зафиксировать */}
                    <div className="space-y-2 border-b px-4 py-3">
                        {dirty ? (
                            <>
                                <div className="flex items-center justify-between text-xs">
                                    <span className="font-medium text-amber-700">{hasUnsavedEdits ? "Есть несохранённые изменения" : "Есть незафиксированные изменения"}</span>
                                    {!hasUnsavedEdits && (
                                        <button type="button" onClick={discard} disabled={busy || !current?.head_version_id}
                                            className="flex items-center gap-1 text-gray-500 hover:text-red-600 disabled:opacity-40">
                                            <Undo2 className="h-3.5 w-3.5" /> Отменить
                                        </button>
                                    )}
                                </div>
                                <textarea
                                    value={message}
                                    onChange={(e) => setMessage(e.target.value)}
                                    onKeyDown={(e) => (e.ctrlKey || e.metaKey) && e.key === "Enter" && commit()}
                                    rows={2}
                                    maxLength={500}
                                    placeholder="Что изменилось? Например: добавил ответ клиентам"
                                    className="w-full resize-none rounded-lg border border-gray-300 px-2.5 py-1.5 text-sm"
                                />
                                <button type="button" onClick={commit} disabled={busy || !message.trim()}
                                    className="flex w-full items-center justify-center gap-2 rounded-lg bg-indigo-600 px-3 py-2 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50">
                                    {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <GitCommitHorizontal className="h-4 w-4" />}
                                    Зафиксировать
                                </button>
                            </>
                        ) : (
                            <p className="text-sm text-gray-500">Все изменения зафиксированы.</p>
                        )}
                    </div>

                    {notice && (
                        <p role="status" className={`border-b px-4 py-2 text-xs ${notice.kind === "error" ? "bg-red-50 text-red-700" : "bg-emerald-50 text-emerald-700"}`}>
                            {notice.text}
                        </p>
                    )}

                    {/* список коммитов */}
                    <ul className="min-h-0 flex-1 divide-y divide-gray-100 overflow-auto">
                        {!data && <li className="flex justify-center p-6"><Loader2 className="h-5 w-5 animate-spin text-gray-400" /></li>}
                        {data && data.commits.length === 0 && (
                            <li className="p-4 text-sm text-gray-500">В этой ветке пока нет зафиксированных версий.</li>
                        )}
                        {data?.commits.map((c) => (
                            <li key={c.id} className="px-4 py-3">
                                <div className="flex items-start justify-between gap-2">
                                    <p className="min-w-0 text-sm font-medium text-gray-800">{c.message || "Без описания"}</p>
                                    <span className="shrink-0 text-[11px] text-gray-400">№{c.number}</span>
                                </div>
                                <p className="mt-0.5 text-xs text-gray-500">
                                    {c.author?.name ?? "—"} · {timeAgo(c.created_at)}
                                </p>
                                <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                                    {c.is_head && <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-[10px] font-semibold text-indigo-700">последняя</span>}
                                    {c.is_live && <span className="flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-700"><Rocket className="h-3 w-3" /> боевая</span>}
                                    {c.branch_name && c.branch_name !== current?.name && <span className="rounded-full bg-gray-100 px-2 py-0.5 text-[10px] text-gray-600">{c.branch_name}</span>}
                                    <span className="flex-1" />
                                    <button type="button" onClick={() => goTo(c)} disabled={busy}
                                        className="flex items-center gap-1 text-xs text-indigo-700 hover:underline disabled:opacity-50"><RotateCcw className="h-3 w-3" /> Перейти</button>
                                    <button type="button" onClick={() => setNewBranch({ from: c.id, name: "" })} disabled={busy}
                                        className="flex items-center gap-1 text-xs text-gray-600 hover:underline disabled:opacity-50"><GitBranch className="h-3 w-3" /> Ветка</button>
                                    {canPublish && !c.is_live && (
                                        <button type="button" onClick={() => makeLive(c)} disabled={busy}
                                            className="flex items-center gap-1 text-xs text-emerald-700 hover:underline disabled:opacity-50"><Rocket className="h-3 w-3" /> Сделать боевой</button>
                                    )}
                                </div>
                            </li>
                        ))}
                    </ul>
                </>
            )}
        </aside>
    );
}
