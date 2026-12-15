import { useEffect, useState } from "react";
import { FlaskConical, Loader2, Play, Plus, Trash2, ChevronDown, Save } from "lucide-react";
import { api } from "../../api/client";

type Props = {
    workflowId?: number;
    open: boolean;
    onClose: () => void;
};

type MockRow = { url_contains: string; method: string; status: string; body: string };
type AssertRow = { type: string; node_id: string; path: string; equals: string };

function mocksFromCase(c: any): MockRow[] {
    const list = Array.isArray(c?.mocks) ? c.mocks : [];
    return list.map((m: any) => ({
        url_contains: m?.match?.url_contains || m?.match?.url_equals || "",
        method: m?.match?.method || "GET",
        status: String(m?.response?.status ?? m?.response?.status_code ?? 200),
        body:
            typeof m?.response?.body === "string"
                ? m.response.body
                : JSON.stringify(m?.response?.body ?? m?.response?.json ?? {}, null, 0),
    }));
}

function assertsFromCase(c: any): AssertRow[] {
    const list = Array.isArray(c?.assertions) ? c.assertions : [];
    return list.map((a: any) => ({
        type: a?.type || (a?.node_id ? "node" : "status"),
        node_id: a?.node_id || "",
        path: a?.path || "",
        equals: a?.equals != null ? String(a.equals) : a?.expected != null ? String(a.expected) : "",
    }));
}

function toMocksPayload(rows: MockRow[]) {
    return rows
        .filter((r) => r.url_contains.trim())
        .map((r) => {
            let body: unknown = r.body;
            try {
                body = r.body.trim() ? JSON.parse(r.body) : {};
            } catch {
                body = r.body;
            }
            return {
                match: { url_contains: r.url_contains.trim(), method: r.method || "GET" },
                response: { status: Number(r.status) || 200, body },
            };
        });
}

function toAssertsPayload(rows: AssertRow[]) {
    return rows
        .filter((r) => r.type === "status" || r.node_id.trim())
        .map((r) => {
            if (r.type === "status") {
                return { type: "status", equals: r.equals || "success" };
            }
            let equals: unknown = r.equals;
            if (equals === "true") equals = true;
            else if (equals === "false") equals = false;
            else if (equals !== "" && !Number.isNaN(Number(equals)) && String(Number(equals)) === equals) {
                equals = Number(equals);
            }
            return {
                type: "node",
                node_id: r.node_id.trim(),
                path: r.path || undefined,
                equals,
            };
        });
}

/** Testing Engine panel: list + form editor for mocks/assertions. */
export default function TestCasesPanel({ workflowId, open, onClose }: Props) {
    const [items, setItems] = useState<any[]>([]);
    const [busy, setBusy] = useState(false);
    const [message, setMessage] = useState<string | null>(null);
    const [editId, setEditId] = useState<string | null>(null);
    const [name, setName] = useState("");
    const [inputText, setInputText] = useState("test");
    const [mocks, setMocks] = useState<MockRow[]>([]);
    const [asserts, setAsserts] = useState<AssertRow[]>([{ type: "status", node_id: "", path: "", equals: "success" }]);

    const load = async () => {
        if (!workflowId) return;
        const { data } = await api.listTestCases(workflowId);
        setItems(data?.items || []);
    };

    useEffect(() => {
        if (open && workflowId) load();
    }, [open, workflowId]);

    if (!open) return null;

    const openEdit = (c: any) => {
        setEditId(c.id);
        setName(c.name || "");
        setInputText(String(c.trigger_data?.input ?? "test"));
        setMocks(mocksFromCase(c).length ? mocksFromCase(c) : []);
        setAsserts(assertsFromCase(c).length ? assertsFromCase(c) : [{ type: "status", node_id: "", path: "", equals: "success" }]);
    };

    const addDefault = async () => {
        if (!workflowId) return;
        setBusy(true);
        setMessage(null);
        const { data, error } = await api.createTestCase(workflowId, {
            name: `Case ${items.length + 1}`,
            trigger_data: { input: "test" },
            mocks: [],
            assertions: [{ type: "status", equals: "success" }],
        });
        setBusy(false);
        if (error) setMessage(String(error));
        else {
            await load();
            if (data?.id) openEdit(data);
        }
    };

    const saveEdit = async () => {
        if (!workflowId || !editId) return;
        setBusy(true);
        setMessage(null);
        const { error } = await api.updateTestCase(workflowId, editId, {
            name: name || "Test case",
            trigger_data: { input: inputText },
            mocks: toMocksPayload(mocks),
            assertions: toAssertsPayload(asserts),
        });
        setBusy(false);
        if (error) setMessage(String(error));
        else {
            setMessage("Сохранено");
            await load();
        }
    };

    const remove = async (id: string) => {
        if (!workflowId) return;
        setBusy(true);
        const { error } = await api.deleteTestCase(workflowId, id);
        setBusy(false);
        if (error) setMessage(String(error));
        else {
            if (editId === id) setEditId(null);
            await load();
        }
    };

    const runOne = async (id: string) => {
        if (!workflowId) return;
        setBusy(true);
        setMessage(null);
        const { data, error } = await api.runTestCase(workflowId, id);
        setBusy(false);
        if (error) setMessage(String(error));
        else {
            setMessage(data?.passed ? "Пройден" : `Провален: ${JSON.stringify(data?.assertions || data?.error || "")}`);
            await load();
        }
    };

    const runAll = async () => {
        if (!workflowId) return;
        setBusy(true);
        setMessage(null);
        const { data, error } = await api.runAllTestCases(workflowId);
        setBusy(false);
        if (error) setMessage(String(error));
        else setMessage(`Итого: ${data?.passed}/${data?.total} passed`);
        await load();
    };

    const editing = items.find((c) => c.id === editId);

    return (
        <div className="fixed inset-y-0 right-0 z-40 flex w-full max-w-lg flex-col border-l border-gray-200 bg-white shadow-xl">
            <div className="flex items-center justify-between border-b px-4 py-3">
                <div className="flex items-center gap-2 text-sm font-semibold text-gray-800">
                    <FlaskConical className="h-4 w-4 text-emerald-600" />
                    Тест-кейсы
                </div>
                <button type="button" onClick={onClose} className="text-sm text-gray-500 hover:text-gray-800">
                    Закрыть
                </button>
            </div>
            <div className="flex flex-wrap gap-2 border-b px-4 py-2">
                <button
                    type="button"
                    disabled={!workflowId || busy}
                    onClick={addDefault}
                    className="flex items-center gap-1 rounded-lg bg-gray-100 px-2.5 py-1.5 text-xs font-medium text-gray-700 hover:bg-gray-200 disabled:opacity-50"
                >
                    <Plus className="h-3.5 w-3.5" /> Добавить
                </button>
                <button
                    type="button"
                    disabled={!workflowId || busy || items.length === 0}
                    onClick={runAll}
                    className="flex items-center gap-1 rounded-lg bg-emerald-600 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
                >
                    {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
                    Все
                </button>
            </div>
            {message && <p className="border-b bg-gray-50 px-4 py-2 text-xs text-gray-600 break-all">{message}</p>}
            <div className="min-h-0 flex-1 space-y-2 overflow-auto p-3">
                {!workflowId && <p className="text-xs text-gray-400">Сначала сохраните сценарий.</p>}
                {items.map((c) => {
                    const openCase = editId === c.id;
                    return (
                        <div key={c.id} className="rounded-lg border border-gray-200">
                            <div className="flex items-center gap-2 p-3">
                                <button
                                    type="button"
                                    className="flex min-w-0 flex-1 items-center gap-2 text-left"
                                    onClick={() => (openCase ? setEditId(null) : openEdit(c))}
                                >
                                    <ChevronDown className={`h-3.5 w-3.5 text-gray-400 transition ${openCase ? "" : "-rotate-90"}`} />
                                    <div className="min-w-0">
                                        <p className="truncate text-sm font-medium text-gray-800">{c.name}</p>
                                        <p className="text-[11px] text-gray-400">
                                            {c.last_result?.passed === true
                                                ? "last: OK"
                                                : c.last_result?.passed === false
                                                  ? "last: FAIL"
                                                  : "не запускался"}
                                        </p>
                                    </div>
                                </button>
                                <button
                                    type="button"
                                    disabled={busy}
                                    onClick={() => runOne(c.id)}
                                    className="rounded-md bg-emerald-50 px-2 py-1 text-xs text-emerald-700 hover:bg-emerald-100"
                                >
                                    Run
                                </button>
                                <button
                                    type="button"
                                    disabled={busy}
                                    onClick={() => remove(c.id)}
                                    className="rounded p-1 text-gray-400 hover:bg-red-50 hover:text-red-600"
                                >
                                    <Trash2 className="h-3.5 w-3.5" />
                                </button>
                            </div>
                            {openCase && editing && (
                                <div className="space-y-3 border-t border-gray-100 bg-gray-50 p-3">
                                    <div>
                                        <label className="mb-1 block text-[11px] font-medium text-gray-500">Имя</label>
                                        <input value={name} onChange={(e) => setName(e.target.value)} className="w-full rounded border border-gray-300 px-2 py-1 text-xs" />
                                    </div>
                                    <div>
                                        <label className="mb-1 block text-[11px] font-medium text-gray-500">trigger input</label>
                                        <input value={inputText} onChange={(e) => setInputText(e.target.value)} className="w-full rounded border border-gray-300 px-2 py-1 text-xs" />
                                    </div>
                                    <div>
                                        <div className="mb-1 flex items-center justify-between">
                                            <label className="text-[11px] font-medium text-gray-500">HTTP mocks</label>
                                            <button
                                                type="button"
                                                className="text-[11px] text-indigo-600"
                                                onClick={() =>
                                                    setMocks([...mocks, { url_contains: "/api", method: "GET", status: "200", body: "{}" }])
                                                }
                                            >
                                                + mock
                                            </button>
                                        </div>
                                        {mocks.map((m, i) => (
                                            <div key={i} className="mb-2 space-y-1 rounded border border-gray-200 bg-white p-2">
                                                <div className="flex gap-1">
                                                    <input
                                                        value={m.url_contains}
                                                        onChange={(e) => {
                                                            const n = [...mocks];
                                                            n[i] = { ...m, url_contains: e.target.value };
                                                            setMocks(n);
                                                        }}
                                                        placeholder="url contains"
                                                        className="min-w-0 flex-1 rounded border border-gray-300 px-1.5 py-1 text-[11px]"
                                                    />
                                                    <select
                                                        value={m.method}
                                                        onChange={(e) => {
                                                            const n = [...mocks];
                                                            n[i] = { ...m, method: e.target.value };
                                                            setMocks(n);
                                                        }}
                                                        className="rounded border border-gray-300 text-[11px]"
                                                    >
                                                        <option>GET</option>
                                                        <option>POST</option>
                                                    </select>
                                                    <input
                                                        value={m.status}
                                                        onChange={(e) => {
                                                            const n = [...mocks];
                                                            n[i] = { ...m, status: e.target.value };
                                                            setMocks(n);
                                                        }}
                                                        className="w-14 rounded border border-gray-300 px-1.5 py-1 text-[11px]"
                                                        placeholder="200"
                                                    />
                                                    <button type="button" onClick={() => setMocks(mocks.filter((_, j) => j !== i))} className="text-gray-400 hover:text-red-600">
                                                        <Trash2 className="h-3.5 w-3.5" />
                                                    </button>
                                                </div>
                                                <textarea
                                                    value={m.body}
                                                    onChange={(e) => {
                                                        const n = [...mocks];
                                                        n[i] = { ...m, body: e.target.value };
                                                        setMocks(n);
                                                    }}
                                                    rows={2}
                                                    className="w-full rounded border border-gray-300 px-1.5 py-1 font-mono text-[11px]"
                                                    placeholder='{"ok":true}'
                                                />
                                            </div>
                                        ))}
                                    </div>
                                    <div>
                                        <div className="mb-1 flex items-center justify-between">
                                            <label className="text-[11px] font-medium text-gray-500">Assertions</label>
                                            <button
                                                type="button"
                                                className="text-[11px] text-indigo-600"
                                                onClick={() =>
                                                    setAsserts([...asserts, { type: "node", node_id: "", path: "", equals: "" }])
                                                }
                                            >
                                                + assert
                                            </button>
                                        </div>
                                        {asserts.map((a, i) => (
                                            <div key={i} className="mb-2 flex flex-wrap items-center gap-1 rounded border border-gray-200 bg-white p-2">
                                                <select
                                                    value={a.type}
                                                    onChange={(e) => {
                                                        const n = [...asserts];
                                                        n[i] = { ...a, type: e.target.value };
                                                        setAsserts(n);
                                                    }}
                                                    className="rounded border border-gray-300 text-[11px]"
                                                >
                                                    <option value="status">status</option>
                                                    <option value="node">node</option>
                                                </select>
                                                {a.type === "node" && (
                                                    <>
                                                        <input
                                                            value={a.node_id}
                                                            onChange={(e) => {
                                                                const n = [...asserts];
                                                                n[i] = { ...a, node_id: e.target.value };
                                                                setAsserts(n);
                                                            }}
                                                            placeholder="node_id"
                                                            className="w-24 rounded border border-gray-300 px-1.5 py-1 text-[11px]"
                                                        />
                                                        <input
                                                            value={a.path}
                                                            onChange={(e) => {
                                                                const n = [...asserts];
                                                                n[i] = { ...a, path: e.target.value };
                                                                setAsserts(n);
                                                            }}
                                                            placeholder="path e.g. json.id"
                                                            className="w-28 rounded border border-gray-300 px-1.5 py-1 text-[11px]"
                                                        />
                                                    </>
                                                )}
                                                <input
                                                    value={a.equals}
                                                    onChange={(e) => {
                                                        const n = [...asserts];
                                                        n[i] = { ...a, equals: e.target.value };
                                                        setAsserts(n);
                                                    }}
                                                    placeholder="equals"
                                                    className="min-w-0 flex-1 rounded border border-gray-300 px-1.5 py-1 text-[11px]"
                                                />
                                                <button type="button" onClick={() => setAsserts(asserts.filter((_, j) => j !== i))} className="text-gray-400 hover:text-red-600">
                                                    <Trash2 className="h-3.5 w-3.5" />
                                                </button>
                                            </div>
                                        ))}
                                    </div>
                                    <button
                                        type="button"
                                        disabled={busy}
                                        onClick={saveEdit}
                                        className="flex items-center gap-1 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
                                    >
                                        <Save className="h-3.5 w-3.5" /> Сохранить кейс
                                    </button>
                                </div>
                            )}
                        </div>
                    );
                })}
                {workflowId && items.length === 0 && (
                    <p className="text-xs text-gray-400">Нет тест-кейсов. Добавьте первый.</p>
                )}
            </div>
        </div>
    );
}
