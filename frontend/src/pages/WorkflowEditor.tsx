import { useState, useEffect, useCallback, useMemo, useRef } from "react";
import { useParams, useNavigate, useSearchParams } from "react-router-dom";
import {
    ReactFlow,
    ReactFlowProvider,
    Background,
    Controls,
    MiniMap,
    addEdge,
    useNodesState,
    useEdgesState,
    useReactFlow,
    useNodesInitialized,
    type Node,
    type Edge,
    type Connection,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Save, Play, Square, Sparkles, Terminal, ShieldCheck, X as CloseIcon } from "lucide-react";
import { api } from "../api/client";
import type { WorkflowNode, WorkflowEdge, Connection as ServiceConnection } from "../types/workflow";
import { StepIssuesContext, StepNamesContext } from "../components/canvas/StepContexts";
import { EMPTY_RULE } from "../components/canvas/RulesEditor";
import { buildNames, defaultRefToken } from "../utils/stepData";
import { issuesByNode, validateWorkflow } from "../utils/validateWorkflow";
import CanvasNode, {
    BRANCH_HANDLE_PREFIX,
    MINIMAP_COLORS,
    RunProgressContext,
    branchColor,
    type NodeRunState,
} from "../components/canvas/CanvasNode";
import NodePalette from "../components/canvas/NodePalette";
import { useGraphHistory } from "../hooks/useGraphHistory";
import MiniMapNode from "../components/canvas/MiniMapNode";
import NodeConfigPanel from "../components/canvas/NodeConfigPanel";
import EditorSidebar from "../components/canvas/EditorSidebar";
import ChatLogPanel from "../components/canvas/ChatLogPanel";
import type { ExecutionRecord } from "../utils/executionLog";
import AiChatPanel from "../components/canvas/AiChatPanel";
import { getSettings } from "../utils/settings";
import TutorialModal from "../components/tutorial/TutorialModal";
import InteractiveTour, { TOUR_ACTIVE_KEY } from "../components/tutorial/InteractiveTour";
import { markTourSeen, tourSeen, tourUserKey } from "../utils/tour";
import { useAuth } from "../store/auth";
import ConfirmDialog from "../components/ConfirmDialog";

/** Снимок сценария для сравнения «есть ли несохранённые изменения». */
function workflowFingerprint(
    name: string,
    description: string,
    nodes: Node[],
    edges: Edge[],
): string {
    return JSON.stringify({
        name,
        description,
        nodes: nodes.map((n) => ({
            id: n.id,
            type: n.type,
            config: n.data?.config ?? {},
            position: n.position,
        })),
        edges: edges.map((e) => ({
            id: e.id,
            source: e.source,
            target: e.target,
            sourceHandle: e.sourceHandle ?? null,
        })),
    });
}

const RESUME_WINDOW_MS = 15 * 60 * 1000;   // запуск старше 15 минут считаем потерянным и не подхватываем
const LISTENER_TYPES = ["telegram_trigger", "webhook", "schedule", "email_trigger"];

const nodeTypes = {
    manual: CanvasNode,
    telegram_trigger: CanvasNode,
    schedule: CanvasNode,
    llm: CanvasNode,
    http: CanvasNode,
    condition: CanvasNode,
    print: CanvasNode,
    agent: CanvasNode,
    telegram_send: CanvasNode,
    google_sheets_append: CanvasNode,
    google_calendar_create_event: CanvasNode,
    webhook: CanvasNode,
    switch: CanvasNode,
    set: CanvasNode,
    text_input: CanvasNode,
    email_trigger: CanvasNode,
    email_send: CanvasNode,
    text_transform: CanvasNode,
    keyword_switch: CanvasNode,
    text_assemble: CanvasNode,
};


function defaultConfig(type: string): Record<string, any> {
    const settings = getSettings();
    switch (type) {
        case "llm":
            return {
                model:
                    settings.defaultMode === "local"
                        ? settings.defaultLocalModel
                        : settings.defaultCloudModel,
                prompt: "",
                temperature: settings.defaultTemperature,
                mode: settings.defaultMode,
            };
        case "telegram_trigger":
            return {
                connection_id: undefined,
                allowed_chat_ids: "",
                only_commands: false,
                test_input: "",
                test_chat_id: "",
            };
        case "http":
            return { method: "GET", url: "" };
        case "telegram_send":
            return { connection_id: undefined, chat_id: "", message: "" };
        case "google_sheets_append":
            return {
                connection_id: undefined,
                spreadsheet_id: "",
                range: "A1",
                values: "",
            };
        case "google_calendar_create_event":
            return {
                connection_id: undefined,
                calendar_id: "primary",
                summary: "",
                description: "",
                start_datetime: "",
                end_datetime: "",
            };
        case "print":
            return { value: "" };
        case "agent":
            return {
                system_prompt: "Ты — полезный ассистент.",
                model:
                    settings.defaultMode === "local"
                        ? settings.defaultLocalModel
                        : settings.defaultCloudModel,
                mode: settings.defaultMode,
                max_iterations: 5,
                temperature: settings.defaultTemperature,
                prompt: "{input}",
            };
        case "condition":
            return { mode: "rules", match: "all", rules: [{ ...EMPTY_RULE }], expression: "" };
        case "keyword_switch":
            return { value: "{input}", value_mode: "auto", rules: "", default_label: "другое" };
        case "text_assemble":
            return { template: "" };
        case "text_input":
            return { text: "", file_name: "" };
        case "switch":
            return { value: "{input}", value_mode: "auto", cases: "" };
        case "set":
            return { values: "" };
        case "schedule":
            return { interval_minutes: 60, test_input: "" };
        case "email_trigger":
            return { connection_id: undefined, interval_minutes: 5, test_input: "", test_from: "client@example.com", test_subject: "" };
        case "email_send":
            return { connection_id: undefined, to: "{email_from}", subject: "Re: {email_subject}", body: "", as_reply: true };
        case "text_transform":
            return { operation: "extract_order", value: "{input}", value_mode: "auto", pattern: "", replacement: "", max_chars: 500 };
        case "webhook":
            return { test_input: "" };
        case "manual":
            return { test_input: "" };
        default:
            return {};
    }
}

function toFlowNode(n: WorkflowNode, index: number): Node {
    return {
        id: n.id,
        type: n.type,
        // Горизонтальная цепочка — ноды не переносятся на следующую строку
        position: n.position || {
            x: 80 + index * 320,
            y: 120,
        },
        data: { config: n.config },
    };
}

/** Базовая толщина линии связи: стандартная в React Flow — 1 px, делаем на 0,5 px толще. */
const EDGE_WIDTH = 1.5;
const EDGE_WIDTH_ACTIVE = 3;

/** Стиль связи по типу: tool — пунктир, ветка Condition/Switch — цвет и подпись метки. */
function edgeStyle(kind: "tool" | "branch" | "next", label?: string) {
    if (kind === "tool") return { stroke: "#6366f1", strokeWidth: EDGE_WIDTH, strokeDasharray: "4 3" };
    if (kind === "branch") return { stroke: branchColor(label || ""), strokeWidth: EDGE_WIDTH };
    return { stroke: "#3b82f6", strokeWidth: EDGE_WIDTH };
}

function toFlowEdge(e: WorkflowEdge): Edge {
    const isTool = e.type === "tool";
    const isBranch = !isTool && !!e.condition;
    return {
        id: e.id,
        source: e.from_node,
        target: e.to_node,
        // Явные id handle'ов — без targetHandle React Flow не рисует линию к ноде с id="in"
        sourceHandle: isTool
            ? "out-tool"
            : isBranch
              ? `${BRANCH_HANDLE_PREFIX}${e.condition}`
              : "out-next",
        targetHandle: "in",
        animated: isTool,
        style: edgeStyle(isTool ? "tool" : isBranch ? "branch" : "next", e.condition),
        label: isTool ? "tool" : e.condition,
    };
}

/** Подгоняет граф по центру, когда ноды измерены (иначе fitView считает по нодам без размеров и сдвигает граф). */
function FitViewOnLoad({ nodeCount }: { nodeCount: number }) {
    const { fitView } = useReactFlow();
    const initialized = useNodesInitialized();
    useEffect(() => {
        if (!initialized || nodeCount <= 0) return;
        const t = setTimeout(() => fitView({ padding: 0.2, maxZoom: 1, duration: 300 }), 60);
        return () => clearTimeout(t);
    }, [initialized, nodeCount, fitView]);
    return null;
}

export default function WorkflowEditor() {
    const { id } = useParams();
    const [searchParams, setSearchParams] = useSearchParams();
    const logParam = Number(searchParams.get("log")) || null;   // переход из истории выполнений
    const navigate = useNavigate();
    const isEditing = !!id;

    const [name, setName] = useState("");
    const [description, setDescription] = useState("");
    const [descriptionDraft, setDescriptionDraft] = useState<string | null>(null);   // не null — модалка открыта
    const [nodes, setNodes, onNodesChange] = useNodesState<Node>([]);
    const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);
    const lastConfigEdit = useRef({ id: "", at: 0 });
    /** Отпечаток последнего сохранённого (или загруженного) состояния — для isDirty. */
    const savedFingerprint = useRef<string>(workflowFingerprint("", "", [], []));
    const [leaveDialog, setLeaveDialog] = useState<{ proceed: () => void } | null>(null);
    const { snapshot, reset: resetHistory } = useGraphHistory(nodes, edges, (prevNodes, prevEdges) => {
        setNodes(prevNodes);
        setEdges(prevEdges);
        setSelectedId((current) => (prevNodes.some((n) => n.id === current) ? current : null));
    });
    const isDirty = workflowFingerprint(name, description, nodes, edges) !== savedFingerprint.current;

    const handleNodesChange: typeof onNodesChange = (changes) => {
        if (changes.some((c) => c.type === "remove")) snapshot();
        onNodesChange(changes);
    };
    const handleEdgesChange: typeof onEdgesChange = (changes) => {
        if (changes.some((c) => c.type === "remove")) snapshot();
        onEdgesChange(changes);
    };
    const [selectedId, setSelectedId] = useState<string | null>(null);
    const [isLoading, setIsLoading] = useState(false);
    const [runProgress, setRunProgress] = useState<Record<string, NodeRunState> | null>(null);
    const [isRunning, setIsRunning] = useState(false);
    const [runFinished, setRunFinished] = useState(false);
    // После правки сценария прошлый результат уже не отражает то, что на холсте: убираем зелёные рамки и время у шагов.
    // Положение карточек не учитываем — перетаскивание результат не меняет.
    const graphSignature = useMemo(
        () =>
            JSON.stringify({
                nodes: nodes.map((n) => ({ id: n.id, type: n.type, config: n.data?.config ?? {} })),
                edges: edges.map((e) => [e.id, e.source, e.target, e.sourceHandle ?? null]),
            }),
        [nodes, edges],
    );
    const lastGraphSignature = useRef(graphSignature);
    useEffect(() => {
        if (lastGraphSignature.current === graphSignature) return;
        lastGraphSignature.current = graphSignature;
        if (isRunning) return;
        setRunProgress(null);
        setRunFinished(false);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [graphSignature]);
    const [tourActive, setTourActive] = useState(() => sessionStorage.getItem(TOUR_ACTIVE_KEY) === "1");
    const [welcomeOpen, setWelcomeOpen] = useState(false);
    const meId = useAuth((st) => tourUserKey(st.me?.user));
    // Обучение предлагаем только тем, у кого ещё нет ни одного сценария: «первый чистый сценарий» нового пользователя
    const hasScenarios = useAuth((st) => {
        const w = st.me?.workflows;
        return !!w && w.ai_workflows + w.regular_workflows > 0;
    });
    const pollTimer = useRef<ReturnType<typeof setTimeout>>(undefined);
    const [showLog, setShowLog] = useState(logParam !== null);
    const [showAiChat, setShowAiChat] = useState(false);
    const [isActive, setIsActive] = useState(false);        // сценарий «включён»: слушает Telegram/Webhook/Schedule
    const [isToggling, setIsToggling] = useState(false);
    const [runningExecutionId, setRunningExecutionId] = useState<number | null>(null);
    const [executions, setExecutions] = useState<ExecutionRecord[]>([]);
    const [focusExecutionId, setFocusExecutionId] = useState<number | null>(logParam);
    const idCounter = useRef(0);

    useEffect(() => {
        if (isEditing) {
            loadWorkflow();
            loadExecutions(true);
        } else {
            // новый сценарий всегда выключен: редактор переиспользуется при переходе между маршрутами
            setIsActive(false);
        }
    }, [id]);

    useEffect(() => {
        if (logParam) {
            setFocusExecutionId(logParam);
            setShowLog(true);
            setSelectedId(null);
        }
    }, [logParam]);

    /** resume: при открытии страницы подхватываем ещё идущий запуск (обновление страницы не сбрасывает прогресс). */
    const loadExecutions = async (resume = false) => {
        const { data } = await api.getExecutions(Number(id));
        if (!data) return;
        setExecutions(data);
        const live = data[0];
        if (resume && live?.status === "running" && Date.now() - new Date(live.started_at).getTime() < RESUME_WINDOW_MS) {
            startPolling(live.id);
        }
    };

    const clearLogs = async () => {
        if (!window.confirm(`Удалить запуски этого сценария (${executions.length}) из истории запусков?`)) return;
        const { error } = await api.bulkDeleteExecutions(executions.map((e) => e.id));
        if (error) {
            alert(`Ошибка: ${error}`);
            return;
        }
        setExecutions([]);
        setFocusExecutionId(null);
    };

    const loadWorkflow = async () => {
        const { data } = await api.getWorkflow(Number(id));
        if (data) {
            setName(data.name);
            setDescription(data.description);
            setIsActive(data.is_active);
            const flowNodes = data.nodes.map(toFlowNode);
            setNodes(flowNodes);
            resetHistory();
            // edges после nodes: handles должны успеть смонтироваться
            const mapped = (data.edges || []).map(toFlowEdge);
            requestAnimationFrame(() => {
                setEdges(mapped);
                // фиксируем «чистое» состояние после полной загрузки
                savedFingerprint.current = workflowFingerprint(data.name, data.description, flowNodes, mapped);
            });
        }
    };

    const genId = (type: string) => {
        idCounter.current += 1;
        // id: полное название типа + счётчик (например, condition_5)
        const prefix = type.replace(/_/g, "");
        return `${prefix}_${idCounter.current}`;
    };

    const addNode = (type: string) => {
        snapshot();
        const newId = genId(type);
        const count = nodes.length;
        const newNode: Node = {
            id: newId,
            type,
            position: {
                x: 80 + count * 320,
                y: 120,
            },
            data: { config: defaultConfig(type) },
        };
        setNodes((nds) => [...nds, newNode]);
        setSelectedId(newId);
    };

    /** Связи по ходу запуска: данные «текут» (анимация) от выполненной ноды к следующей, невыбранные ветки тускнеют. */
    const hasListener = nodes.some((n) => LISTENER_TYPES.includes(n.type as string));

    const displayEdges = useMemo(() => {
        if (!runProgress) return edges;
        return edges.map((e) => {
            const from = runProgress[e.source]?.status;
            const to = runProgress[e.target]?.status;
            const targetSkipped = to === "skipped" || (runFinished && !to);
            if (from === "done" && !targetSkipped) {
                return { ...e, animated: true, style: { ...e.style, stroke: "#10b981", strokeWidth: EDGE_WIDTH_ACTIVE } };
            }
            if (from === "skipped" || targetSkipped) {
                return { ...e, animated: false, style: { ...e.style, opacity: 0.25 } };
            }
            return e;
        });
    }, [edges, runProgress, runFinished]);

    const onConnect = useCallback(
        (connection: Connection) => {
            snapshot();
            const handle = connection.sourceHandle || "out-next";
            const isTool = handle === "out-tool";
            const branch = handle.startsWith(BRANCH_HANDLE_PREFIX)
                ? handle.slice(BRANCH_HANDLE_PREFIX.length)
                : undefined;
            setEdges((eds) =>
                addEdge(
                    {
                        ...connection,
                        sourceHandle: handle,
                        targetHandle: connection.targetHandle || "in",
                        animated: isTool,
                        style: edgeStyle(isTool ? "tool" : branch ? "branch" : "next", branch),
                        label: isTool ? "tool" : branch,
                    },
                    eds,
                ),
            );
        },
        [setEdges, snapshot],
    );

    const updateSelectedConfig = (config: Record<string, any>) => {
        if (!selectedId) return;
        // подряд идущие правки одной ноды (набор текста) — одна точка отката
        const now = Date.now();
        if (lastConfigEdit.current.id !== selectedId || now - lastConfigEdit.current.at > 1000) snapshot();
        lastConfigEdit.current = { id: selectedId, at: now };
        setNodes((nds) =>
            nds.map((n) =>
                n.id === selectedId ? { ...n, data: { ...n.data, config } } : n,
            ),
        );
    };

    const deleteSelected = () => {
        if (!selectedId) return;
        snapshot();
        setNodes((nds) => nds.filter((n) => n.id !== selectedId));
        setEdges((eds) =>
            eds.filter(
                (e) => e.source !== selectedId && e.target !== selectedId,
            ),
        );
        setSelectedId(null);
    };

    const selectedNode = nodes.find((n) => n.id === selectedId);

    const startTour = () => {
        sessionStorage.setItem(TOUR_ACTIVE_KEY, "1");
        sessionStorage.removeItem("flowmind.tour.step");
        markTourSeen(meId);
        setWelcomeOpen(false);
        setTourActive(true);
    };
    const stopTour = () => {
        sessionStorage.removeItem(TOUR_ACTIVE_KEY);
        sessionStorage.removeItem("flowmind.tour.step");
        setTourActive(false);
    };

    useEffect(() => {
        if (searchParams.get("tour") === "1") {
            startTour();
            const next = new URLSearchParams(searchParams);
            next.delete("tour");
            setSearchParams(next, { replace: true });
        } else if (!isEditing && !tourSeen(meId) && !hasScenarios && !tourActive) {
            setWelcomeOpen(true);
        }
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [searchParams, isEditing, meId, hasScenarios]);

    const buildPayload = () => ({
        name,
        description,
        nodes: nodes.map(
            (n): WorkflowNode => ({
                id: n.id,
                type: n.type as WorkflowNode["type"],
                config: (n.data?.config as Record<string, any>) || {},
                position: n.position,
            }),
        ),
        edges: edges.map(
            (e): WorkflowEdge => ({
                id: e.id,
                from_node: e.source,
                to_node: e.target,
                type: e.sourceHandle === "out-tool" ? "tool" : "next",
                condition: e.sourceHandle?.startsWith(BRANCH_HANDLE_PREFIX)
                    ? e.sourceHandle.slice(BRANCH_HANDLE_PREFIX.length)
                    : undefined,
            }),
        ),
        is_active: isActive,
    });

    // ── проверка сценария и данные для подсказок ──
    const [connections, setConnections] = useState<ServiceConnection[]>([]);
    useEffect(() => {
        api.getConnections().then(({ data }) => data && setConnections(data));
    }, []);
    const wfNodes = useMemo(
        () => nodes.map((n): WorkflowNode => ({ id: n.id, type: n.type as WorkflowNode["type"], config: (n.data?.config as Record<string, any>) || {} })),
        [nodes],
    );
    const wfEdges = useMemo(
        () =>
            edges.map((e): WorkflowEdge => ({
                id: e.id,
                from_node: e.source,
                to_node: e.target,
                type: e.sourceHandle === "out-tool" ? "tool" : "next",
                condition: e.sourceHandle?.startsWith(BRANCH_HANDLE_PREFIX) ? e.sourceHandle.slice(BRANCH_HANDLE_PREFIX.length) : undefined,
            })),
        [edges],
    );
    // Поля со ссылкой на данные (режим «авто») следуют за шагом, который стоит перед текущим
    useEffect(() => {
        const updates = new Map<string, Record<string, any>>();
        for (const n of wfNodes) {
            const token = defaultRefToken(n.id, wfNodes, wfEdges);
            if (!token) continue;
            const cfg = n.config;
            let next = cfg;
            if (["text_transform", "switch", "keyword_switch"].includes(n.type) && cfg.value_mode === "auto" && cfg.value !== token) {
                next = { ...cfg, value: token };
            }
            if (n.type === "condition" && Array.isArray(cfg.rules) && cfg.rules.some((r: any) => r.mode === "auto" && r.value !== token)) {
                next = { ...cfg, rules: cfg.rules.map((r: any) => (r.mode === "auto" ? { ...r, value: token } : r)) };
            }
            if (next !== cfg) updates.set(n.id, next);
        }
        if (updates.size) {
            setNodes((current) => current.map((n) => (updates.has(n.id) ? { ...n, data: { ...n.data, config: updates.get(n.id) } } : n)));
        }
    }, [wfNodes, wfEdges, setNodes]);
    const stepNames = useMemo(() => buildNames(wfNodes), [wfNodes]);
    /** Результаты проверки показываются только после нажатия «Проверить» (или перед сохранением). */
    const [validatedIssues, setValidatedIssues] = useState<ReturnType<typeof validateWorkflow>>([]);
    const issueMap = useMemo(() => issuesByNode(validatedIssues), [validatedIssues]);
    const lastRun = useMemo(() => executions.find((e) => e.logs && e.logs.length), [executions]);
    const lastOutputs = useMemo(() => Object.fromEntries((lastRun?.logs ?? []).map((l) => [l.node_id, l.output])), [lastRun]);
    const lastInput = String(lastRun?.trigger_data?.input ?? "");
    /** Окно проверки: открыто вручную или перед сохранением (save — можно сохранить, несмотря на ошибки). */
    const [checkDialog, setCheckDialog] = useState<{ beforeSave: boolean } | null>(null);

    const runValidation = useCallback(() => {
        return validateWorkflow(wfNodes, wfEdges, connections);
    }, [wfNodes, wfEdges, connections]);

    // При изменении графа сбрасываем результаты прошлой проверки, чтобы индикаторы не «залипали»
    useEffect(() => {
        setValidatedIssues([]);
    }, [wfNodes, wfEdges, connections]);

    const applyAiGraph = (graph: { nodes: any[]; edges: any[] }) => {
        snapshot();
        setNodes(graph.nodes.map(toFlowNode));
        const mapped = (graph.edges || []).map(toFlowEdge);
        requestAnimationFrame(() => setEdges(mapped));
        setSelectedId(null);
    };

    /** Сохраняет граф; true — успех. Для нового воркфлоу после создания открывает его страницу. */
    const saveWorkflow = async (): Promise<boolean> => {
        setIsLoading(true);
        const payload = buildPayload();
        const { data, error } = isEditing
            ? await api.updateWorkflow(Number(id), payload)
            : await api.createWorkflow(payload);
        setIsLoading(false);
        if (error) {
            alert(`Error: ${error}`);
            return false;
        }
        // считаем текущее состояние сохранённым
        savedFingerprint.current = workflowFingerprint(name, description, nodes, edges);
        if (data && !isEditing) navigate(`/workflow/${data.id}`);
        return true;
    };

    /** Перед уходом со страницы: если есть несохранённые изменения — показать предупреждение. */
    const requestLeave = useCallback(
        (proceed: () => void) => {
            if (!isDirty) {
                proceed();
                return;
            }
            setLeaveDialog({ proceed });
        },
        [isDirty],
    );

    // Предупреждение браузера при закрытии/обновлении вкладки с несохранёнными изменениями
    useEffect(() => {
        if (!isDirty) return;
        const onBeforeUnload = (e: BeforeUnloadEvent) => {
            e.preventDefault();
            e.returnValue = "";
        };
        window.addEventListener("beforeunload", onBeforeUnload);
        return () => window.removeEventListener("beforeunload", onBeforeUnload);
    }, [isDirty]);

    const handleSave = async () => {
        const issues = runValidation();
        setValidatedIssues(issues);
        if (issues.some((i) => i.level === "error")) {
            setCheckDialog({ beforeSave: true });
            return;
        }
        await saveWorkflow();
    };

    useEffect(() => () => clearTimeout(pollTimer.current), []);

    /** Опрос прогресса запуска: ноды на холсте показывают краткий статус по ходу выполнения. */
    const startPolling = (executionId: number) => {
        clearTimeout(pollTimer.current);
        setRunningExecutionId(executionId);
        setRunFinished(false);
        setIsRunning(true);

        const poll = async (attempt: number) => {
            const { data: progress } = await api.getExecutionProgress(executionId);
            if (progress) setRunProgress(progress.nodes as Record<string, NodeRunState>);
            if (progress && progress.status !== "running") {
                setRunFinished(true);
                setIsRunning(false);
                setRunningExecutionId(null);
                await loadExecutions();
                setFocusExecutionId(executionId);
                setShowAiChat(false);
                setShowLog(true);
                return;
            }
            if (attempt > 600) {   // ~5 минут без завершения — перестаём ждать, запуск продолжится на сервере
                setIsRunning(false);
                setRunningExecutionId(null);
                return;
            }
            pollTimer.current = setTimeout(() => poll(attempt + 1), 500);
        };
        poll(0);
    };

    /** Разовый запуск (Run / Тест): сохраняет граф, чтобы выполнялось то, что на холсте; тестовые данные берутся из триггера. */
    const runWorkflow = async () => {
        if (!isEditing) {
            alert("Сначала сохраните сценарий");
            return;
        }
        if (isRunning) return;
        if (!(await saveWorkflow())) return;
        setRunProgress({});
        const { data, error } = await api.executeWorkflowAsync(Number(id), { input: "" });
        if (error || !data) {
            setRunProgress(null);
            return;
        }
        startPolling(data.execution_id);
    };

    const stopRun = async () => {
        if (runningExecutionId) await api.cancelExecution(runningExecutionId);
    };

    /** Запуск/остановка воркфлоу с триггерами: пока он запущен, Telegram/Webhook/Schedule срабатывают. Состояние хранится на сервере. */
    const toggleActive = async () => {
        if (!isEditing) {
            alert("Сначала сохраните сценарий");
            return;
        }
        setIsToggling(true);
        if (isActive || (await saveWorkflow())) {
            const { data, error } = isActive
                ? await api.deactivateWorkflow(Number(id))
                : await api.activateWorkflow(Number(id));
            if (error) alert(`Error: ${error}`);
            else if (data) {
                setIsActive(data.is_active);
            }
        }
        setIsToggling(false);
    };

    return (
        <div className="flex h-screen">
            <EditorSidebar onLeaveRequest={requestLeave} />
            <div className="flex-1 flex flex-col min-w-0">
                <div className="flex items-center justify-between px-6 py-2 border-b border-gray-200 bg-white">
                    <div className="flex items-center gap-3">
                        <input
                            value={name}
                            onChange={(e) => setName(e.target.value)}
                            placeholder="Название сценария"
                            className="text-lg font-bold text-gray-900 border-none outline-none focus:ring-0 bg-transparent"
                        />
                        <button
                            onClick={() => setDescriptionDraft(description)}
                            title="Изменить описание"
                            className="max-w-xs truncate text-sm text-gray-400 hover:text-gray-700 hover:bg-gray-100 rounded px-2 py-1"
                        >
                            {description || "Добавить описание..."}
                        </button>
                    </div>
                    <div className="flex items-center gap-3">
                        {hasListener && (
                            <span
                                className={`flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium ${
                                    isActive ? "bg-emerald-50 text-emerald-700" : "bg-gray-100 text-gray-500"
                                }`}
                                title="Включённый сценарий реагирует только на новые события: сообщения и письма, которые придут после включения"
                            >
                                <span className={`h-2 w-2 rounded-full ${isActive ? "bg-emerald-500 animate-pulse" : "bg-gray-400"}`} />
                                {isActive ? "Включён" : "Выключен"}
                            </span>
                        )}
                        <button
                            onClick={() => {
                                setShowAiChat((v) => !v);
                            }}
                            className={`flex items-center gap-2 px-3 py-1.5 rounded-lg text-sm font-medium border ${
                                showAiChat
                                    ? "border-indigo-300 bg-indigo-50 text-indigo-700"
                                    : "border-gray-200 text-gray-600 hover:bg-gray-50"
                            }`}
                        >
                            <Sparkles className="w-4 h-4" /> ИИ помощник
                        </button>
                        <button
                            onClick={() => setShowLog((v) => !v)}
                            className={`flex items-center gap-2 px-3 py-1.5 rounded-lg text-sm font-medium border ${
                                showLog
                                    ? "border-gray-300 bg-gray-100 text-gray-700"
                                    : "border-gray-200 text-gray-600 hover:bg-gray-50"
                            }`}
                        >
                            <Terminal className="w-4 h-4" /> Журнал
                        </button>
                        <button
                            onClick={() => {
                                const issues = runValidation();
                                setValidatedIssues(issues);
                                setCheckDialog({ beforeSave: false });
                            }}
                            className="flex items-center gap-2 px-3 py-1.5 rounded-lg text-sm font-medium border border-gray-200 text-gray-600 hover:bg-gray-50"
                        >
                            <ShieldCheck className={`w-4 h-4 ${validatedIssues.some((i) => i.level === "error") ? "text-red-500" : validatedIssues.length ? "text-amber-500" : "text-emerald-600"}`} />
                            Проверить
                            {validatedIssues.length > 0 && (
                                <span className={`rounded-full px-1.5 text-[11px] text-white ${validatedIssues.some((i) => i.level === "error") ? "bg-red-500" : "bg-amber-500"}`}>{validatedIssues.length}</span>
                            )}
                        </button>
                        {hasListener ? (
                            <button
                                onClick={toggleActive}
                                disabled={isToggling || !isEditing}
                                className={`flex items-center gap-2 px-4 py-1.5 text-white rounded-lg disabled:opacity-50 text-sm font-medium ${
                                    isActive ? "bg-red-600 hover:bg-red-700" : "bg-green-600 hover:bg-green-700"
                                }`}
                            >
                                {isActive ? <Square className="w-4 h-4" /> : <Play className="w-4 h-4" />}
                                {isActive ? "Выключить" : "Включить"}
                            </button>
                        ) : (
                            <button
                                data-tour="run"
                                onClick={isRunning ? stopRun : runWorkflow}
                                disabled={!isEditing}
                                className={`flex items-center gap-2 px-4 py-1.5 text-white rounded-lg disabled:opacity-50 text-sm font-medium ${
                                    isRunning ? "bg-red-600 hover:bg-red-700" : "bg-green-600 hover:bg-green-700"
                                }`}
                            >
                                {isRunning ? <Square className="w-4 h-4" /> : <Play className="w-4 h-4" />}
                                {isRunning ? "Остановить" : "Запустить"}
                            </button>
                        )}
                        <button
                            data-tour="save"
                            onClick={handleSave}
                            disabled={isLoading}
                            className="flex items-center gap-2 px-4 py-1.5 bg-blue-600 text-white rounded-lg hover:bg-blue-700 text-sm font-medium"
                        >
                            <Save className="w-4 h-4" />{" "}
                            {isLoading ? "Сохранение..." : "Сохранить"}
                        </button>
                    </div>
                </div>

                <NodePalette onAdd={addNode} />

                <div className="flex-1 flex min-h-0">
                    <div className="flex-1 relative" data-tour="canvas">
                        <RunProgressContext.Provider value={runProgress}>
                        <StepNamesContext.Provider value={stepNames}>
                        <StepIssuesContext.Provider value={issueMap}>
                        <ReactFlowProvider>
                            <ReactFlow
                                nodes={nodes}
                                edges={displayEdges}
                                onNodesChange={handleNodesChange}
                                onEdgesChange={handleEdgesChange}
                                onConnect={onConnect}
                                onNodeDragStart={() => snapshot()}
                                isValidConnection={(c) => c.source !== c.target}
                                nodeTypes={nodeTypes}
                                onNodeClick={(_, n) => {
                                    setSelectedId(n.id);
                                    setShowAiChat(false);
                                }}
                                onPaneClick={() => {
                                    setSelectedId(null);
                                    if (runFinished) setRunProgress(null);
                                }}
                                deleteKeyCode={["Backspace", "Delete"]}
                                connectionLineStyle={{ strokeWidth: EDGE_WIDTH }}
                                minZoom={0.1}
                                maxZoom={1.5}
                                proOptions={{ hideAttribution: true }}
                            >
                                <FitViewOnLoad nodeCount={nodes.length} />
                                <Background gap={20} />
                                <Controls />
                                <MiniMap
                                    pannable
                                    zoomable
                                    nodeComponent={MiniMapNode}
                                    nodeColor={(n) => MINIMAP_COLORS[n.type || ""] || "#9ca3af"}
                                    maskColor="rgba(99, 102, 241, 0.08)"
                                    maskStrokeColor="#6366f1"
                                    maskStrokeWidth={1.5}
                                    style={{ width: 200, height: 130 }}
                                    className="!bg-white/90 !rounded-xl !border !border-gray-200 !shadow-lg overflow-hidden"
                                />
                            </ReactFlow>
                        </ReactFlowProvider>
                        </StepIssuesContext.Provider>
                        </StepNamesContext.Provider>
                        </RunProgressContext.Provider>

                        {nodes.length === 0 && (
                            <div className="absolute inset-0 flex items-center justify-center pointer-events-none">
                                <p className="text-gray-400 text-sm">
                                    Добавьте первый шаг: выберите вкладку «Запуск» вверху и нажмите на нужный запуск
                                </p>
                            </div>
                        )}
                    </div>

                    {showAiChat ? (
                        <AiChatPanel
                            getGraph={() => {
                                const p = buildPayload();
                                return { nodes: p.nodes, edges: p.edges };
                            }}
                            onApply={applyAiGraph}
                        />
                    ) : (
                        selectedNode && (
                            <NodeConfigPanel
                                node={{
                                    id: selectedNode.id,
                                    type: selectedNode.type as WorkflowNode["type"],
                                    config:
                                        (selectedNode.data?.config as Record<
                                            string,
                                            any
                                        >) || {},
                                }}
                                workflowId={isEditing ? Number(id) : undefined}
                                onChange={updateSelectedConfig}
                                onDelete={deleteSelected}
                                onClose={() => setSelectedId(null)}
                                allNodes={wfNodes}
                                edges={wfEdges}
                                lastOutputs={lastOutputs}
                                lastInput={lastInput}
                                issues={issueMap[selectedNode.id] ?? []}
                            />
                        )
                    )}
                </div>

                {showLog && (
                    <ChatLogPanel
                        executions={executions}
                        focusId={focusExecutionId}
                        onClear={clearLogs}
                        onClose={() => setShowLog(false)}
                    />
                )}
            </div>

            {descriptionDraft !== null && (
                <div
                    className="fixed inset-0 z-50 flex items-center justify-center bg-black/40"
                    onMouseDown={(e) => e.target === e.currentTarget && setDescriptionDraft(null)}
                >
                    <div className="w-full max-w-lg rounded-xl bg-white p-5 shadow-2xl">
                        <h3 className="text-base font-semibold text-gray-900">Описание сценария</h3>
                        <textarea
                            autoFocus
                            value={descriptionDraft}
                            onChange={(e) => setDescriptionDraft(e.target.value)}
                            onKeyDown={(e) => e.key === "Escape" && setDescriptionDraft(null)}
                            maxLength={1000}
                            rows={6}
                            placeholder="Что делает этот сценарий..."
                            className="mt-3 w-full rounded-lg border border-gray-200 p-3 text-sm outline-none focus:border-blue-400"
                        />
                        <div className="mt-1 text-right text-xs text-gray-400">{descriptionDraft.length}/1000</div>
                        <div className="mt-3 flex justify-end gap-2">
                            <button
                                onClick={() => setDescriptionDraft(null)}
                                className="rounded-lg border border-gray-200 px-4 py-2 text-sm text-gray-600 hover:bg-gray-50"
                            >
                                Отмена
                            </button>
                            <button
                                onClick={() => {
                                    setDescription(descriptionDraft);
                                    setDescriptionDraft(null);
                                }}
                                className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700"
                            >
                                Готово
                            </button>
                        </div>
                    </div>
                </div>
            )}

            {checkDialog && (
                <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-4" onMouseDown={() => setCheckDialog(null)}>
                    <div className="flex max-h-[80vh] w-full max-w-lg flex-col rounded-xl bg-white shadow-2xl" onMouseDown={(e) => e.stopPropagation()}>
                        <div className="flex items-center gap-2 border-b border-gray-100 px-5 py-3">
                            <ShieldCheck className="h-5 w-5 text-blue-600" />
                            <h2 className="text-base font-semibold text-gray-800">Проверка сценария</h2>
                            <button onClick={() => setCheckDialog(null)} className="ml-auto rounded p-1 text-gray-400 hover:bg-gray-50 hover:text-gray-600">
                                <CloseIcon className="h-4 w-4" />
                            </button>
                        </div>
                        <div className="flex-1 space-y-2 overflow-y-auto px-5 py-4">
                            {validatedIssues.length === 0 ? (
                                <p className="text-sm text-emerald-700">Проблем не найдено: все шаги заполнены и соединены.</p>
                            ) : (
                                validatedIssues.map((issue, i) => (
                                    <button
                                        key={i}
                                        disabled={!issue.nodeId}
                                        onClick={() => {
                                            if (!issue.nodeId) return;
                                            setSelectedId(issue.nodeId);
                                            setShowAiChat(false);
                                            setCheckDialog(null);
                                        }}
                                        className={`block w-full rounded-lg border px-3 py-2 text-left ${issue.level === "error" ? "border-red-200 bg-red-50" : "border-amber-200 bg-amber-50"} ${issue.nodeId ? "hover:brightness-95" : "cursor-default"}`}
                                    >
                                        <span className={`block text-xs font-semibold ${issue.level === "error" ? "text-red-700" : "text-amber-800"}`}>
                                            {issue.nodeId ? stepNames[issue.nodeId] : "Сценарий"}
                                        </span>
                                        <span className="block text-xs text-gray-700">{issue.message}</span>
                                        {issue.nodeId && <span className="mt-0.5 block text-[11px] text-blue-600">Перейти к шагу</span>}
                                    </button>
                                ))
                            )}
                        </div>
                        <div className="flex justify-end gap-2 border-t border-gray-100 px-5 py-3">
                            <button onClick={() => setCheckDialog(null)} className="rounded-lg border border-gray-200 px-4 py-1.5 text-sm text-gray-600 hover:bg-gray-50">
                                {checkDialog.beforeSave ? "Исправить" : "Закрыть"}
                            </button>
                            {checkDialog.beforeSave && (
                                <button
                                    onClick={async () => {
                                        setCheckDialog(null);
                                        await saveWorkflow();
                                    }}
                                    className="rounded-lg bg-blue-600 px-4 py-1.5 text-sm font-medium text-white hover:bg-blue-700"
                                >
                                    Всё равно сохранить
                                </button>
                            )}
                        </div>
                    </div>
                </div>
            )}

            <TutorialModal
                open={welcomeOpen}
                mode="welcome"
                onClose={() => {
                    markTourSeen(meId);
                    setWelcomeOpen(false);
                }}
                onStartInteractive={startTour}
            />
            {tourActive && (
                <InteractiveTour
                    onClose={stopTour}
                    onAdvance={(from) => {
                        // После добавления нейросети панель открыта автоматически — сбрасываем выбор,
                        // чтобы шаг «Настройте шаг» ждал явного клика по карточке.
                        if (from === "llm") setSelectedId(null);
                    }}
                    progress={{
                        nodes: nodes.map((n) => ({
                            id: n.id,
                            type: String(n.type),
                            prompt: String((n.data?.config as Record<string, unknown> | undefined)?.prompt ?? ""),
                            testInput: String((n.data?.config as Record<string, unknown> | undefined)?.test_input ?? ""),
                        })),
                        edgesCount: edges.length,
                        selectedType: selectedNode ? String(selectedNode.type) : null,
                        hasRun: runFinished || runProgress !== null,
                        saved: isEditing,
                    }}
                />
            )}

            <ConfirmDialog
                open={!!leaveDialog}
                title="Несохранённые изменения"
                message="В сценарии есть несохранённые изменения. Если выйти сейчас, они будут утеряны."
                confirmLabel="Выйти без сохранения"
                cancelLabel="Остаться"
                onCancel={() => setLeaveDialog(null)}
                onConfirm={() => {
                    const proceed = leaveDialog?.proceed;
                    setLeaveDialog(null);
                    // сбрасываем «грязное» состояние, чтобы beforeunload не сработал повторно
                    savedFingerprint.current = workflowFingerprint(name, description, nodes, edges);
                    proceed?.();
                }}
            />
        </div>
    );
}
