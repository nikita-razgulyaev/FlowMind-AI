import { useEffect, useState } from "react";
import { GitBranch, Loader2, Upload, RotateCcw } from "lucide-react";
import { api } from "../../api/client";

type Props = {
    workflowId?: number;
    open: boolean;
    onClose: () => void;
    onRestored?: () => void;
};

type Ver = {
    id: string;
    version_number: number;
    status: string;
    schema_version?: string;
    plan_hash?: string;
    published_at?: string;
    created_at?: string;
    is_active_published?: boolean;
    is_current_draft?: boolean;
};

/** Панель версий: publish draft, restore version as new draft. */
export default function VersionsPanel({ workflowId, open, onClose, onRestored }: Props) {
    const [items, setItems] = useState<Ver[]>([]);
    const [busy, setBusy] = useState(false);
    const [msg, setMsg] = useState<string | null>(null);

    const load = async () => {
        if (!workflowId) return;
        const { data, error } = await api.listWorkflowVersions(workflowId);
        if (error) setMsg(String(error));
        else setItems((data?.versions || []) as Ver[]);
    };

    useEffect(() => {
        if (open && workflowId) load();
    }, [open, workflowId]);

    if (!open) return null;

    const publish = async () => {
        if (!workflowId) return;
        setBusy(true);
        setMsg(null);
        const { error } = await api.publishWorkflow(workflowId);
        setBusy(false);
        if (error) setMsg(typeof error === "object" ? JSON.stringify(error) : String(error));
        else {
            setMsg("Опубликовано");
            await load();
        }
    };

    const restore = async (versionId: string) => {
        if (!workflowId) return;
        if (!window.confirm("Создать новый draft из этой версии? Текущий draft будет заменён указателем.")) return;
        setBusy(true);
        setMsg(null);
        const { error } = await api.restoreWorkflowVersion(workflowId, versionId);
        setBusy(false);
        if (error) setMsg(String(error));
        else {
            setMsg("Draft восстановлен из версии");
            await load();
            onRestored?.();
        }
    };

    return (
        <div className="fixed inset-y-0 right-0 z-40 flex w-full max-w-md flex-col border-l border-gray-200 bg-white shadow-xl">
            <div className="flex items-center justify-between border-b px-4 py-3">
                <div className="flex items-center gap-2 text-sm font-semibold text-gray-800">
                    <GitBranch className="h-4 w-4 text-slate-600" />
                    Версии
                </div>
                <button type="button" onClick={onClose} className="text-sm text-gray-500 hover:text-gray-800">
                    Закрыть
                </button>
            </div>
            <div className="flex gap-2 border-b px-4 py-2">
                <button
                    type="button"
                    disabled={!workflowId || busy}
                    onClick={publish}
                    className="flex items-center gap-1 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-700 disabled:opacity-50"
                >
                    {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Upload className="h-3.5 w-3.5" />}
                    Publish draft
                </button>
            </div>
            {msg && <p className="border-b bg-gray-50 px-4 py-2 text-xs text-gray-600 break-all">{msg}</p>}
            <div className="min-h-0 flex-1 space-y-2 overflow-auto p-3">
                {!workflowId && <p className="text-xs text-gray-400">Сохраните сценарий.</p>}
                {items.map((v) => (
                    <div key={v.id} className="rounded-lg border border-gray-200 p-3">
                        <div className="flex items-start justify-between gap-2">
                            <div>
                                <p className="text-sm font-medium text-gray-800">
                                    v{v.version_number}{" "}
                                    <span className="text-[11px] font-normal text-gray-400">{v.status}</span>
                                </p>
                                <p className="text-[11px] text-gray-400">
                                    schema {v.schema_version || "—"}
                                    {v.is_active_published ? " · published" : ""}
                                    {v.is_current_draft ? " · draft" : ""}
                                </p>
                                {v.plan_hash && (
                                    <p className="truncate font-mono text-[10px] text-gray-300">{v.plan_hash}</p>
                                )}
                            </div>
                            <button
                                type="button"
                                disabled={busy}
                                onClick={() => restore(v.id)}
                                className="flex items-center gap-1 rounded-md bg-slate-50 px-2 py-1 text-[11px] text-slate-700 hover:bg-slate-100"
                                title="Восстановить как новый draft"
                            >
                                <RotateCcw className="h-3 w-3" /> Restore
                            </button>
                        </div>
                    </div>
                ))}
                {workflowId && items.length === 0 && (
                    <p className="text-xs text-gray-400">Версий пока нет — сохраните и опубликуйте.</p>
                )}
            </div>
        </div>
    );
}
