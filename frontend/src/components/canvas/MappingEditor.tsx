import { useMemo } from "react";
import { Plus, Trash2 } from "lucide-react";

export type MappingRow = {
    target: string;
    source?: string;
    expression?: string;
    mode?: "source" | "expression";
};

type Props = {
    value: MappingRow[] | Record<string, unknown> | string | undefined;
    onChange: (rows: MappingRow[]) => void;
    label?: string;
    hint?: string;
    className?: string;
    /** Подсказки источников: "{input}", "{http_1.json}" ... */
    suggestions?: string[];
    /** Пути из sample/schema для «drag-like» клика */
    schemaPaths?: string[];
};

function toRows(value: Props["value"]): MappingRow[] {
    if (!value) return [];
    if (Array.isArray(value)) {
        return value
            .filter((x) => x && typeof x === "object")
            .map((x: any) => ({
                target: String(x.target || x.key || ""),
                source: x.source != null ? String(x.source) : x.value != null ? String(x.value) : "",
                expression: x.expression != null ? String(x.expression) : "",
                mode: x.expression ? "expression" : "source",
            }));
    }
    if (typeof value === "object") {
        return Object.entries(value).map(([target, src]) => ({
            target,
            source: typeof src === "string" ? src : JSON.stringify(src),
            mode: "source" as const,
        }));
    }
    if (typeof value === "string" && value.trim()) {
        try {
            return toRows(JSON.parse(value));
        } catch {
            return [];
        }
    }
    return [];
}

/** Построчный Mapping Editor: target ← source|{expr}. Тот же контракт, что apply_mapping на backend. */
export default function MappingEditor({ value, onChange, label = "Mapping", hint, className, suggestions = [], schemaPaths = [] }: Props) {
    const rows = useMemo(() => toRows(value), [value]);

    const update = (next: MappingRow[]) => onChange(next);

    const setRow = (i: number, patch: Partial<MappingRow>) => {
        const next = rows.map((r, idx) => (idx === i ? { ...r, ...patch } : r));
        update(next);
    };

    return (
        <div className={className}>
            <div className="mb-1 flex items-center justify-between">
                <label className="text-xs font-medium text-gray-600">{label}</label>
                <button
                    type="button"
                    onClick={() => update([...rows, { target: "", source: "", mode: "source" }])}
                    className="flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] text-indigo-600 hover:bg-indigo-50"
                >
                    <Plus className="h-3 w-3" /> поле
                </button>
            </div>
            {schemaPaths.length > 0 && (
                <div className="mb-2 flex max-h-20 flex-wrap gap-1 overflow-auto">
                    {schemaPaths.slice(0, 40).map((path) => (
                        <button
                            key={path}
                            type="button"
                            title={"Добавить source " + path}
                            onClick={() => {
                                const leaf = path.replace(/^\{/, "").replace(/\}$/, "").split(".").pop() || "field";
                                update([...rows, { target: leaf, source: path, mode: "source" }]);
                            }}
                            className="rounded-full border border-indigo-100 bg-indigo-50 px-2 py-0.5 font-mono text-[10px] text-indigo-700 hover:bg-indigo-100"
                        >
                            {path}
                        </button>
                    ))}
                </div>
            )}
            {rows.length === 0 && (
                <p className="mb-2 text-[11px] text-gray-400">Нет полей. Добавьте target ← {"{node.field}"}.</p>
            )}
            <div className="space-y-2">
                {rows.map((row, i) => (
                    <div key={i} className="flex flex-wrap items-center gap-1.5 rounded-lg border border-gray-200 bg-gray-50 p-2">
                        <input
                            value={row.target}
                            onChange={(e) => setRow(i, { target: e.target.value })}
                            placeholder="target"
                            className="w-[28%] min-w-[80px] rounded border border-gray-300 px-2 py-1 text-xs"
                        />
                        <span className="text-xs text-gray-400">←</span>
                        <select
                            value={row.mode || "source"}
                            onChange={(e) => setRow(i, { mode: e.target.value as "source" | "expression" })}
                            className="rounded border border-gray-300 px-1 py-1 text-[11px]"
                        >
                            <option value="source">source</option>
                            <option value="expression">expr</option>
                        </select>
                        <input
                            value={(row.mode === "expression" ? row.expression : row.source) || ""}
                            onChange={(e) =>
                                setRow(
                                    i,
                                    row.mode === "expression"
                                        ? { expression: e.target.value }
                                        : { source: e.target.value }
                                )
                            }
                            list={row.mode === "expression" ? undefined : "mapping-src-suggestions"}
                            placeholder={row.mode === "expression" ? "len(input) > 0" : "{input} или {http_1.json.id}"}
                            className="min-w-0 flex-1 rounded border border-gray-300 px-2 py-1 font-mono text-xs"
                        />
                        <button
                            type="button"
                            onClick={() => update(rows.filter((_, j) => j !== i))}
                            className="rounded p-1 text-gray-400 hover:bg-red-50 hover:text-red-600"
                            title="Удалить"
                        >
                            <Trash2 className="h-3.5 w-3.5" />
                        </button>
                    </div>
                ))}
            </div>
            {hint && <p className="mt-1 text-[11px] text-gray-400">{hint}</p>}
            {suggestions.length > 0 && (
                <datalist id="mapping-src-suggestions">
                    {suggestions.map((s) => (
                        <option key={s} value={s} />
                    ))}
                </datalist>
            )}
        </div>
    );
}

/** Serialize rows back to list form expected by backend apply_mapping. */
export function mappingRowsToPayload(rows: MappingRow[]): Array<{ target: string; source?: string; expression?: string }> {
    return rows
        .filter((r) => r.target.trim())
        .map((r) => {
            if (r.mode === "expression" && r.expression) {
                return { target: r.target.trim(), expression: r.expression };
            }
            return { target: r.target.trim(), source: r.source || "" };
        });
}
