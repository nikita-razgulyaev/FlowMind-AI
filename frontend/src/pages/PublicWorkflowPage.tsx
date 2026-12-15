import { useEffect, useMemo, useState } from "react";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { Background, Controls, MiniMap, ReactFlow } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Copy, Eye, Globe, Link2, Loader2, Lock, Pencil } from "lucide-react";
import { api } from "../api/client";
import type { PublicWorkflow } from "../types/collab";
import type { WorkflowEdge, WorkflowNode } from "../types/workflow";
import { nodeTypes, toFlowEdge, toFlowNode } from "./WorkflowEditor";
import { MINIMAP_COLORS } from "../components/canvas/CanvasNode";
import { timeAgo } from "../utils/timeAgo";

/** Просмотр сценария по ID или ссылке: только чтение. Править вместе можно после одобрения владельца. */
export default function PublicWorkflowPage() {
    const { publicId = "" } = useParams();
    const [params] = useSearchParams();
    const key = params.get("key");
    const navigate = useNavigate();
    const location = useLocation();
    const [wf, setWf] = useState<PublicWorkflow | null>(null);
    const [error, setError] = useState<{ text: string; code?: string } | null>(null);
    const [busy, setBusy] = useState(false);
    const [asking, setAsking] = useState(false);
    const [message, setMessage] = useState("");
    const [notice, setNotice] = useState<string | null>(null);

    const load = async () => {
        const { data, error: err, code } = await api.getPublicWorkflow(publicId, key);
        if (err) setError({ text: String(err), code });
        else setWf(data);
    };

    useEffect(() => {
        setWf(null);
        setError(null);
        load();
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [publicId, key]);

    const flow = useMemo(() => {
        if (!wf) return { nodes: [], edges: [] };
        return {
            nodes: wf.nodes.map((n, i) => ({ ...toFlowNode(n as unknown as WorkflowNode, i), draggable: false, selectable: false })),
            edges: wf.edges.map((e) => toFlowEdge(e as unknown as WorkflowEdge)),
        };
    }, [wf]);

    const goLogin = <Link to="/login" state={{ from: location.pathname + location.search }} className="font-medium text-indigo-700 hover:underline">Войдите</Link>;

    const copyToMe = async () => {
        setBusy(true);
        const { data, error: err } = await api.forkPublicWorkflow(publicId, key);
        setBusy(false);
        if (err) setNotice(String(err));
        else navigate(`/workflow/${data.id}`);
    };

    const askAccess = async () => {
        setBusy(true);
        const { error: err } = await api.requestEditAccess(publicId, key, message.trim());
        setBusy(false);
        if (err) {
            setNotice(String(err));
            return;
        }
        setAsking(false);
        setNotice(null);
        await load();
    };

    if (error) {
        return (
            <div className="flex min-h-screen items-center justify-center bg-gray-50 p-6">
                <div className="max-w-md rounded-2xl border border-gray-200 bg-white p-8 text-center">
                    <Lock className="mx-auto mb-3 h-8 w-8 text-gray-400" />
                    <h1 className="text-lg font-semibold text-gray-900">{error.code === "no_commits" ? "Пока нечего показывать" : "Сценарий не найден"}</h1>
                    <p className="mt-2 text-sm text-gray-500">{error.text}</p>
                    <p className="mt-2 text-xs text-gray-400">Если у сценария закрытый доступ, нужна актуальная ссылка: владелец мог её обновить.</p>
                    <Link to="/" className="mt-5 inline-block text-sm font-medium text-indigo-700 hover:underline">На главную</Link>
                </div>
            </div>
        );
    }
    if (!wf) return <div className="flex min-h-screen items-center justify-center"><Loader2 className="h-6 w-6 animate-spin text-gray-400" /></div>;

    const canEdit = wf.my_role === "owner" || wf.my_role === "editor";
    const VisIcon = wf.visibility === "public" ? Globe : wf.visibility === "link" ? Link2 : Lock;

    return (
        <div className="flex h-screen flex-col bg-gray-50">
            <header className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-gray-200 bg-white px-5 py-3">
                <div className="min-w-[14rem] flex-1">
                    <div className="flex items-center gap-2">
                        <h1 className="truncate text-lg font-bold text-gray-900">{wf.name}</h1>
                        <span className="flex items-center gap-1 rounded-full bg-gray-100 px-2 py-0.5 text-[11px] font-medium text-gray-600"><Eye className="h-3 w-3" /> Только просмотр</span>
                        <span className="flex items-center gap-1 rounded-full bg-gray-100 px-2 py-0.5 text-[11px] text-gray-600"><VisIcon className="h-3 w-3" /> {wf.visibility === "public" ? "Публичный" : wf.visibility === "link" ? "По ссылке" : "Закрытый"}</span>
                    </div>
                    <p className="mt-0.5 truncate text-xs text-gray-500">
                        {wf.owner ? `${wf.owner} · ` : ""}версия №{wf.version.number} «{wf.version.message}» · {timeAgo(wf.version.created_at)}
                        {wf.description ? ` · ${wf.description}` : ""}
                    </p>
                </div>
                <div className="flex items-center gap-2">
                    {canEdit ? (
                        <Link to={`/workflow/${wf.workflow_id}`} className="flex h-9 items-center gap-2 rounded-lg bg-indigo-600 px-4 text-sm font-semibold text-white hover:bg-indigo-700">
                            <Pencil className="h-4 w-4" /> Открыть в редакторе
                        </Link>
                    ) : wf.signed_in ? (
                        <>
                            {wf.request_status === "pending" ? (
                                <span className="rounded-lg bg-amber-50 px-3 py-2 text-xs font-medium text-amber-800">Запрос отправлен — ждём решения владельца</span>
                            ) : (
                                <button type="button" onClick={() => setAsking(true)} className="flex h-9 items-center gap-2 rounded-lg border border-gray-300 bg-white px-4 text-sm font-medium text-gray-800 hover:bg-gray-50">
                                    <Pencil className="h-4 w-4" /> {wf.request_status === "denied" ? "Запросить снова" : "Запросить доступ к редактированию"}
                                </button>
                            )}
                            <button type="button" onClick={copyToMe} disabled={busy} className="flex h-9 items-center gap-2 rounded-lg bg-gray-900 px-4 text-sm font-semibold text-white hover:bg-black disabled:opacity-60">
                                <Copy className="h-4 w-4" /> Скопировать себе
                            </button>
                        </>
                    ) : (
                        <p className="text-sm text-gray-600">{goLogin}, чтобы копировать сценарий или запросить доступ к редактированию</p>
                    )}
                </div>
            </header>

            {wf.request_status === "denied" && <p className="bg-red-50 px-5 py-2 text-xs text-red-700">Владелец отклонил прошлый запрос. Можно написать ему и запросить доступ ещё раз.</p>}
            {notice && <p role="alert" className="bg-red-50 px-5 py-2 text-xs text-red-700">{notice}</p>}

            {asking && (
                <div className="border-b border-gray-200 bg-white px-5 py-3">
                    <p className="text-sm text-gray-700">Владелец получит запрос и решит, пускать ли вас к редактированию. Расскажите, зачем вам доступ (по желанию):</p>
                    <div className="mt-2 flex gap-2">
                        <input autoFocus value={message} onChange={(e) => setMessage(e.target.value)} maxLength={500} placeholder="Например: хочу добавить ответ на частый вопрос"
                            onKeyDown={(e) => e.key === "Enter" && askAccess()} className="min-w-0 flex-1 rounded-lg border border-gray-300 px-3 py-1.5 text-sm" />
                        <button type="button" onClick={askAccess} disabled={busy} className="rounded-lg bg-indigo-600 px-4 py-1.5 text-sm font-medium text-white disabled:opacity-60">Отправить запрос</button>
                        <button type="button" onClick={() => setAsking(false)} className="rounded-lg px-3 py-1.5 text-sm text-gray-600 hover:bg-gray-100">Отмена</button>
                    </div>
                </div>
            )}

            <div className="min-h-0 flex-1" data-testid="public-canvas">
                <ReactFlow
                    nodes={flow.nodes}
                    edges={flow.edges}
                    nodeTypes={nodeTypes}
                    nodesDraggable={false}
                    nodesConnectable={false}
                    elementsSelectable={false}
                    fitView
                    proOptions={{ hideAttribution: true }}
                >
                    <Background gap={20} />
                    <Controls showInteractive={false} />
                    <MiniMap pannable zoomable nodeColor={(n) => MINIMAP_COLORS[n.type ?? ""] ?? "#94a3b8"} />
                </ReactFlow>
            </div>
        </div>
    );
}
