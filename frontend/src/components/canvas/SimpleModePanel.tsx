import { useEffect, useState } from "react";
import { ListOrdered, Loader2, Plus, Trash2, ChevronUp, ChevronDown } from "lucide-react";
import { api } from "../../api/client";
import { useNavigate } from "react-router-dom";

type Step = {
    kind: string;
    type: string;
    config?: Record<string, any>;
    expression?: string;
    mapping?: unknown;
    then?: Step[];
    else?: Step[];
    id?: string;
};

type Props = {
    open: boolean;
    onClose: () => void;
    nodes?: any[];
    edges?: any[];
    workflowId?: number;
};

const TRIGGER_OPTS = [
    { value: "manual", label: "Ручной запуск" },
    { value: "webhook", label: "Webhook" },
    { value: "schedule", label: "Расписание" },
    { value: "telegram_trigger", label: "Telegram" },
    { value: "email_trigger", label: "Email" },
];

const ACTION_OPTS = [
    { value: "http", label: "HTTP" },
    { value: "print", label: "Показать" },
    { value: "set", label: "Переменные" },
    { value: "llm", label: "AI / LLM" },
    { value: "code", label: "Код" },
    { value: "email_send", label: "Письмо" },
    { value: "telegram_send", label: "Telegram send" },
    { value: "text_transform", label: "Текст" },
    { value: "wait", label: "Ожидание" },
    { value: "condition", label: "Условие" },
];

function emptyTrigger(): Step {
    return { kind: "trigger", type: "manual", config: {} };
}

function emptyAction(type = "print"): Step {
    if (type === "condition") {
        return { kind: "condition", type: "condition", expression: "True", config: {}, then: [], else: [] };
    }
    return { kind: "action", type, config: type === "print" ? { value: "{input}" } : {} };
}

/** Simple Mode wizard: form steps → same nodes/edges as Visual. */
export default function SimpleModePanel({ open, onClose, nodes = [], edges = [], workflowId }: Props) {
    const navigate = useNavigate();
    const [tab, setTab] = useState<"wizard" | "json">("wizard");
    const [steps, setSteps] = useState<Step[]>([emptyTrigger(), emptyAction("print")]);
    const [stepsJson, setStepsJson] = useState("");
    const [busy, setBusy] = useState(false);
    const [msg, setMsg] = useState<string | null>(null);
    const [name, setName] = useState("Simple workflow");

    useEffect(() => {
        if (!open) return;
        setStepsJson(JSON.stringify(steps, null, 2));
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [open]);

    if (!open) return null;

    const syncJsonFromSteps = (next: Step[]) => {
        setSteps(next);
        setStepsJson(JSON.stringify(next, null, 2));
    };

    const syncStepsFromJson = () => {
        try {
            const parsed = JSON.parse(stepsJson);
            if (!Array.isArray(parsed)) throw new Error("steps must be array");
            setSteps(parsed);
            setMsg("JSON применён к wizard");
        } catch (e: any) {
            setMsg(e?.message || "Некорректный JSON");
        }
    };

    const updateStep = (i: number, patch: Partial<Step>) => {
        const next = steps.map((s, idx) => {
            if (idx !== i) return s;
            const merged = { ...s, ...patch };
            if (patch.type === "condition" || patch.kind === "condition") {
                merged.kind = "condition";
                merged.type = "condition";
                merged.expression = merged.expression || "True";
            } else if (patch.type && patch.type !== "condition" && merged.kind === "condition") {
                merged.kind = "action";
            }
            return merged;
        });
        syncJsonFromSteps(next);
    };

    const move = (i: number, dir: -1 | 1) => {
        const j = i + dir;
        if (j < 0 || j >= steps.length) return;
        const next = [...steps];
        [next[i], next[j]] = [next[j], next[i]];
        syncJsonFromSteps(next);
    };

    const remove = (i: number) => {
        if (steps.length <= 1) return;
        syncJsonFromSteps(steps.filter((_, idx) => idx !== i));
    };

    const loadFromGraph = async () => {
        setBusy(true);
        setMsg(null);
        try {
            let list: Step[] = [];
            if (workflowId) {
                const { data, error } = await api.getWorkflowSimple(workflowId);
                if (error) throw new Error(String(error));
                list = (data?.steps || []) as Step[];
            } else {
                const { data, error } = await api.simpleFromGraph(nodes, edges);
                if (error) throw new Error(String(error));
                list = (data?.steps || []) as Step[];
            }
            if (!list.length) list = [emptyTrigger()];
            syncJsonFromSteps(list);
            setMsg("Шаги загружены из графа");
            setTab("wizard");
        } catch (e: any) {
            setMsg(e?.message || "Ошибка");
        } finally {
            setBusy(false);
        }
    };

    const compile = async (save: boolean) => {
        setBusy(true);
        setMsg(null);
        try {
            let payload: Step[] = steps;
            if (tab === "json") payload = JSON.parse(stepsJson);
            const { data, error } = await api.compileSimple({
                steps: payload,
                name: name || "Simple workflow",
                save,
            });
            if (error) throw new Error(String(error));
            if (save && data?.workflow_id) {
                setMsg(`Сохранён draft #${data.workflow_id}`);
                navigate(`/workflow/${data.workflow_id}`);
                onClose();
            } else {
                setMsg(
                    `Скомпилировано: ${data?.nodes?.length || 0} nodes, ${data?.edges?.length || 0} edges, valid=${data?.validation?.valid}`
                );
            }
        } catch (e: any) {
            setMsg(e?.message || "Ошибка compile");
        } finally {
            setBusy(false);
        }
    };

    return (
        <div className="fixed inset-y-0 right-0 z-40 flex w-full max-w-lg flex-col border-l border-gray-200 bg-white shadow-xl">
            <div className="flex items-center justify-between border-b px-4 py-3">
                <div className="flex items-center gap-2 text-sm font-semibold text-gray-800">
                    <ListOrdered className="h-4 w-4 text-indigo-600" />
                    Simple Mode
                </div>
                <button type="button" onClick={onClose} className="text-sm text-gray-500 hover:text-gray-800">
                    Закрыть
                </button>
            </div>
            <p className="border-b px-4 py-2 text-[11px] text-gray-500">
                Линейные шаги → тот же граф, что Visual/Developer. Отдельной runtime-модели нет.
            </p>
            <div className="flex gap-1 border-b px-4 pt-2">
                {(["wizard", "json"] as const).map((t) => (
                    <button
                        key={t}
                        type="button"
                        onClick={() => {
                            if (t === "json") setStepsJson(JSON.stringify(steps, null, 2));
                            if (t === "wizard") syncStepsFromJson();
                            setTab(t);
                        }}
                        className={`rounded-t-lg px-3 py-1.5 text-xs font-medium ${
                            tab === t ? "bg-indigo-50 text-indigo-700" : "text-gray-500 hover:text-gray-700"
                        }`}
                    >
                        {t === "wizard" ? "Wizard" : "JSON"}
                    </button>
                ))}
            </div>
            <div className="flex flex-wrap gap-2 border-b px-4 py-2">
                <input
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="Название"
                    className="min-w-[120px] flex-1 rounded-lg border border-gray-300 px-2 py-1 text-xs"
                />
                <button type="button" disabled={busy} onClick={loadFromGraph} className="rounded-lg bg-gray-100 px-2.5 py-1.5 text-xs font-medium text-gray-700 hover:bg-gray-200 disabled:opacity-50">
                    Из графа
                </button>
                <button type="button" disabled={busy} onClick={() => compile(false)} className="rounded-lg bg-indigo-50 px-2.5 py-1.5 text-xs font-medium text-indigo-700 hover:bg-indigo-100 disabled:opacity-50">
                    Compile
                </button>
                <button type="button" disabled={busy} onClick={() => compile(true)} className="flex items-center gap-1 rounded-lg bg-indigo-600 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50">
                    {busy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                    Save
                </button>
            </div>
            {msg && <p className="border-b bg-gray-50 px-4 py-2 text-xs text-gray-600">{msg}</p>}
            {tab === "json" ? (
                <div className="flex min-h-0 flex-1 flex-col">
                    <div className="flex gap-2 border-b px-4 py-2">
                        <button type="button" onClick={syncStepsFromJson} className="rounded-lg bg-gray-100 px-2 py-1 text-[11px] text-gray-700">
                            Применить JSON → wizard
                        </button>
                    </div>
                    <textarea value={stepsJson} onChange={(e) => setStepsJson(e.target.value)} spellCheck={false} className="min-h-0 flex-1 resize-none p-3 font-mono text-xs leading-relaxed text-gray-800 outline-none" />
                </div>
            ) : (
                <div className="min-h-0 flex-1 space-y-2 overflow-auto p-3">
                    {steps.map((step, i) => {
                        const isTrigger = step.kind === "trigger" || (i === 0 && TRIGGER_OPTS.some((o) => o.value === step.type));
                        const kind =
                            step.kind === "condition" || step.type === "condition"
                                ? "condition"
                                : isTrigger && i === 0
                                  ? "trigger"
                                  : "action";
                        return (
                            <div key={i} className="rounded-lg border border-gray-200 bg-gray-50 p-3">
                                <div className="mb-2 flex items-center justify-between gap-2">
                                    <span className="text-[11px] font-medium uppercase tracking-wide text-gray-400">
                                        {i + 1}. {kind}
                                    </span>
                                    <div className="flex items-center gap-0.5">
                                        <button type="button" onClick={() => move(i, -1)} className="rounded p-1 text-gray-400 hover:bg-white">
                                            <ChevronUp className="h-3.5 w-3.5" />
                                        </button>
                                        <button type="button" onClick={() => move(i, 1)} className="rounded p-1 text-gray-400 hover:bg-white">
                                            <ChevronDown className="h-3.5 w-3.5" />
                                        </button>
                                        <button type="button" onClick={() => remove(i)} className="rounded p-1 text-gray-400 hover:bg-red-50 hover:text-red-600">
                                            <Trash2 className="h-3.5 w-3.5" />
                                        </button>
                                    </div>
                                </div>
                                <select
                                    value={kind === "trigger" ? step.type : kind === "condition" ? "condition" : step.type}
                                    onChange={(e) => {
                                        const v = e.target.value;
                                        if (v === "condition") updateStep(i, { kind: "condition", type: "condition", expression: step.expression || "True" });
                                        else if (TRIGGER_OPTS.some((o) => o.value === v)) updateStep(i, { kind: "trigger", type: v, config: step.config || {} });
                                        else updateStep(i, { kind: "action", type: v, config: step.config || {} });
                                    }}
                                    className="mb-2 w-full rounded border border-gray-300 px-2 py-1.5 text-xs"
                                >
                                    <optgroup label="Запуск">
                                        {TRIGGER_OPTS.map((o) => (
                                            <option key={o.value} value={o.value}>{o.label}</option>
                                        ))}
                                    </optgroup>
                                    <optgroup label="Действия">
                                        {ACTION_OPTS.map((o) => (
                                            <option key={o.value} value={o.value}>{o.label}</option>
                                        ))}
                                    </optgroup>
                                </select>
                                {kind === "condition" && (
                                    <input value={step.expression || ""} onChange={(e) => updateStep(i, { expression: e.target.value })} placeholder="expression" className="mb-1 w-full rounded border border-gray-300 px-2 py-1 font-mono text-xs" />
                                )}
                                {step.type === "http" && (
                                    <div className="space-y-1">
                                        <input value={step.config?.url || ""} onChange={(e) => updateStep(i, { config: { ...step.config, url: e.target.value } })} placeholder="URL" className="w-full rounded border border-gray-300 px-2 py-1 text-xs" />
                                        <select value={step.config?.method || "GET"} onChange={(e) => updateStep(i, { config: { ...step.config, method: e.target.value } })} className="w-full rounded border border-gray-300 px-2 py-1 text-xs">
                                            <option>GET</option>
                                            <option>POST</option>
                                        </select>
                                    </div>
                                )}
                                {step.type === "print" && (
                                    <input value={step.config?.value || ""} onChange={(e) => updateStep(i, { config: { ...step.config, value: e.target.value } })} placeholder="{input}" className="w-full rounded border border-gray-300 px-2 py-1 text-xs" />
                                )}
                                {step.type === "wait" && (
                                    <input value={step.config?.seconds ?? ""} onChange={(e) => updateStep(i, { config: { ...step.config, seconds: e.target.value } })} placeholder="seconds" className="w-full rounded border border-gray-300 px-2 py-1 text-xs" />
                                )}
                                {step.type === "code" && (
                                    <textarea value={step.config?.code || ""} onChange={(e) => updateStep(i, { config: { ...step.config, code: e.target.value } })} rows={3} placeholder="return { ok: true }" className="w-full rounded border border-gray-300 px-2 py-1 font-mono text-xs" />
                                )}
                                {step.type === "set" && (
                                    <textarea value={step.config?.values || ""} onChange={(e) => updateStep(i, { config: { ...step.config, values: e.target.value } })} rows={2} placeholder={"a=1"} className="w-full rounded border border-gray-300 px-2 py-1 font-mono text-xs" />
                                )}
                            </div>
                        );
                    })}
                    <div className="flex flex-wrap gap-2 pt-1">
                        <button type="button" onClick={() => syncJsonFromSteps([...steps, emptyAction("print")])} className="flex items-center gap-1 rounded-lg bg-gray-100 px-2.5 py-1.5 text-xs font-medium text-gray-700 hover:bg-gray-200">
                            <Plus className="h-3.5 w-3.5" /> Действие
                        </button>
                        <button type="button" onClick={() => syncJsonFromSteps([...steps, emptyAction("condition")])} className="flex items-center gap-1 rounded-lg bg-gray-100 px-2.5 py-1.5 text-xs font-medium text-gray-700 hover:bg-gray-200">
                            <Plus className="h-3.5 w-3.5" /> Условие
                        </button>
                        <button type="button" onClick={() => syncJsonFromSteps([...steps, emptyAction("http")])} className="flex items-center gap-1 rounded-lg bg-gray-100 px-2.5 py-1.5 text-xs font-medium text-gray-700 hover:bg-gray-200">
                            <Plus className="h-3.5 w-3.5" /> HTTP
                        </button>
                    </div>
                </div>
            )}
        </div>
    );
}
