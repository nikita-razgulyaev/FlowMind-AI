import { useEffect, useRef, useState } from "react";
import { Loader2, Package, Plus, X } from "lucide-react";
import { api } from "../../api/client";

type Props = {
    open: boolean;
    onClose: () => void;
    /** Добавить в сценарий шаг «Расширение» с выбранным действием */
    onUse?: (slug: string, action: string) => void;
};

interface PackageAction {
    key: string;
    name?: string;
    description?: string;
}

interface MarketPackage {
    slug: string;
    name: string;
    version?: string;
    actions?: PackageAction[];
}

/** Каталог расширений: готовые наборы действий для внешних сервисов. Кнопка «Добавить» кладёт настроенный шаг на холст. */
export default function MarketplacePanel({ open, onClose, onUse }: Props) {
    const [items, setItems] = useState<MarketPackage[]>([]);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<string | null>(null);
    // Редактор передаёт новую функцию на каждый рендер: держим её в ref, чтобы не перезагружать каталог при каждом обновлении
    const onCloseRef = useRef(onClose);
    onCloseRef.current = onClose;

    useEffect(() => {
        if (!open) return;
        let cancelled = false;
        (async () => {
            setBusy(true);
            setError(null);
            const { data, error: err } = await api.listMarketplacePackages();
            if (cancelled) return;
            setBusy(false);
            if (err) setError(String(err));
            else setItems(data?.items || []);
        })();
        const onKey = (e: KeyboardEvent) => {
            if (e.key === "Escape") onCloseRef.current();
        };
        document.addEventListener("keydown", onKey);
        return () => {
            cancelled = true;
            document.removeEventListener("keydown", onKey);
        };
    }, [open]);

    if (!open) return null;

    return (
        <aside
            role="dialog"
            aria-label="Расширения"
            className="fixed inset-y-0 right-0 z-40 flex w-full max-w-md flex-col border-l border-gray-200 bg-white shadow-xl"
        >
            <div className="flex items-center justify-between border-b px-4 py-3">
                <div className="flex items-center gap-2 text-sm font-semibold text-gray-800">
                    <Package className="h-4 w-4 text-teal-600" />
                    Расширения
                </div>
                <button
                    type="button"
                    onClick={onClose}
                    aria-label="Закрыть"
                    className="rounded p-1 text-gray-500 hover:bg-gray-100 hover:text-gray-800"
                >
                    <X className="h-4 w-4" />
                </button>
            </div>
            <p className="border-b px-4 py-2 text-xs text-gray-500">
                Готовые действия для внешних сервисов. Нажмите «Добавить», и шаг появится на холсте уже настроенным на это действие.
            </p>
            {error && <p className="border-b bg-red-50 px-4 py-2 text-xs text-red-700">{error}</p>}
            <div className="min-h-0 flex-1 space-y-3 overflow-auto p-3">
                {busy && items.length === 0 && (
                    <div className="flex justify-center py-6">
                        <Loader2 className="h-5 w-5 animate-spin text-gray-400" />
                    </div>
                )}
                {items.map((p) => (
                    <section key={p.slug} className="rounded-lg border border-gray-200 p-3">
                        <div className="flex items-baseline justify-between gap-2">
                            <h3 className="text-sm font-semibold text-gray-800">{p.name}</h3>
                            {p.version && <span className="text-[11px] text-gray-400">v{p.version}</span>}
                        </div>
                        <ul className="mt-2 divide-y divide-gray-100">
                            {(p.actions || []).map((a) => (
                                <li key={a.key} className="flex items-start justify-between gap-3 py-2">
                                    <span className="min-w-0">
                                        <span className="block text-sm text-gray-800">{a.name || a.key}</span>
                                        {a.description && <span className="block text-xs leading-snug text-gray-500">{a.description}</span>}
                                    </span>
                                    <button
                                        type="button"
                                        onClick={() => onUse?.(p.slug, a.key)}
                                        className="flex shrink-0 items-center gap-1 rounded-md bg-teal-50 px-2.5 py-1 text-xs font-medium text-teal-800 hover:bg-teal-100"
                                    >
                                        <Plus className="h-3.5 w-3.5" /> Добавить
                                    </button>
                                </li>
                            ))}
                        </ul>
                    </section>
                ))}
                {!busy && !error && items.length === 0 && <p className="text-sm text-gray-400">Расширений пока нет.</p>}
            </div>
        </aside>
    );
}
