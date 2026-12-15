import { createContext, useContext, useEffect } from "react";
import { Handle, Position, useUpdateNodeInternals, type NodeProps } from "@xyflow/react";
import { NODE_INFO } from "../../utils/glossary";
import { humanizeText } from "../../utils/stepData";
import { StepIssuesContext, StepNamesContext } from "./StepContexts";
import {
    Play,
    Clock,
    Sparkles,
    Globe,
    GitBranch,
    Terminal,
    Bot,
    Send,
    Table,
    CalendarPlus,
    MessageCircle,
    Webhook,
    Split,
    Variable,
    FileText,
    Mail,
    MailPlus,
    ScanText,
    Tags,
    TextQuote,
    Code2,
    Repeat,
    Merge,
    Timer,
    Boxes,
    Plug,
    AlertTriangle,
    Check,
    Loader2,
    X,
} from "lucide-react";

export type NodeRunStatus = "running" | "done" | "failed" | "skipped" | "stopped";
export interface NodeRunState {
    status: NodeRunStatus;
    ms: number | null;
}

/** Краткий статус выполнения нод по id; null — запуска нет. Передаётся контекстом, чтобы не попадать в сохраняемые данные нод. */
export const RunProgressContext = createContext<Record<string, NodeRunState> | null>(null);

/** Какие шаги сейчас выбраны другими участниками (живое редактирование): шаг → кто и каким цветом. */
export const RemoteSelectionContext = createContext<Record<string, { name: string; color: string }[]>>({});

function formatDuration(ms: number | null): string {
    if (ms === null) return "";
    return ms < 1000 ? `${ms} мс` : `${(ms / 1000).toFixed(1).replace(".", ",")} с`;
}

const RUN_BADGE: Record<NodeRunStatus, { ring: string; pill: string; label: string }> = {
    running: { ring: "!border-blue-500 ring-4 ring-blue-200 animate-pulse", pill: "bg-blue-600 text-white", label: "выполняется" },
    done: { ring: "!border-emerald-500", pill: "bg-emerald-600 text-white", label: "" },
    failed: { ring: "!border-red-500 ring-2 ring-red-200", pill: "bg-red-600 text-white", label: "ошибка" },
    skipped: { ring: "opacity-45", pill: "bg-gray-400 text-white", label: "пропущена" },
    stopped: { ring: "!border-amber-500", pill: "bg-amber-500 text-white", label: "остановлена" },
};

/** Префикс id source-handle ветки: `out-c:<метка>`; метка попадает в edge.condition. */
export const BRANCH_HANDLE_PREFIX = "out-c:";

export function parseCases(raw: unknown): string[] {
    return String(raw ?? "")
        .split(/[,\n]/)
        .map((c) => c.trim())
        .filter(Boolean);
}

/** Категории из строк «категория: слово, слово». */
export function parseKeywordCategories(raw: unknown): string[] {
    return String(raw ?? "")
        .split("\n")
        .map((line) => (line.includes(":") ? line.split(":")[0].trim() : ""))
        .filter(Boolean);
}

/** Выходные ветки ноды: Condition — true/false, Switch — cases + default. */
export function getBranches(type: string, config: Record<string, any>): string[] {
    if (type === "condition") return ["true", "false"];
    if (type === "switch" || type === "router") return [...parseCases(config.cases), "default"];
    if (type === "keyword_switch") return [...parseKeywordCategories(config.rules), String(config.default_label || "другое").trim()];
    return [];
}

/** Цвет ноды на мини-карте (в тон бейджу типа). */
export const MINIMAP_COLORS: Record<string, string> = {
    manual: "#10b981",
    telegram_trigger: "#06b6d4",
    webhook: "#ec4899",
    schedule: "#a855f7",
    email_trigger: "#0891b2",
    email_send: "#0284c7",
    text_transform: "#0d9488",
    http: "#f97316",
    telegram_send: "#0ea5e9",
    google_sheets_append: "#22c55e",
    google_calendar_create_event: "#ef4444",
    llm: "#3b82f6",
    agent: "#6366f1",
    condition: "#eab308",
    switch: "#f59e0b",
    keyword_switch: "#ea580c",
    text_assemble: "#84cc16",
    set: "#14b8a6",
    text_input: "#64748b",
    print: "#6b7280",
    code: "#8b5cf6",
    function: "#8b5cf6",
    loop: "#d946ef",
    iterator: "#d946ef",
    merge: "#06b6d4",
    join: "#06b6d4",
    wait: "#78716c",
    delay: "#78716c",
    router: "#f59e0b",
    subworkflow: "#6366f1",
    integration: "#0d9488",
};

export function branchColor(label: string): string {
    if (label === "true") return "#16a34a";
    if (label === "false") return "#dc2626";
    if (label === "default") return "#6b7280";
    return "#d97706";
}

export const NODE_META: Record<
    string,
    { label: string; icon: typeof Play; badge: string; ring: string }
> = {
    manual: {
        label: "Manual Trigger",
        icon: Play,
        badge: "bg-emerald-100 text-emerald-700",
        ring: "border-emerald-200",
    },
    telegram_trigger: {
        label: "Telegram Trigger",
        icon: MessageCircle,
        badge: "bg-cyan-100 text-cyan-700",
        ring: "border-cyan-200",
    },
    schedule: {
        label: "Schedule",
        icon: Clock,
        badge: "bg-purple-100 text-purple-700",
        ring: "border-purple-200",
    },
    llm: {
        label: "AI / LLM",
        icon: Sparkles,
        badge: "bg-blue-100 text-blue-700",
        ring: "border-blue-200",
    },
    http: {
        label: "HTTP Request",
        icon: Globe,
        badge: "bg-orange-100 text-orange-700",
        ring: "border-orange-200",
    },
    condition: {
        label: "Condition",
        icon: GitBranch,
        badge: "bg-yellow-100 text-yellow-700",
        ring: "border-yellow-200",
    },
    print: {
        label: "Print Output",
        icon: Terminal,
        badge: "bg-gray-100 text-gray-700",
        ring: "border-gray-200",
    },
    agent: {
        label: "Agent",
        icon: Bot,
        badge: "bg-indigo-100 text-indigo-700",
        ring: "border-indigo-200",
    },
    telegram_send: {
        label: "Telegram Send",
        icon: Send,
        badge: "bg-sky-100 text-sky-700",
        ring: "border-sky-200",
    },
    google_sheets_append: {
        label: "Google Sheets",
        icon: Table,
        badge: "bg-green-100 text-green-700",
        ring: "border-green-200",
    },
    webhook: {
        label: "Webhook",
        icon: Webhook,
        badge: "bg-pink-100 text-pink-700",
        ring: "border-pink-200",
    },
    switch: {
        label: "Switch",
        icon: Split,
        badge: "bg-amber-100 text-amber-700",
        ring: "border-amber-200",
    },
    text_input: {
        label: "Текст",
        icon: FileText,
        badge: "bg-slate-100 text-slate-700",
        ring: "border-slate-200",
    },
    set: {
        label: "Set",
        icon: Variable,
        badge: "bg-teal-100 text-teal-700",
        ring: "border-teal-200",
    },
    keyword_switch: {
        label: "По ключевым словам",
        icon: Tags,
        badge: "bg-orange-100 text-orange-700",
        ring: "border-orange-200",
    },
    text_assemble: {
        label: "Собрать текст",
        icon: TextQuote,
        badge: "bg-lime-100 text-lime-700",
        ring: "border-lime-200",
    },
    google_calendar_create_event: {
        label: "Google Calendar",
        icon: CalendarPlus,
        badge: "bg-red-100 text-red-700",
        ring: "border-red-200",
    },
    email_trigger: {
        label: "Новое письмо",
        icon: Mail,
        badge: "bg-sky-100 text-sky-700",
        ring: "border-sky-200",
    },
    email_send: {
        label: "Отправить письмо",
        icon: MailPlus,
        badge: "bg-blue-100 text-blue-700",
        ring: "border-blue-200",
    },
    text_transform: {
        label: "Обработка текста",
        icon: ScanText,
        badge: "bg-teal-100 text-teal-700",
        ring: "border-teal-200",
    },
    code: {
        label: "Код (JS/TS)",
        icon: Code2,
        badge: "bg-violet-100 text-violet-700",
        ring: "border-violet-200",
    },
    function: {
        label: "Код (JS/TS)",
        icon: Code2,
        badge: "bg-violet-100 text-violet-700",
        ring: "border-violet-200",
    },
    loop: {
        label: "Цикл",
        icon: Repeat,
        badge: "bg-fuchsia-100 text-fuchsia-700",
        ring: "border-fuchsia-200",
    },
    iterator: {
        label: "Цикл",
        icon: Repeat,
        badge: "bg-fuchsia-100 text-fuchsia-700",
        ring: "border-fuchsia-200",
    },
    merge: {
        label: "Объединение",
        icon: Merge,
        badge: "bg-cyan-100 text-cyan-700",
        ring: "border-cyan-200",
    },
    join: {
        label: "Объединение",
        icon: Merge,
        badge: "bg-cyan-100 text-cyan-700",
        ring: "border-cyan-200",
    },
    wait: {
        label: "Ожидание",
        icon: Timer,
        badge: "bg-stone-100 text-stone-700",
        ring: "border-stone-200",
    },
    delay: {
        label: "Ожидание",
        icon: Timer,
        badge: "bg-stone-100 text-stone-700",
        ring: "border-stone-200",
    },
    router: {
        label: "Router",
        icon: Split,
        badge: "bg-amber-100 text-amber-700",
        ring: "border-amber-200",
    },
    subworkflow: {
        label: "Subworkflow",
        icon: Boxes,
        badge: "bg-indigo-100 text-indigo-700",
        ring: "border-indigo-200",
    },
    integration: {
        label: "Integration",
        icon: Plug,
        badge: "bg-teal-100 text-teal-700",
        ring: "border-teal-200",
    },
};

// Понятные русские названия берутся из единого словаря подсказок
for (const [type, info] of Object.entries(NODE_INFO)) {
    if (NODE_META[type]) NODE_META[type].label = info.label;
}

const OPERATION_LABELS: Record<string, string> = {
    extract_email: "найти email",
    extract_phone: "найти телефон",
    extract_order: "найти номер заказа",
    extract_date: "найти дату",
    extract_amount: "найти сумму",
    extract_url: "найти ссылку",
    extract_regex: "найти по шаблону",
    normalize: "привести к простому виду",
    clean_email: "очистить письмо",
    first_line: "первая строка",
    truncate: "обрезать текст",
    lower: "строчные буквы",
    upper: "ЗАГЛАВНЫЕ буквы",
    trim: "убрать лишние пробелы",
    replace: "заменить текст",
    capitalize: "первая буква заглавная",
    title_case: "слова с заглавной буквы",
    extract_number: "найти число",
    one_line: "склеить в одну строку",
    today: "сегодняшняя дата",
    now: "текущие дата и время",
};

export function preview(type: string, config: Record<string, any>): string {
    switch (type) {
        case "telegram_trigger":
            return config.connection_id ? "входящее сообщение бота" : "выберите бота";
        case "llm":
            return config.prompt || "Не заполнен запрос к нейросети";
        case "http":
            return (
                `${config.method || "GET"} ${config.url || ""}`.trim() ||
                "Не указан адрес"
            );
        case "condition":
            if (config.mode === "rules") {
                const rules = Array.isArray(config.rules) ? config.rules.length : 0;
                return rules ? `правил: ${rules} (${config.match === "any" ? "любое" : "все"})` : "добавьте правила";
            }
            return config.expression || "True";
        case "keyword_switch":
            return config.value || "{input}";
        case "text_assemble":
            return config.template || "Введите шаблон текста";
        case "text_input":
            return config.file_name || config.text || "Вставьте текст или загрузите файл";
        case "switch":
            return config.value || "{input}";
        case "set":
            return config.values || "имя=значение";
        case "email_trigger":
            return config.connection_id ? "входящее письмо" : "подключите почту";
        case "email_send":
            return config.to ? `→ ${config.to}` : "→ отправителю письма";
        case "text_transform":
            return OPERATION_LABELS[config.operation as string] || "выберите действие";
        case "schedule":
            return `каждые ${config.interval_minutes || 60} мин`;
        case "webhook":
            return "вызов по ссылке сценария";
        case "print":
            return config.value || "{last_result}";
        case "agent":
            return config.system_prompt || "Не заполнена инструкция";
        case "telegram_send":
            return config.chat_id ? `→ ${config.chat_id}` : "ответ в тот же чат";
        case "google_sheets_append":
            return config.spreadsheet_id
                ? `→ ${config.spreadsheet_id.slice(0, 20)}...`
                : "Не указана таблица";
        case "google_calendar_create_event":
            return config.summary || "Не заполнено название события";
        case "code":
        case "function": {
            const firstLine = String(config.code ?? config.source ?? "").split("\n").find((l) => l.trim()) ?? "";
            return firstLine ? `${config.language === "ts" ? "TS" : "JS"}: ${firstLine.trim()}` : "Напишите код шага";
        }
        case "loop":
        case "iterator": {
            const list = config.items ?? config.collection;
            if (list) return `по элементам: ${list}`;
            return config.count ? `повторить ${config.count} раз` : "укажите, что перебирать";
        }
        case "merge":
        case "join":
            return config.policy === "any" ? "ждёт первую готовую ветку" : "ждёт все ветки";
        case "wait":
        case "delay": {
            const sec = Number(config.seconds);
            if (!sec) return "укажите время ожидания";
            return sec >= 60 ? `ждать ${Math.round((sec / 60) * 10) / 10} мин` : `ждать ${sec} с`;
        }
        case "subworkflow":
            return config.workflow_id ? `сценарий №${config.workflow_id}` : "выберите вложенный сценарий";
        case "integration": {
            const slug = config.integration || config.slug;
            return slug ? `${slug}${config.action ? ` · ${config.action}` : ""}` : "выберите расширение";
        }
        default:
            return "";
    }
}

export default function CanvasNode({ id, type, data, selected }: NodeProps) {
    const meta = NODE_META[type as string] ?? NODE_META.print;
    const Icon = meta.icon;
    const config = (data?.config as Record<string, any>) || {};
    const names = useContext(StepNamesContext);
    const issues = useContext(StepIssuesContext)[id] ?? [];
    const text = humanizeText(preview(type as string, config), names);
    const title = names[id] || meta.label;
    const worst = issues.some((i) => i.level === "error") ? "error" : issues.length ? "warning" : null;
    const isTrigger =
        type === "manual" || type === "schedule" || type === "telegram_trigger" || type === "webhook" || type === "email_trigger";
    const isAgent = type === "agent";
    const runState = useContext(RunProgressContext)?.[id];
    const badge = runState ? RUN_BADGE[runState.status] : null;
    const remote = useContext(RemoteSelectionContext)[id];
    const branches = getBranches(type as string, config);
    const updateNodeInternals = useUpdateNodeInternals();
    useEffect(() => {
        updateNodeInternals(id);
    }, [id, branches.join("|"), updateNodeInternals]);

    return (
        <div
            className={`relative w-64 rounded-xl border-2 bg-white shadow-sm transition-all ${
                selected ? "border-blue-400 shadow-md" : meta.ring
            } ${badge?.ring ?? ""}`}
            style={remote?.length ? { boxShadow: `0 0 0 3px ${remote[0].color}` } : undefined}
        >
            {remote?.length ? (
                <span
                    className="absolute -top-3 left-3 z-10 max-w-[10rem] truncate rounded-md px-1.5 py-0.5 text-[10px] font-medium text-white shadow"
                    style={{ background: remote[0].color }}
                    title={remote.map((r) => r.name).join(", ")}
                >
                    {remote.map((r) => r.name).join(", ")}
                </span>
            ) : null}
            {runState && (
                <span
                    className={`absolute -top-2.5 right-3 z-10 flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-medium shadow ${badge!.pill}`}
                >
                    {runState.status === "running" && <Loader2 className="w-3 h-3 animate-spin" />}
                    {runState.status === "done" && <Check className="w-3 h-3" />}
                    {runState.status === "failed" && <X className="w-3 h-3" />}
                    {badge!.label || formatDuration(runState.ms)}
                    {runState.status === "failed" && runState.ms !== null && ` · ${formatDuration(runState.ms)}`}
                </span>
            )}
            {!isTrigger && (
                <Handle
                    type="target"
                    position={Position.Left}
                    id="in"
                    className="!w-2.5 !h-2.5 !bg-gray-400"
                />
            )}

            <div className="flex items-center gap-2 px-3 py-2 border-b border-gray-100 min-w-0">
                <span
                    className={`w-7 h-7 shrink-0 rounded-lg flex items-center justify-center ${meta.badge}`}
                >
                    <Icon className="w-4 h-4" />
                </span>
                <span className="shrink-0 whitespace-nowrap text-sm font-semibold text-gray-800 max-w-[55%] truncate" title={title}>
                    {title}
                </span>
                {worst && (
                    <span
                        title={issues.map((i) => i.message).join("\n")}
                        className={`shrink-0 ${worst === "error" ? "text-red-500" : "text-amber-500"}`}
                    >
                        <AlertTriangle className="w-4 h-4" />
                    </span>
                )}
                <span
                    title={id}
                    className="ml-auto min-w-0 max-w-[40%] truncate text-[10px] font-mono text-gray-400 pr-0.5"
                >
                    {id}
                </span>
            </div>

            {text && (
                <div
                    className="px-3 py-2 text-xs text-gray-500 font-mono truncate"
                    title={text}
                >
                    {text}
                </div>
            )}

            {branches.length > 0 ? (
                <>
                    {/* скрытый handle: на нём держатся старые связи Condition без метки ветки */}
                    <Handle
                        type="source"
                        position={Position.Right}
                        id="out-next"
                        isConnectable={false}
                        className="!opacity-0 !pointer-events-none"
                    />
                    <div className="pb-1 border-t border-gray-100">
                        {branches.map((branch) => (
                            <div
                                key={branch}
                                className="relative h-6 pr-4 text-right text-[11px] font-medium leading-6"
                                style={{ color: branchColor(branch) }}
                            >
                                {branch}
                                <Handle
                                    type="source"
                                    position={Position.Right}
                                    id={`${BRANCH_HANDLE_PREFIX}${branch}`}
                                    style={{ background: branchColor(branch) }}
                                    className="!w-2.5 !h-2.5"
                                />
                            </div>
                        ))}
                    </div>
                </>
            ) : (
                <Handle
                    type="source"
                    position={Position.Right}
                    id="out-next"
                    style={isAgent ? { top: "38%" } : undefined}
                    className="!w-2.5 !h-2.5 !bg-blue-500"
                />
            )}

            {isAgent && (
                <Handle
                    type="source"
                    position={Position.Bottom}
                    id="out-tool"
                    className="!w-2.5 !h-2.5 !bg-indigo-500"
                />
            )}
            {isAgent && (
                <div className="absolute -bottom-5 left-0 right-0 text-center text-[10px] text-indigo-500 font-medium">
                    ↓ инструменты агента
                </div>
            )}
        </div>
    );
}
