import { useEffect, useMemo, useState } from "react";
import { X, Trash2 } from "lucide-react";
import type { WorkflowNode, WorkflowEdge, Connection } from "../../types/workflow";
import { api } from "../../api/client";
import { NODE_META } from "./CanvasNode";
import { useAuth } from "../../store/auth";
import ToolSettingsFields, { TOOL_PRESETS } from "./ToolSettings";
import { NODE_INFO } from "../../utils/glossary";
import { OPERATIONS, TEXT_OPERATIONS } from "../../utils/textOperations";
import { buildDataGroups, buildNames } from "../../utils/stepData";
import type { StepIssue } from "../../utils/validateWorkflow";
import { DataPickerContext, RefInput, RefSelect, RefTextarea } from "./RefFields";
import RulesEditor, { EMPTY_RULE } from "./RulesEditor";
import StepTester from "./StepTester";
import MappingEditor, { mappingRowsToPayload, type MappingRow } from "./MappingEditor";

const LLM_MODELS = {
    local: [
        { value: "qwen2.5", label: "Qwen 2.5 (Ollama)" },
        { value: "llama3.1", label: "Llama 3.1 (Ollama)" },
        { value: "mistral", label: "Mistral (Ollama)" },
    ],
};

const label = "block text-xs font-medium text-gray-500 mb-1";
const mono = "w-full px-3 py-2 border border-gray-300 rounded-lg text-sm font-mono focus:ring-2 focus:outline-hidden focus:ring-blue-500 focus:border-blue-500";
const input =
    "w-full px-3 py-2 border border-gray-300 rounded-lg text-sm font-mono focus:ring-2 focus:outline-hidden focus:ring-blue-500 focus:border-blue-500";

interface Props {
    node: WorkflowNode;
    workflowId?: number;
    onChange: (config: Record<string, any>) => void;
    onDelete: () => void;
    onClose: () => void;
    /** Все шаги и связи сценария: нужны, чтобы предлагать данные предыдущих шагов. */
    allNodes?: WorkflowNode[];
    edges?: WorkflowEdge[];
    /** Результаты шагов из последнего запуска: реальные примеры значений и данные для проверки шага. */
    lastOutputs?: Record<string, unknown>;
    lastInput?: string;
    issues?: StepIssue[];
}

interface PlatformModel {
    name: string;
    model: string;
    main: boolean;
}

/** Выбор модели: для встроенного AI — модели из секретов сервера (основная выбрана по умолчанию), для своего подключения — модели из него. */
function ModelPicker({
    cfg,
    set,
    aiConnections,
    platformModels,
}: {
    cfg: Record<string, any>;
    set: (patch: Record<string, any>) => void;
    aiConnections: Connection[];
    platformModels: PlatformModel[];
}) {
    const isLocal = cfg.mode === "local";
    const conn = isLocal ? undefined : aiConnections.find((c) => c.id === cfg.connection_id);
    const own = String(conn?.config?.models || "")
        .split(",")
        .map((m) => m.trim())
        .filter(Boolean);
    const main = platformModels.find((m) => m.main);

    let options: { value: string; label: string }[];
    let emptyHint: string | null = null;
    if (isLocal) {
        options = LLM_MODELS.local;
    } else if (conn) {
        if (own.length === 0) {
            options = [{ value: "", label: "Нет моделей" }];
            emptyHint = "В подключении не указаны модели. Добавьте их в разделе «Подключения».";
        } else {
            options = [{ value: "", label: "По умолчанию подключения" }, ...own.map((m) => ({ value: m, label: m }))];
        }
    } else if (platformModels.length === 0) {
        options = [{ value: "", label: "Нет моделей" }];
        emptyHint = "Встроенные модели не настроены на сервере (PLATFORM_LLM_PROVIDERS / ключи в .env).";
    } else {
        options = [
            { value: "", label: main ? `По умолчанию: ${main.model}` : "По умолчанию (модель сервиса)" },
            ...platformModels.map((m) => ({ value: m.model, label: `${m.model} — ${m.main ? "основная" : "запасная"}` })),
        ];
    }

    // Только встроенные модели (из .env / platform) и модели из подключений пользователя — без ручного ввода
    return (
        <div>
            <label className={label}>Модель</label>
            <select
                value={cfg.model ?? ""}
                onChange={(e) => set({ model: e.target.value })}
                className={input}
                disabled={!!emptyHint}
            >
                {options.map((o) => (
                    <option key={o.value || "default"} value={o.value}>
                        {o.label}
                    </option>
                ))}
            </select>
            {emptyHint && <p className="text-xs text-amber-600 mt-1">{emptyHint}</p>}
            {!isLocal && !conn && platformModels.length > 1 && (
                <p className="text-xs text-gray-400 mt-1">Если выбранная модель не ответит, сервис автоматически переключится на другую.</p>
            )}
        </div>
    );
}


function formatConnectionLabel(c: { name: string; account?: string; needs_reauth?: boolean }) {
    const name = (c.name || "").trim();
    const account = (c.account || "").trim();
    // Не дублируем email в скобках, если имя уже совпадает с аккаунтом
    const showAccount = account && account.toLowerCase() !== name.toLowerCase();
    let label = name || account || "Без названия";
    if (showAccount) label += ` (${account})`;
    if (c.needs_reauth) label += " — нужен повторный вход";
    return label;
}

function ConnectHint({ what }: { what: string }) {
    return (
        <p className="text-xs text-amber-600 mt-1">
            Нет подключений: {what}.{" "}
            <a href="/connections" target="_blank" rel="noreferrer" className="underline hover:text-amber-700">
                Добавить подключение
            </a>{" "}
            (откроется в новой вкладке), затем вернитесь и выберите его в списке.
        </p>
    );
}

function TestInputField({
    cfg,
    set,
    hint,
}: {
    cfg: Record<string, any>;
    set: (patch: Record<string, any>) => void;
    hint?: string;
}) {
    return (
        <div data-tour="test-input">
            <label className={label}>Тестовое сообщение для кнопки «Запустить» (подставится в {"{input}"})</label>
            <textarea
                value={cfg.test_input || ""}
                onChange={(e) => set({ test_input: e.target.value })}
                rows={4}
                placeholder={hint || "Текст, который подставится вместо сообщения клиента при проверке"}
                className={input}
            />
        </div>
    );
}

const TEXT_FILE_ACCEPT =
    ".txt,.md,.markdown,.csv,.tsv,.json,.jsonl,.log,.xml,.html,.htm,.yaml,.yml,.ini,.toml,.srt,.vtt,.rtf,.tex,text/*";
const MAX_TEXT_FILE_BYTES = 500_000;

function TextInputFields({
    cfg,
    set,
}: {
    cfg: Record<string, any>;
    set: (patch: Record<string, any>) => void;
}) {
    const [error, setError] = useState("");

    const handleFile = async (file?: File) => {
        if (!file) return;
        if (file.size > MAX_TEXT_FILE_BYTES) {
            setError("Файл больше 500 КБ");
            return;
        }
        setError("");
        set({ text: await file.text(), file_name: file.name });
    };

    return (
        <>
            <div>
                <label className={label}>Текст (в других шагах доступен как {"{имя_шага}"})</label>
                <textarea
                    value={cfg.text || ""}
                    onChange={(e) => set({ text: e.target.value, file_name: "" })}
                    rows={8}
                    placeholder="Вставьте текст..."
                    className={input}
                />
                <p className="text-xs text-gray-400 mt-1">
                    {(cfg.text || "").length} символов
                    {cfg.file_name ? ` · из файла ${cfg.file_name}` : ""}
                </p>
            </div>
            <div>
                <label className={label}>Или загрузите текстовый файл</label>
                <input
                    type="file"
                    accept={TEXT_FILE_ACCEPT}
                    onChange={(e) => {
                        handleFile(e.target.files?.[0]);
                        e.target.value = "";
                    }}
                    className="block w-full text-xs text-gray-500 file:mr-3 file:rounded-lg file:border-0 file:bg-blue-50 file:px-3 file:py-2 file:text-xs file:font-medium file:text-blue-700 hover:file:bg-blue-100"
                />
                <p className="text-xs text-gray-400 mt-1">
                    txt, md, csv, json, log, xml, html, yaml, srt и другие текстовые форматы, до 500 КБ. Файл заменяет текст выше.
                </p>
                {error && <p className="text-xs text-red-500 mt-1">{error}</p>}
            </div>
        </>
    );
}

function WebhookUrl({ workflowId }: { workflowId?: number }) {
    const [url, setUrl] = useState("");
    useEffect(() => {
        if (!workflowId) return;
        api.getWebhookUrl(workflowId).then(({ data }) => data && setUrl(data.url));
    }, [workflowId]);
    if (!workflowId) {
        return <p className="text-xs text-amber-600">Сохраните сценарий — появится ссылка для вызова (webhook).</p>;
    }
    return (
        <div>
            <label className={label}>Ссылка для вызова (GET или POST). Сценарий должен быть включён</label>
            <input readOnly value={url} onFocus={(e) => e.target.select()} className={input} />
            <p className="text-xs text-gray-400 mt-1">
                Тело запроса: {"{input}"} — текст, {"{webhook.body.поле}"} — поле JSON, {"{webhook.query.параметр}"} — query-параметр.
            </p>
        </div>
    );
}

export default function NodeConfigPanel({
    node,
    workflowId,
    onChange,
    onDelete,
    onClose,
    allNodes = [],
    edges = [],
    lastOutputs = {},
    lastInput = "",
    issues = [],
}: Props) {
    const meta = NODE_META[node.type] ?? NODE_META.print;
    const cfg = node.config || {};
    const mappingSuggestions = useMemo(() => {
        try {
            const nm = buildNames(allNodes as any);
            const tokens = new Set<string>(["{input}", "{last_result}", "{vars}", "{item}", "{index}"]);
            for (const id of Object.keys(nm)) {
                if (id === node.id) continue;
                tokens.add(`{${id}}`);
                tokens.add(`{${id}.json}`);
            }
            return Array.from(tokens);
        } catch {
            return ["{input}"];
        }
    }, [allNodes, node.id]);

    /** Paths from last run outputs — lightweight "schema" for mapping chips */
    const mappingSchemaPaths = useMemo(() => {
        const paths: string[] = ["{input}"];
        const walk = (prefix: string, val: unknown, depth: number) => {
            if (depth > 3 || val == null) return;
            if (Array.isArray(val)) {
                if (val.length) walk(`${prefix}[0]`, val[0], depth + 1);
                return;
            }
            if (typeof val === "object") {
                for (const [k, v] of Object.entries(val as Record<string, unknown>)) {
                    if (k.startsWith("_")) continue;
                    const p = prefix ? `${prefix}.${k}` : k;
                    paths.push(`{${p}}`);
                    walk(p, v, depth + 1);
                }
            }
        };
        try {
            for (const [nid, out] of Object.entries(lastOutputs || {})) {
                if (nid === node.id) continue;
                paths.push(`{${nid}}`);
                walk(nid, out, 0);
            }
        } catch {
            /* ignore */
        }
        return Array.from(new Set(paths)).slice(0, 60);
    }, [lastOutputs, node.id]);

    const set = (patch: Record<string, any>) => onChange({ ...cfg, ...patch });
    const linkedAsTool = edges.some((e: any) => e.type === "tool" && e.to_node === node.id);

    const names = useMemo(() => buildNames(allNodes), [allNodes]);
    const dataGroups = useMemo(
        () => buildDataGroups(node.id, allNodes, edges, lastOutputs),
        [node.id, allNodes, edges, lastOutputs],
    );

    const [connections, setConnections] = useState<Connection[]>([]);
    const [marketPackages, setMarketPackages] = useState<any[]>([]);
    useEffect(() => {
        if (node.type !== "integration") return;
        api.listMarketplacePackages().then(({ data }) => {
            const items = data?.items || [];
            setMarketPackages(items);
            if (!cfg.integration && !cfg.slug && items.length === 1) {
                const p = items[0];
                const act = p.actions?.[0]?.key || "";
                set({ integration: p.slug, action: cfg.action || act });
            }
        });
    }, [node.type]);

    // В облачной версии локальные модели (Ollama) недоступны — режим только Cloud.
    const isCloudDeployment = useAuth((st) => st.config?.deployment_mode === "cloud");
    const modes = (isCloudDeployment ? ["cloud"] : ["local", "cloud"]) as ("local" | "cloud")[];
    // Режим шага: если он не задан или недопустим на этом сервере (например, Local в облачной версии), берём режим сервера по умолчанию
    const serverDefaultMode = useAuth((st) => st.config?.default_llm_mode);
    const llmMode: "local" | "cloud" = modes.includes(cfg.mode)
        ? cfg.mode
        : serverDefaultMode && modes.includes(serverDefaultMode)
          ? serverDefaultMode
          : modes[modes.length - 1];
    const cfgForModels = { ...cfg, mode: llmMode };
    const isAiNode = node.type === "llm" || node.type === "agent";
    useEffect(() => {
        // Исправляем сам шаг, иначе при запуске он пойдёт в недоступный режим
        if (isAiNode && cfg.mode !== llmMode) set({ mode: llmMode, model: llmMode === "cloud" ? "" : cfg.model ?? LLM_MODELS.local[0].value });
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [node.id, cfg.mode, llmMode, isAiNode]);

    useEffect(() => {
        api.getConnections().then(({ data }) => {
            if (data) setConnections(data);
        });
    }, []);

    const aiConnections = connections.filter((c) => c.category === "ai_api");
    const [platformModels, setPlatformModels] = useState<PlatformModel[]>([]);
    useEffect(() => {
        api.getAiModels().then(({ data }) => data && setPlatformModels(data.models));
    }, []);
    const openaiConnections = aiConnections.filter(
        (c) => c.provider === "openai_compatible" || c.provider === "huggingface",
    );
    const telegramConnections = connections.filter(
        (c) => c.category === "tool" && c.provider === "telegram_bot",
    );
    const sheetsConnections = connections.filter(
        (c) => c.category === "tool" && (c.provider === "google_sheets" || c.provider === "yandex_sheets"),
    );
    const MAIL_PROVIDERS = ["email", "google_gmail", "yandex_mail", "mailru_mail"];
    const emailConnections = connections.filter((c) => c.category === "tool" && MAIL_PROVIDERS.includes(c.provider));
    const calendarConnections = connections.filter(
        (c) => c.category === "tool" && (c.provider === "google_calendar" || c.provider === "yandex_calendar"),
    );
    const selectedCalendar = calendarConnections.find((c) => c.id === cfg.connection_id);
    const isYandexCalendar = selectedCalendar?.provider === "yandex_calendar";

    return (
        <DataPickerContext.Provider value={{ groups: dataGroups, names }}>
        <div className="w-96 shrink-0 bg-white border-l border-gray-200 h-full overflow-y-auto">
            <div className="flex items-center gap-2 px-4 py-3 border-b border-gray-100 sticky top-0 z-10 bg-white">
                <span
                    className={`text-xs px-2 py-0.5 rounded-full font-medium ${meta.badge}`}
                >
                    {meta.label}
                </span>
                <span className="text-xs font-mono text-gray-400">
                    {node.id}
                </span>
                <div className="ml-auto flex items-center gap-1">
                    <button
                        onClick={onDelete}
                        className="p-1.5 text-red-400 hover:text-red-600 hover:bg-red-50 rounded"
                    >
                        <Trash2 className="w-4 h-4" />
                    </button>
                    <button
                        onClick={onClose}
                        className="p-1.5 text-gray-400 hover:text-gray-600 hover:bg-gray-50 rounded"
                    >
                        <X className="w-4 h-4" />
                    </button>
                </div>
            </div>

            {NODE_INFO[node.type] && (
                <p className="px-4 pt-3 text-xs leading-snug text-gray-500">{NODE_INFO[node.type].hint}</p>
            )}

            {issues.length > 0 && (
                <ul className="mx-4 mt-3 space-y-1 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2">
                    {issues.map((issue, i) => (
                        <li key={i} className={`text-xs leading-snug ${issue.level === "error" ? "text-red-700" : "text-amber-800"}`}>
                            ⚠ {issue.message}
                        </li>
                    ))}
                </ul>
            )}


            <div className="p-4 space-y-4">
                {node.type === "llm" && (
                    <>
                        <div className="flex gap-2">
                            {modes.map((m) => (
                                <button
                                    key={m}
                                    onClick={() =>
                                        set({
                                            mode: m,
                                            model: m === "local" ? LLM_MODELS.local[0].value : "",
                                        })
                                    }
                                    className={`flex-1 py-1.5 rounded-lg text-xs font-medium ${
                                        llmMode === m
                                            ? "bg-blue-600 text-white"
                                            : "bg-gray-100 text-gray-600"
                                    }`}
                                >
                                    {m === "local" ? "Local (Ollama)" : "Cloud"}
                                </button>
                            ))}
                        </div>

                        {llmMode === "cloud" && (
                            <div>
                                <label className={label}>
                                    Подключение нейросети (раздел «Подключения»)
                                </label>
                                <select
                                    value={cfg.connection_id ?? ""}
                                    onChange={(e) =>
                                        set({
                                            connection_id: e.target.value
                                                ? Number(e.target.value)
                                                : undefined,
                                        })
                                    }
                                    className={input}
                                >
                                    <option value="">
                                        — AI сервиса (по лимитам тарифа) —
                                    </option>
                                    {aiConnections.map((c) => (
                                        <option key={c.id} value={c.id}>
                                            {c.name} ({c.provider})
                                        </option>
                                    ))}
                                </select>
                            </div>
                        )}

                        <ModelPicker cfg={cfgForModels} set={set} aiConnections={aiConnections} platformModels={platformModels} />
                        <div>
                            <label className={label}>
                                Запрос к нейросети (промпт). В нём можно использовать {"{input}"} — сообщение клиента — и {"{имя_шага}"} — результат другого шага
                            </label>
                            <RefTextarea
                                value={cfg.prompt || ""}
                                onChange={(e) =>
                                    set({ prompt: e.target.value })
                                }
                                rows={4}
                                className={input}
                            />
                        </div>
                        <div>
                            <label className={label}>
                                Креативность ответа: {cfg.temperature ?? 0.7}
                            </label>
                            <input
                                type="range"
                                min={0}
                                max={2}
                                step={0.1}
                                value={cfg.temperature ?? 0.7}
                                onChange={(e) =>
                                    set({
                                        temperature: parseFloat(e.target.value),
                                    })
                                }
                                className="w-full"
                            />
                            <div className="flex justify-between text-[11px] text-gray-400">
                                <span>Точнее</span>
                                <span>Свободнее</span>
                            </div>
                            <p className="mt-1 text-[11px] leading-snug text-gray-400">Чем ниже значение, тем предсказуемее и ближе к заданию ответ; чем выше, тем разнообразнее и свободнее формулировки.</p>
                        </div>
                    </>
                )}

                {node.type === "http" && (
                    <>
                        <div>
                            <label className={label}>Method</label>
                            <select
                                value={cfg.method || "GET"}
                                onChange={(e) =>
                                    set({ method: e.target.value })
                                }
                                className={input}
                            >
                                <option>GET</option>
                                <option>POST</option>
                            </select>
                        </div>
                        <div>
                            <label className={label}>
                                URL (можно с {"{param}"})
                            </label>
                            <RefInput
                                value={cfg.url || ""}
                                onChange={(e) => set({ url: e.target.value })}
                                placeholder="https://api.example.com/orders/{order_id}"
                                className={input}
                            />
                        </div>
                        <div>
                            <label className={label}>Headers (JSON, необязательно)</label>
                            <RefInput
                                value={cfg.headers || ""}
                                onChange={(e) => set({ headers: e.target.value })}
                                placeholder='{"Authorization": "Bearer ..."}'
                                className={input}
                            />
                        </div>
                        {cfg.method === "POST" && (
                            <div>
                                <label className={label}>Body (JSON или текст)</label>
                                <RefTextarea
                                    value={cfg.body || ""}
                                    onChange={(e) => set({ body: e.target.value })}
                                    rows={3}
                                    className={input}
                                />
                            </div>
                        )}
                        {cfg.method === "POST" && (
                            <div>
                                <label className={label}>body_mapping (JSON-шаблон полей, приоритетнее Body)</label>
                                <RefTextarea
                                    value={typeof cfg.body_mapping === "string" ? cfg.body_mapping : (cfg.body_mapping ? JSON.stringify(cfg.body_mapping, null, 2) : "")}
                                    onChange={(e) => {
                                        const raw = e.target.value;
                                        try {
                                            set({ body_mapping: raw.trim() ? JSON.parse(raw) : undefined });
                                        } catch {
                                            set({ body_mapping: raw });
                                        }
                                    }}
                                    rows={4}
                                    placeholder={'{\n  "email": "{input}",\n  "name": "{set_1.name}"\n}'}
                                    className={input}
                                />
                            </div>
                        )}
                        <MappingEditor
                            suggestions={mappingSuggestions}
                            schemaPaths={mappingSchemaPaths}
                            label="input_mapping / body fields"
                            value={(cfg.input_mapping || cfg.mapping) as any}
                            onChange={(rows: MappingRow[]) => set({ input_mapping: mappingRowsToPayload(rows), mapping: mappingRowsToPayload(rows) })}
                            hint="Поля уходят в body при POST, если body_mapping пуст — через mapping."
                        />
                        <MappingEditor
                            suggestions={mappingSuggestions}
                            schemaPaths={mappingSchemaPaths}
                            label="output_mapping"
                            value={cfg.output_mapping as any}
                            onChange={(rows: MappingRow[]) => set({ output_mapping: mappingRowsToPayload(rows) })}
                            hint="Переименовать/собрать поля ответа шага."
                        />
                        <p className="text-xs text-gray-400">
                            Если сервис ответил данными в формате JSON, их можно использовать так: {"{имя_шага.json.поле}"}.
                        </p>
                        <ToolSettingsFields key={node.id} cfg={cfg} set={set} preset={TOOL_PRESETS.http} linkedAsTool={linkedAsTool} />
                    </>
                )}

                {node.type === "telegram_send" && (
                    <>
                        <div>
                            <label className={label}>
                                Подключение: Telegram-бот
                            </label>
                            <select
                                value={cfg.connection_id ?? ""}
                                onChange={(e) =>
                                    set({
                                        connection_id: e.target.value
                                            ? Number(e.target.value)
                                            : undefined,
                                    })
                                }
                                className={input}
                            >
                                <option value="">— выберите подключение —</option>
                                {telegramConnections.map((c) => (
                                    <option key={c.id} value={c.id}>
                                        {c.name}
                                    </option>
                                ))}
                            </select>
                            {telegramConnections.length === 0 && (
                                <ConnectHint what="Telegram Bot" />
                            )}
                        </div>
                        <div>
                            <label className={label}>
                                Куда отправить: ID чата или канал (оставьте пустым — ответ уйдёт тому, кто написал)
                            </label>
                            <RefInput
                                value={cfg.chat_id || ""}
                                onChange={(e) =>
                                    set({ chat_id: e.target.value })
                                }
                                placeholder="123456789 или @имя_канала"
                                className={input}
                            />
                            <p className="text-xs text-gray-400 mt-1">
                                Для канала укажите @имя или ссылку t.me/имя и добавьте бота администратором с правом публикации.
                            </p>
                        </div>
                        <div>
                            <label className={label}>Картинка: прямая ссылка (необязательно)</label>
                            <RefInput
                                value={cfg.photo_url || ""}
                                onChange={(e) => set({ photo_url: e.target.value })}
                                placeholder="https://example.com/cover.jpg"
                                className={input}
                            />
                            <p className="text-xs text-gray-400 mt-1">С картинкой текст становится подписью (до 1024 знаков), более длинный уходит отдельным сообщением.</p>
                        </div>
                        <div>
                            <label className={label}>
                                Сообщение (результаты других шагов подставляются в фигурных скобках, например {"{reply}"})
                            </label>
                            <RefTextarea
                                value={cfg.message || ""}
                                onChange={(e) =>
                                    set({ message: e.target.value })
                                }
                                rows={3}
                                placeholder="Здравствуйте, {input}!"
                                className={input}
                            />
                        </div>
                        <ToolSettingsFields key={node.id} cfg={cfg} set={set} preset={TOOL_PRESETS.telegram_send} linkedAsTool={linkedAsTool} />
                    </>
                )}

                {node.type === "google_sheets_append" && (
                    <>
                        <div>
                            <label className={label}>
                                Подключение: таблицы
                            </label>
                            <select
                                value={cfg.connection_id ?? ""}
                                onChange={(e) =>
                                    set({
                                        connection_id: e.target.value
                                            ? Number(e.target.value)
                                            : undefined,
                                    })
                                }
                                className={input}
                            >
                                <option value="">— выберите подключение —</option>
                                {sheetsConnections.map((c) => (
                                    <option key={c.id} value={c.id}>
                                        {c.name}
                                        {c.provider === "yandex_sheets" ? " (Яндекс)" : " (Google)"}
                                    </option>
                                ))}
                            </select>
                            {sheetsConnections.length === 0 && (
                                <ConnectHint what="Google или Яндекс Таблицы" />
                            )}
                        </div>
                        {sheetsConnections.find((c) => c.id === cfg.connection_id)?.provider === "yandex_sheets" ? (
                            <div>
                                <label className={label}>
                                    Путь к файлу на Яндекс Диске (CSV)
                                </label>
                                <input
                                    value={cfg.spreadsheet_id || ""}
                                    onChange={(e) =>
                                        set({ spreadsheet_id: e.target.value })
                                    }
                                    placeholder="disk:/Таблицы/заявки.csv"
                                    className={input}
                                />
                                <p className="text-[11px] text-gray-400 mt-1">
                                    Полный путь к CSV-файлу на Диске. Строка будет добавлена в конец файла.
                                </p>
                            </div>
                        ) : (
                            <div>
                                <label className={label}>
                                    ID таблицы (часть адреса между /d/ и /edit)
                                </label>
                                <input
                                    value={cfg.spreadsheet_id || ""}
                                    onChange={(e) =>
                                        set({ spreadsheet_id: e.target.value })
                                    }
                                    placeholder="1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms"
                                    className={input}
                                />
                                <p className="text-[11px] text-gray-400 mt-1">
                                    Часть URL таблицы между /d/ и /edit
                                </p>
                            </div>
                        )}
                        <div>
                            <label className={label}>
                                Лист и ячейка, с которой начать поиск места для записи
                            </label>
                            <input
                                value={cfg.range || "A1"}
                                onChange={(e) => set({ range: e.target.value })}
                                placeholder="Sheet1!A1"
                                className={input}
                            />
                        </div>
                        <div>
                            <label className={label}>
                                Значения строки через запятую (можно подставлять данные в фигурных скобках)
                            </label>
                            <RefInput
                                value={cfg.values || ""}
                                onChange={(e) =>
                                    set({ values: e.target.value })
                                }
                                placeholder="{client_name}, {phone}, {order_id}"
                                className={input}
                            />
                        </div>
                        <ToolSettingsFields key={node.id} cfg={cfg} set={set} preset={TOOL_PRESETS.google_sheets_append} linkedAsTool={linkedAsTool} />
                    </>
                )}

                {node.type === "google_calendar_create_event" && (
                    <>
                        <div>
                            <label className={label}>
                                Подключение: календарь (Google или Яндекс)
                            </label>
                            <select
                                value={cfg.connection_id ?? ""}
                                onChange={(e) =>
                                    set({
                                        connection_id: e.target.value
                                            ? Number(e.target.value)
                                            : undefined,
                                    })
                                }
                                className={input}
                            >
                                <option value="">— выберите подключение —</option>
                                {calendarConnections.map((c) => (
                                    <option key={c.id} value={c.id}>
                                        {formatConnectionLabel(c)}
                                    </option>
                                ))}
                            </select>
                            {calendarConnections.length === 0 && (
                                <ConnectHint what="Google Календарь или Яндекс Календарь" />
                            )}
                        </div>
                        <div>
                            <label className={label}>
                                {isYandexCalendar ? "Название календаря (пусто — основной)" : "ID календаря Google (primary — основной)"}
                            </label>
                            <input
                                value={isYandexCalendar ? (cfg.calendar_id === "primary" ? "" : cfg.calendar_id ?? "") : cfg.calendar_id || "primary"}
                                onChange={(e) =>
                                    set({ calendar_id: e.target.value })
                                }
                                placeholder={isYandexCalendar ? "Например: Работа" : "primary"}
                                className={input}
                            />
                        </div>
                        <div>
                            <label className={label}>
                                Название события (данные из других шагов подставляются в фигурных скобках)
                            </label>
                            <RefInput
                                value={cfg.summary || ""}
                                onChange={(e) =>
                                    set({ summary: e.target.value })
                                }
                                placeholder="Встреча с {client_name}"
                                className={input}
                            />
                        </div>
                        <div>
                            <label className={label}>Описание</label>
                            <RefInput
                                value={cfg.description || ""}
                                onChange={(e) =>
                                    set({ description: e.target.value })
                                }
                                className={input}
                            />
                        </div>
                        <div className="grid grid-cols-2 gap-2">
                            <div>
                                <label className={label}>
                                    Начало (например, 2026-08-01T15:00:00+03:00)
                                </label>
                                <RefInput
                                    value={cfg.start_datetime || ""}
                                    onChange={(e) =>
                                        set({ start_datetime: e.target.value })
                                    }
                                    placeholder="2026-08-01T15:00:00+03:00"
                                    className={input}
                                />
                            </div>
                            <div>
                                <label className={label}>
                                    Конец (например, 2026-08-01T16:00:00+03:00)
                                </label>
                                <RefInput
                                    value={cfg.end_datetime || ""}
                                    onChange={(e) =>
                                        set({ end_datetime: e.target.value })
                                    }
                                    placeholder="2026-08-01T16:00:00+03:00"
                                    className={input}
                                />
                            </div>
                        </div>
                        <ToolSettingsFields key={node.id} cfg={cfg} set={set} preset={TOOL_PRESETS.google_calendar_create_event} linkedAsTool={linkedAsTool} />
                    </>
                )}

                {node.type === "condition" && (
                    <div className="space-y-2">
                        <div className="flex gap-1 rounded-lg bg-gray-100 p-0.5 text-xs">
                            {[
                                { id: "rules", title: "Простое условие" },
                                { id: "expression", title: "Своё выражение" },
                            ].map((m) => (
                                <button
                                    key={m.id}
                                    type="button"
                                    onClick={() =>
                                        set(
                                            m.id === "rules"
                                                ? { mode: "rules", match: cfg.match || "all", rules: cfg.rules?.length ? cfg.rules : [{ ...EMPTY_RULE }] }
                                                : { mode: "expression" },
                                        )
                                    }
                                    className={`flex-1 rounded-md px-2 py-1 font-medium ${(cfg.mode === "rules" ? "rules" : "expression") === m.id ? "bg-white text-gray-800 shadow-sm" : "text-gray-500"}`}
                                >
                                    {m.title}
                                </button>
                            ))}
                        </div>
                        {cfg.mode === "rules" ? (
                            <RulesEditor rules={cfg.rules ?? []} match={cfg.match === "any" ? "any" : "all"} onChange={set} />
                        ) : (
                            <div>
                                <label className={label}>Условие (например, оценка не ниже 7)</label>
                                <RefInput
                                    value={cfg.expression || ""}
                                    onChange={(e) => set({ expression: e.target.value })}
                                    placeholder="{extract.score} >= 7"
                                    className={input}
                                />
                            </div>
                        )}
                        <p className="text-xs text-gray-400">
                            Выполнится только выбранная ветка: проведите связь от ветки «true» (условие выполнено) или «false» (не выполнено).
                        </p>
                    </div>
                )}

                {node.type === "switch" && (
                    <>
                        <div>
                            <label className={label}>Значение</label>
                            <RefSelect value={cfg.value ?? ""} mode={cfg.value_mode} onChange={(p) => set({ value: p.value, value_mode: p.mode })} inputClassName={input} />
                        </div>
                        <div>
                            <label className={label}>Варианты (через запятую)</label>
                            <input
                                value={cfg.cases || ""}
                                onChange={(e) => set({ cases: e.target.value })}
                                placeholder="support, sales, complaint"
                                className={input}
                            />
                            <p className="text-xs text-gray-400 mt-1">
                                Сравнение без регистра и знаков препинания (допускается вхождение). Если ни один вариант не подошёл — сработает ветка «default».
                            </p>
                        </div>
                    </>
                )}

                {node.type === "keyword_switch" && (
                    <>
                        <div>
                            <label className={label}>Что проверяем</label>
                            <RefSelect value={cfg.value ?? "{input}"} mode={cfg.value_mode} onChange={(p) => set({ value: p.value, value_mode: p.mode })} inputClassName={input} />
                        </div>
                        <div>
                            <label className={label}>Типы и ключевые слова</label>
                            <textarea
                                value={cfg.rules ?? ""}
                                onChange={(e) => set({ rules: e.target.value })}
                                rows={5}
                                placeholder={"доставка: где заказ, трек, курьер\nоплата: оплата, счёт, чек"}
                                className={input}
                            />
                            <p className="text-xs text-gray-400 mt-1">
                                Каждый тип с новой строки: название, двоеточие и слова через запятую. Сравнение без учёта регистра и знаков препинания; сработает первый подходящий тип.
                            </p>
                        </div>
                        <div>
                            <label className={label}>Если ни одно слово не найдено</label>
                            <input value={cfg.default_label ?? "другое"} onChange={(e) => set({ default_label: e.target.value })} className={input} />
                        </div>
                    </>
                )}

                {node.type === "text_assemble" && (
                    <div>
                        <label className={label}>Шаблон текста</label>
                        <RefTextarea
                            value={cfg.template ?? ""}
                            onChange={(e) => set({ template: e.target.value })}
                            rows={6}
                            placeholder="Здравствуйте! Ваш заказ принят."
                            className={input}
                        />
                        <p className="text-xs text-gray-400 mt-1">
                            Впишите текст и добавьте данные из других шагов кнопкой «Вставить данные из шага» вверху: поставьте курсор в нужное место поля.
                        </p>
                    </div>
                )}

                {node.type === "set" && (
                    <div>
                        <label className={label}>Значения (key=value, по строке)</label>
                        <RefTextarea
                            value={cfg.values || ""}
                            onChange={(e) => set({ values: e.target.value })}
                            rows={5}
                            placeholder={"name={extract.name}\nsource=telegram"}
                            className={input}
                        />
                        <p className="text-xs text-gray-400 mt-1">
                            Дальше доступны как {"{имя_шага.имя}"}.
                        </p>
                    </div>
                )}

                {(node.type === "loop" || node.type === "iterator") && (
                    <div className="space-y-3">
                        <div>
                            <label className={label}>Источник items</label>
                            <RefInput value={cfg.items || cfg.collection || ""} onChange={(e) => set({ items: e.target.value })} placeholder="{list} или JSON" className={input} />
                        </div>
                        <div>
                            <label className={label}>count (если нет items)</label>
                            <RefInput value={cfg.count ?? ""} onChange={(e) => set({ count: e.target.value })} placeholder="10" className={input} />
                        </div>
                        <div>
                            <label className={label}>max_iterations</label>
                            <input type="number" value={cfg.max_iterations ?? 100} onChange={(e) => set({ max_iterations: Number(e.target.value) || 100 })} className={input} />
                        </div>
                        <div>
                            <label className={label}>Тело цикла (body nodes)</label>
                            <div className="max-h-40 space-y-1 overflow-auto rounded-lg border border-gray-200 p-2">
                                {allNodes.filter((n) => n.id !== node.id).map((n) => {
                                    const selected = (Array.isArray(cfg.body_node_ids)
                                        ? cfg.body_node_ids
                                        : String(cfg.body_node_ids || "").split(",").map((s: string) => s.trim()).filter(Boolean)
                                    ).includes(n.id);
                                    return (
                                        <label key={n.id} className="flex cursor-pointer items-center gap-2 text-xs text-gray-700">
                                            <input
                                                type="checkbox"
                                                checked={selected}
                                                onChange={() => {
                                                    const cur = Array.isArray(cfg.body_node_ids)
                                                        ? [...cfg.body_node_ids]
                                                        : String(cfg.body_node_ids || "").split(",").map((s: string) => s.trim()).filter(Boolean);
                                                    const next = selected ? cur.filter((id: string) => id !== n.id) : [...cur, n.id];
                                                    set({ body_node_ids: next });
                                                }}
                                            />
                                            <span className="font-mono">{n.id}</span>
                                            <span className="text-gray-400">{n.type}</span>
                                        </label>
                                    );
                                })}
                                {allNodes.filter((n) => n.id !== node.id).length === 0 && (
                                    <p className="text-[11px] text-gray-400">Добавьте шаги на холст</p>
                                )}
                            </div>
                            <p className="mt-1 text-[11px] text-gray-400">В теле доступны {"{item}"}, {"{index}"}. Порядок — порядок списка.</p>
                        </div>
                    </div>
                )}

                {(node.type === "merge" || node.type === "join") && (
                    <div className="space-y-3">
                        <div>
                            <label className={label}>branch_node_ids</label>
                            <input value={Array.isArray(cfg.branch_node_ids) ? cfg.branch_node_ids.join(",") : (cfg.branch_node_ids || "")} onChange={(e) => set({ branch_node_ids: e.target.value })} className={input} />
                        </div>
                        <div>
                            <label className={label}>policy</label>
                            <select value={cfg.policy || "all"} onChange={(e) => set({ policy: e.target.value })} className={input}>
                                <option value="all">all</option>
                                <option value="first">first</option>
                                <option value="array">array</option>
                            </select>
                        </div>
                    </div>
                )}

                {(node.type === "wait" || node.type === "delay") && (
                    <div className="space-y-3">
                        <div>
                            <label className={label}>Секунды (≤30 inline, иначе Waiting)</label>
                            <RefInput value={cfg.seconds ?? ""} onChange={(e) => set({ seconds: e.target.value })} placeholder="5" className={input} />
                        </div>
                        <div>
                            <label className={label}>reason</label>
                            <input value={cfg.reason || ""} onChange={(e) => set({ reason: e.target.value })} className={input} />
                        </div>
                    </div>
                )}


                {node.type === "subworkflow" && (
                    <div className="space-y-3">
                        <div>
                            <label className={label}>workflow_id</label>
                            <input
                                value={cfg.workflow_id ?? ""}
                                onChange={(e) => set({ workflow_id: e.target.value ? Number(e.target.value) || e.target.value : undefined })}
                                placeholder="12"
                                className={input}
                            />
                        </div>
                        <div>
                            <label className={label}>workflow_version_id (опционально)</label>
                            <input
                                value={cfg.workflow_version_id || ""}
                                onChange={(e) => set({ workflow_version_id: e.target.value || undefined })}
                                className={input}
                            />
                        </div>
                        <MappingEditor
                            suggestions={mappingSuggestions}
                            schemaPaths={mappingSchemaPaths}
                            label="input_mapping → child input"
                            value={cfg.input_mapping as any}
                            onChange={(rows: MappingRow[]) => set({ input_mapping: mappingRowsToPayload(rows) })}
                        />
                        <p className="text-xs text-gray-400">Дочерний запуск с parent_execution_id. Секреты не копируются в граф.</p>
                    </div>
                )}


                {node.type === "integration" && (
                    <div className="space-y-3">
                        <div>
                            <label className={label}>Расширение</label>
                            <select
                                value={cfg.integration || cfg.slug || ""}
                                onChange={(e) => {
                                    const slug = e.target.value;
                                    const pkg = marketPackages.find((p) => p.slug === slug);
                                    const first = pkg?.actions?.[0]?.key || "";
                                    set({ integration: slug, action: cfg.action && pkg?.actions?.some((a: any) => a.key === cfg.action) ? cfg.action : first });
                                }}
                                className={input}
                            >
                                <option value="">— выберите расширение —</option>
                                {/* расширение из сценария, которого нет в каталоге, не должно пропадать из списка */}
                                {(cfg.integration || cfg.slug) && !marketPackages.some((p) => p.slug === (cfg.integration || cfg.slug)) && (
                                    <option value={cfg.integration || cfg.slug}>{cfg.integration || cfg.slug}</option>
                                )}
                                {marketPackages.map((p) => (
                                    <option key={p.slug} value={p.slug}>
                                        {p.name || p.slug}
                                    </option>
                                ))}
                            </select>
                        </div>
                        <div>
                            <label className={label}>Действие</label>
                            <select
                                value={cfg.action || ""}
                                onChange={(e) => set({ action: e.target.value })}
                                className={input}
                            >
                                <option value="">— выберите действие —</option>
                                {cfg.action && !(marketPackages.find((p) => p.slug === (cfg.integration || cfg.slug))?.actions || []).some((a: any) => a.key === cfg.action) && (
                                    <option value={cfg.action}>{cfg.action}</option>
                                )}
                                {(marketPackages.find((p) => p.slug === (cfg.integration || cfg.slug))?.actions || []).map((a: any) => (
                                    <option key={a.key} value={a.key}>
                                        {a.name || a.key}
                                    </option>
                                ))}
                            </select>
                            {(marketPackages.find((p) => p.slug === (cfg.integration || cfg.slug))?.actions || []).find((a: any) => a.key === cfg.action)?.description && (
                                <p className="mt-1 text-xs text-gray-500">
                                    {(marketPackages.find((p) => p.slug === (cfg.integration || cfg.slug))?.actions || []).find((a: any) => a.key === cfg.action)?.description}
                                </p>
                            )}
                        </div>
                        <MappingEditor
                            suggestions={mappingSuggestions}
                            schemaPaths={mappingSchemaPaths}
                            label="Данные для действия"
                            value={cfg.input_mapping as any}
                            onChange={(rows: MappingRow[]) => set({ input_mapping: mappingRowsToPayload(rows) })}
                        />
                        <p className="text-xs text-gray-400">Все расширения собраны в каталоге: «Ещё» → «Маркетплейс».</p>
                    </div>
                )}

                {(node.type === "code" || node.type === "function") && (
                    <div className="space-y-3">
                        <div>
                            <label className={label}>Язык</label>
                            <select
                                value={cfg.language || "javascript"}
                                onChange={(e) => set({ language: e.target.value })}
                                className={input}
                            >
                                <option value="javascript">JavaScript</option>
                                <option value="typescript">TypeScript (упрощённо)</option>
                            </select>
                        </div>
                        <div>
                            <label className={label}>Код</label>
                            <textarea
                                value={cfg.code || cfg.source || ""}
                                onChange={(e) => set({ code: e.target.value, source: e.target.value })}
                                rows={12}
                                spellCheck={false}
                                placeholder={"// input — данные триггера/маппинга, context — выходы шагов\nreturn { ok: true, text: String(input) };"}
                                className={`${input} font-mono text-xs leading-relaxed`}
                            />
                            <p className="text-xs text-gray-400 mt-1">
                                Исполнение в отдельном процессе Node. Сеть и require запрещены. Проверка — блок «Проверить шаг» ниже.
                            </p>
                        </div>
                        <MappingEditor
                            suggestions={mappingSuggestions}
                            schemaPaths={mappingSchemaPaths}
                            label="input_mapping → input"
                            value={cfg.input_mapping as any}
                            onChange={(rows: MappingRow[]) => set({ input_mapping: mappingRowsToPayload(rows) })}
                        />
                        <MappingEditor
                            suggestions={mappingSuggestions}
                            schemaPaths={mappingSchemaPaths}
                            label="output_mapping"
                            value={cfg.output_mapping as any}
                            onChange={(rows: MappingRow[]) => set({ output_mapping: mappingRowsToPayload(rows) })}
                        />
                    </div>
                )}

                {node.type === "print" && (
                    <div>
                        <label className={label}>
                            Что показать (результат другого шага указывается в фигурных скобках, например {"{reply}"})
                        </label>
                        <RefInput
                            value={cfg.value || ""}
                            onChange={(e) => set({ value: e.target.value })}
                            placeholder="Result: {llm_1}"
                            className={input}
                        />
                    </div>
                )}

                {node.type === "agent" && (
                    <>
                        <div className="flex gap-2">
                            {modes.map((m) => (
                                <button
                                    key={m}
                                    onClick={() => set({ mode: m })}
                                    className={`flex-1 py-1.5 rounded-lg text-xs font-medium ${
                                        llmMode === m
                                            ? "bg-indigo-600 text-white"
                                            : "bg-gray-100 text-gray-600"
                                    }`}
                                >
                                    {m === "local" ? "Local (Ollama)" : "Cloud"}
                                </button>
                            ))}
                        </div>

                        {llmMode === "cloud" && (
                            <div>
                                <label className={label}>
                                    Подключение (нужна модель с tool calling;
                                    без подключения — AI сервиса)
                                </label>
                                <select
                                    value={cfg.connection_id ?? ""}
                                    onChange={(e) =>
                                        set({
                                            connection_id: e.target.value
                                                ? Number(e.target.value)
                                                : undefined,
                                        })
                                    }
                                    className={input}
                                >
                                    <option value="">
                                        — AI сервиса (по лимитам тарифа) —
                                    </option>
                                    {openaiConnections.map((c) => (
                                        <option key={c.id} value={c.id}>
                                            {c.name}
                                        </option>
                                    ))}
                                </select>
                                {openaiConnections.length === 0 && (
                                    <p className="text-xs text-gray-400 mt-1">
                                        Свои ключи (OpenAI-совместимые, Hugging Face)
                                        добавляются на странице «Подключения».
                                    </p>
                                )}
                            </div>
                        )}

                        <ModelPicker cfg={cfgForModels} set={set} aiConnections={aiConnections} platformModels={platformModels} />
                        <div>
                            <label className={label}>System prompt</label>
                            <RefTextarea
                                value={cfg.system_prompt || ""}
                                onChange={(e) =>
                                    set({ system_prompt: e.target.value })
                                }
                                rows={3}
                                placeholder="Ты — поддержка интернет-магазина."
                                className={input}
                            />
                        </div>
                        <div>
                            <label className={label}>
                                User prompt (обычно {"{input}"})
                            </label>
                            <RefInput
                                value={cfg.prompt || "{input}"}
                                onChange={(e) =>
                                    set({ prompt: e.target.value })
                                }
                                className={input}
                            />
                        </div>
                        <div>
                            <label className={label}>
                                Max iterations: {cfg.max_iterations ?? 5}
                            </label>
                            <input
                                type="range"
                                min={1}
                                max={10}
                                step={1}
                                value={cfg.max_iterations ?? 5}
                                onChange={(e) =>
                                    set({
                                        max_iterations: parseInt(
                                            e.target.value,
                                        ),
                                    })
                                }
                                className="w-full"
                            />
                        </div>
                        <div>
                            <label className={label}>
                                Креативность ответа: {cfg.temperature ?? 0.3}
                            </label>
                            <input
                                type="range"
                                min={0}
                                max={1}
                                step={0.1}
                                value={cfg.temperature ?? 0.3}
                                onChange={(e) =>
                                    set({
                                        temperature: parseFloat(e.target.value),
                                    })
                                }
                                className="w-full"
                            />
                            <div className="flex justify-between text-[11px] text-gray-400">
                                <span>Точнее</span>
                                <span>Свободнее</span>
                            </div>
                            <p className="mt-1 text-[11px] leading-snug text-gray-400">Для агента лучше низкое значение: он увереннее выбирает инструменты и реже ошибается в параметрах.</p>
                        </div>
                        <p className="text-xs text-gray-400">
                            Инструменты подключаются связью от нижнего разъёма агента («↓ инструменты агента») к любому шагу на рабочей области: запросу к сервису, Telegram, таблице, календарю или почте.
                        </p>
                    </>
                )}

                {node.type === "telegram_trigger" && (
                    <>
                        <div>
                            <label className={label}>
                                Telegram-бот (раздел «Подключения»)
                            </label>
                            <select
                                value={cfg.connection_id ?? ""}
                                onChange={(e) =>
                                    set({
                                        connection_id: e.target.value
                                            ? Number(e.target.value)
                                            : undefined,
                                    })
                                }
                                className={input}
                            >
                                <option value="">— выберите подключение —</option>
                                {telegramConnections.map((c) => (
                                    <option key={c.id} value={c.id}>
                                        {c.name}
                                    </option>
                                ))}
                            </select>
                            {telegramConnections.length === 0 && (
                                <ConnectHint what="Telegram Bot" />
                            )}
                        </div>
                        <div>
                            <label className={label}>
                                Разрешённые ID чатов (через запятую; пусто — отвечать всем)
                            </label>
                            <input
                                value={cfg.allowed_chat_ids || ""}
                                onChange={(e) =>
                                    set({ allowed_chat_ids: e.target.value })
                                }
                                placeholder="123456789, 987654321"
                                className={input}
                            />
                            <p className="text-xs text-gray-400 mt-1">
                                Пусто — бот принимает сообщения от всех пользователей, написанные после включения сценария.
                            </p>
                        </div>
                        <label className="flex items-center gap-2 text-sm text-gray-600">
                            <input
                                type="checkbox"
                                checked={!!cfg.only_commands}
                                onChange={(e) =>
                                    set({ only_commands: e.target.checked })
                                }
                            />
                            Реагировать только на команды (/start, /help…)
                        </label>
                        <p className="text-xs text-gray-400">
                            Сценарий запускается на каждое входящее сообщение боту,
                            пока сценарий включён (кнопка «Включить» вверху
                            экрана). Доступны переменные {"{input}"},{" "}
                            {"{telegram_chat_id}"}, {"{telegram_username}"},{" "}
                            {"{telegram_first_name}"}. Шаг «Ответ в Telegram» с пустым
                            ID чата отвечает в тот же чат.
                        </p>
                        <TestInputField
                            cfg={cfg}
                            set={set}
                            hint="Тестовое сообщение клиента"
                        />
                        <div>
                            <label className={label}>
                                Тестовый chat_id (куда отвечать при Run)
                            </label>
                            <input
                                value={cfg.test_chat_id || ""}
                                onChange={(e) => set({ test_chat_id: e.target.value })}
                                placeholder="ваш chat_id"
                                className={input}
                            />
                        </div>
                    </>
                )}

                {node.type === "manual" && <TestInputField cfg={cfg} set={set} />}

                {node.type === "text_input" && <TextInputFields cfg={cfg} set={set} />}

                {node.type === "webhook" && (
                    <>
                        <WebhookUrl workflowId={workflowId} />
                        <TestInputField cfg={cfg} set={set} hint='{"email": "a@b.ru"}' />
                    </>
                )}



                {node.type === "email_trigger" && (
                    <>
                        <div>
                            <label className={label}>Подключённая почта</label>
                            <select
                                value={cfg.connection_id ?? ""}
                                onChange={(e) => set({ connection_id: e.target.value ? Number(e.target.value) : undefined })}
                                className={input}
                            >
                                <option value="">— выберите подключение —</option>
                                {emailConnections.map((c) => (
                                    <option key={c.id} value={c.id}>
                                        {formatConnectionLabel(c)}
                                    </option>
                                ))}
                            </select>
                            {emailConnections.length === 0 && <ConnectHint what="почта" />}
                        </div>
                        <div>
                            <label className={label}>Как часто проверять почту, минут</label>
                            <input
                                type="number"
                                min={1}
                                value={cfg.interval_minutes ?? 5}
                                onChange={(e) => set({ interval_minutes: Number(e.target.value) || 5 })}
                                className={input}
                            />
                            <p className="text-xs text-gray-400 mt-1">
                                Обрабатываются только письма, пришедшие после включения сценария. Письма остаются непрочитанными. В облаке минимум 5 минут.
                                Текст письма доступен в других шагах как {"{input}"}, адрес отправителя — {"{email_from}"}, тема — {"{email_subject}"}.
                            </p>
                        </div>
                        <div>
                            <label className={label}>Для проверки: адрес отправителя</label>
                            <input value={cfg.test_from || ""} onChange={(e) => set({ test_from: e.target.value })} placeholder="client@example.com" className={input} />
                        </div>
                        <div>
                            <label className={label}>Для проверки: тема письма</label>
                            <input value={cfg.test_subject || ""} onChange={(e) => set({ test_subject: e.target.value })} placeholder="Вопрос по заказу" className={input} />
                        </div>
                        <TestInputField cfg={cfg} set={set} />
                    </>
                )}

                {node.type === "email_send" && (
                    <>
                        <div>
                            <label className={label}>Подключённая почта</label>
                            <select
                                value={cfg.connection_id ?? ""}
                                onChange={(e) => set({ connection_id: e.target.value ? Number(e.target.value) : undefined })}
                                className={input}
                            >
                                <option value="">— выберите подключение —</option>
                                {emailConnections.map((c) => (
                                    <option key={c.id} value={c.id}>
                                        {formatConnectionLabel(c)}
                                    </option>
                                ))}
                            </select>
                            {emailConnections.length === 0 && <ConnectHint what="почта" />}
                        </div>
                        <div>
                            <label className={label}>Кому (адрес электронной почты)</label>
                            <RefInput value={cfg.to ?? ""} onChange={(e) => set({ to: e.target.value })} placeholder="{email_from}" className={input} />
                            <p className="text-xs text-gray-400 mt-1">
                                {"{email_from}"} — отправитель входящего письма. Можно указать конкретный адрес или результат шага «Обработка текста» с найденным email.
                            </p>
                        </div>
                        <div>
                            <label className={label}>Тема письма</label>
                            <RefInput value={cfg.subject ?? ""} onChange={(e) => set({ subject: e.target.value })} placeholder="Re: {email_subject}" className={input} />
                        </div>
                        <div>
                            <label className={label}>Текст письма (результаты других шагов подставляются в фигурных скобках, например {"{reply}"})</label>
                            <RefTextarea value={cfg.body ?? ""} onChange={(e) => set({ body: e.target.value })} rows={6} className={input} />
                        </div>
                        <label className="flex items-center gap-2 text-sm text-gray-700">
                            <input type="checkbox" checked={!!cfg.as_reply} onChange={(e) => set({ as_reply: e.target.checked })} />
                            Отправить как ответ в переписке (работает после шага «Новое письмо»)
                        </label>
                        <ToolSettingsFields key={node.id} cfg={cfg} set={set} preset={TOOL_PRESETS.email_send} linkedAsTool={linkedAsTool} />
                    </>
                )}

                {node.type === "text_transform" && (
                    <>
                        <div>
                            <label className={label}>Что сделать с текстом</label>
                            <select value={cfg.operation || "extract_order"} onChange={(e) => set({ operation: e.target.value })} className={input}>
                                {(["Поиск", "Очистка", "Преобразование"] as const).map((group) => (
                                    <optgroup key={group} label={group === "Поиск" ? "Найти в тексте" : group === "Очистка" ? "Очистить" : "Изменить и подставить"}>
                                        {TEXT_OPERATIONS.filter((o) => o.group === group).map((o) => (
                                            <option key={o.id} value={o.id}>
                                                {o.label}
                                            </option>
                                        ))}
                                    </optgroup>
                                ))}
                            </select>
                            <p className="text-xs text-gray-500 mt-1">{OPERATIONS[cfg.operation || "extract_order"]?.hint}</p>
                        </div>
                        <div>
                            <label className={label}>Исходный текст</label>
                            <RefSelect value={cfg.value ?? "{input}"} mode={cfg.value_mode} onChange={(p) => set({ value: p.value, value_mode: p.mode })} inputClassName={mono} />
                            <p className="text-xs text-gray-400 mt-1">
                                Выберите шаг, текст которого нужно обработать. «Ручной ввод» позволяет указать данные вручную, например {"{input}"} — сообщение клиента или текст письма.
                            </p>
                        </div>
                        {OPERATIONS[cfg.operation || "extract_order"]?.needsPattern && (
                            <div>
                                <label className={label}>{cfg.operation === "replace" ? "Что заменить" : "Шаблон поиска (регулярное выражение)"}</label>
                                <input value={cfg.pattern ?? ""} onChange={(e) => set({ pattern: e.target.value })} placeholder={cfg.operation === "replace" ? "старый текст" : "код (\\w+)"} className={mono} />
                            </div>
                        )}
                        {OPERATIONS[cfg.operation || "extract_order"]?.needsReplacement && (
                            <div>
                                <label className={label}>На что заменить</label>
                                <RefInput value={cfg.replacement ?? ""} onChange={(e) => set({ replacement: e.target.value })} placeholder="новый текст (можно оставить пустым)" className={mono} />
                            </div>
                        )}
                        {OPERATIONS[cfg.operation || "extract_order"]?.needsLength && (
                            <div>
                                <label className={label}>Сколько символов оставить</label>
                                <input type="number" min={1} value={cfg.max_chars ?? 500} onChange={(e) => set({ max_chars: Number(e.target.value) || 500 })} className={input} />
                            </div>
                        )}
                        <p className="text-xs leading-snug text-gray-400">
                            Результат — текст, он доступен в следующих шагах по имени этого шага, например {"{" + node.id + "}"}. Если ничего не найдено, результат будет пустым.
                        </p>
                    </>
                )}

                {node.type === "schedule" && (
                    <>
                        <div>
                            <label className={label}>Интервал, минут</label>
                            <input
                                type="number"
                                min={1}
                                value={cfg.interval_minutes ?? 60}
                                onChange={(e) =>
                                    set({ interval_minutes: Number(e.target.value) || 60 })
                                }
                                className={input}
                            />
                            <p className="text-xs text-gray-400 mt-1">
                                Запускается, пока сценарий включён. В облаке минимум 5 минут. Счётчик сбрасывается при перезапуске сервера.
                            </p>
                        </div>
                        <TestInputField cfg={cfg} set={set} />
                    </>
                )}
                
                {/* Retry policy (Stage 3 reliability) — для action-нод */}
                {!["manual", "telegram_trigger", "email_trigger", "webhook", "schedule"].includes(node.type) && (
                    <details className="rounded-lg border border-gray-200 bg-gray-50">
                        <summary className="cursor-pointer px-3 py-2 text-xs font-medium text-gray-600">
                            Retry / надёжность
                        </summary>
                        <div className="space-y-2 border-t border-gray-200 p-3">
                            <div>
                                <label className={label}>max_attempts</label>
                                <input
                                    type="number"
                                    min={1}
                                    max={10}
                                    value={(cfg.retry_policy || {}).max_attempts ?? 1}
                                    onChange={(e) =>
                                        set({
                                            retry_policy: {
                                                ...(cfg.retry_policy || {}),
                                                max_attempts: Math.max(1, Math.min(10, Number(e.target.value) || 1)),
                                            },
                                        })
                                    }
                                    className={input}
                                />
                            </div>
                            <div>
                                <label className={label}>backoff_seconds</label>
                                <input
                                    type="number"
                                    min={0}
                                    max={300}
                                    value={(cfg.retry_policy || {}).backoff_seconds ?? 2}
                                    onChange={(e) =>
                                        set({
                                            retry_policy: {
                                                ...(cfg.retry_policy || {}),
                                                backoff_seconds: Math.max(0, Number(e.target.value) || 0),
                                            },
                                        })
                                    }
                                    className={input}
                                />
                            </div>
                            <p className="text-[11px] text-gray-400">
                                retry_on по умолчанию: timeout, rate_limit, remote_unavailable. Используется Orchestrator.
                            </p>
                            <div>
                                <label className={label}>compensation.type (при failed execution)</label>
                                <input
                                    value={(cfg.compensation || {}).type || ""}
                                    onChange={(e) =>
                                        set({
                                            compensation: {
                                                ...(cfg.compensation || {}),
                                                type: e.target.value || undefined,
                                            },
                                        })
                                    }
                                    placeholder="noop | http | custom"
                                    className={input}
                                />
                            </div>
                            <div>
                                <label className={label}>compensation.config (JSON)</label>
                                <textarea
                                    value={
                                        typeof (cfg.compensation || {}).config === "string"
                                            ? (cfg.compensation || {}).config
                                            : (cfg.compensation || {}).config
                                              ? JSON.stringify((cfg.compensation || {}).config, null, 2)
                                              : ""
                                    }
                                    onChange={(e) => {
                                        const raw = e.target.value;
                                        try {
                                            set({
                                                compensation: {
                                                    ...(cfg.compensation || {}),
                                                    config: raw.trim() ? JSON.parse(raw) : undefined,
                                                },
                                            });
                                        } catch {
                                            set({
                                                compensation: {
                                                    ...(cfg.compensation || {}),
                                                    config: raw,
                                                },
                                            });
                                        }
                                    }}
                                    rows={3}
                                    placeholder='{"url":"https://..."}'
                                    className={input}
                                />
                            </div>
                        </div>
                    </details>
                )}

                <StepTester key={node.id} node={node} lastOutputs={lastOutputs} defaultInput={cfg.test_input || lastInput} />
            </div>
        </div>
        </DataPickerContext.Provider>
    );
}
