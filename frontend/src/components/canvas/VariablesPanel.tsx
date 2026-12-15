import { useEffect, useState } from "react";
import { Variable, Loader2, Plus, Trash2 } from "lucide-react";
import { api } from "../../api/client";

type Props = {
    open: boolean;
    onClose: () => void;
};

type VarItem = {
    id: string;
    key: string;
    value?: unknown;
    scope: string;
    is_secret?: boolean;
    description?: string;
};

/** Scoped variables Org/Workspace/Project — секреты не показываем в value. */
export default function VariablesPanel({ open, onClose }: Props) {
    const [items, setItems] = useState<VarItem[]>([]);
    const [orgId, setOrgId] = useState<string | null>(null);
    const [busy, setBusy] = useState(false);
    const [msg, setMsg] = useState<string | null>(null);
    const [key, setKey] = useState("");
    const [value, setValue] = useState("");
    const [scope, setScope] = useState("project");

    const load = async () => {
        setBusy(true);
        setMsg(null);
        const { data, error } = await api.listMyVariables();
        setBusy(false);
        if (error) {
            setMsg(String(error));
            return;
        }
        setOrgId(data?.organization_id || null);
        setItems(data?.items || []);
    };

    useEffect(() => {
        if (open) load();
    }, [open]);

    if (!open) return null;

    const add = async () => {
        if (!key.trim()) return;
        setBusy(true);
        let parsed: unknown = value;
        try {
            parsed = value.trim() ? JSON.parse(value) : value;
        } catch {
            parsed = value;
        }
        const { error } = await api.upsertMyVariable({
            key: key.trim(),
            value: parsed,
            scope,
        });
        setBusy(false);
        if (error) setMsg(String(error));
        else {
            setKey("");
            setValue("");
            await load();
        }
    };

    const remove = async (id: string) => {
        if (!orgId) return;
        setBusy(true);
        const { error } = await api.deleteVariable(id, orgId);
        setBusy(false);
        if (error) setMsg(String(error));
        else await load();
    };

    return (
        <div className="fixed inset-y-0 right-0 z-40 flex w-full max-w-md flex-col border-l border-gray-200 bg-white shadow-xl">
            <div className="flex items-center justify-between border-b px-4 py-3">
                <div className="flex items-center gap-2 text-sm font-semibold text-gray-800">
                    <Variable className="h-4 w-4 text-teal-600" />
                    Переменные
                </div>
                <button type="button" onClick={onClose} className="text-sm text-gray-500 hover:text-gray-800">
                    Закрыть
                </button>
            </div>
            <p className="border-b px-4 py-2 text-[11px] text-gray-500">
                Scope: organization → workspace → project. В сценарии: {"{vars.key}"} / {"{var_key}"}. Секреты в граф не попадают.
            </p>
            <div className="space-y-2 border-b px-4 py-3">
                <input
                    value={key}
                    onChange={(e) => setKey(e.target.value)}
                    placeholder="key"
                    className="w-full rounded-lg border border-gray-300 px-2 py-1.5 text-xs"
                />
                <textarea
                    value={value}
                    onChange={(e) => setValue(e.target.value)}
                    placeholder='value (строка или JSON)'
                    rows={2}
                    className="w-full rounded-lg border border-gray-300 px-2 py-1.5 font-mono text-xs"
                />
                <div className="flex gap-2">
                    <select
                        value={scope}
                        onChange={(e) => setScope(e.target.value)}
                        className="rounded-lg border border-gray-300 px-2 py-1.5 text-xs"
                    >
                        <option value="project">project</option>
                        <option value="workspace">workspace</option>
                        <option value="organization">organization</option>
                    </select>
                    <button
                        type="button"
                        disabled={busy || !key.trim()}
                        onClick={add}
                        className="flex items-center gap-1 rounded-lg bg-teal-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-teal-700 disabled:opacity-50"
                    >
                        {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />}
                        Сохранить
                    </button>
                </div>
            </div>
            {msg && <p className="border-b bg-gray-50 px-4 py-2 text-xs text-gray-600">{msg}</p>}
            <div className="min-h-0 flex-1 space-y-2 overflow-auto p-3">
                {items.length === 0 && <p className="text-xs text-gray-400">Пока нет переменных.</p>}
                {items.map((v) => (
                    <div key={v.id} className="flex items-start justify-between gap-2 rounded-lg border border-gray-200 p-3">
                        <div className="min-w-0">
                            <p className="truncate text-sm font-medium text-gray-800">
                                {v.key}{" "}
                                <span className="text-[10px] font-normal uppercase text-gray-400">{v.scope}</span>
                            </p>
                            <p className="truncate font-mono text-[11px] text-gray-500">
                                {v.is_secret ? "••••••" : typeof v.value === "string" ? v.value : JSON.stringify(v.value)}
                            </p>
                        </div>
                        <button
                            type="button"
                            onClick={() => remove(v.id)}
                            className="rounded p-1 text-gray-400 hover:bg-red-50 hover:text-red-600"
                        >
                            <Trash2 className="h-3.5 w-3.5" />
                        </button>
                    </div>
                ))}
            </div>
        </div>
    );
}
