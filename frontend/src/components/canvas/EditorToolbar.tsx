import { useEffect, useRef, useState, type ReactNode } from "react";
import {
    Braces,
    GitBranch,
    Globe,
    Link2,
    Lock,
    Share2,
    FileText,
    Download,
    FlaskConical,
    History,
    ListChecks,
    MoreHorizontal,
    Play,
    Save,
    ShieldCheck,
    Sparkles,
    Square,
    Store,
    Terminal,
    Upload,
} from "lucide-react";

export type ToolPanel = "simple" | "variables" | "versions" | "tests" | "marketplace" | "share";

export interface EditorToolbarProps {
    name: string;
    onNameChange: (value: string) => void;
    description: string;
    onEditDescription: () => void;
    isEditing: boolean;
    isDirty: boolean;
    isSaving: boolean;
    onSave: () => void;
    /** Сценарий с триггером-слушателем (Telegram, почта): вместо «Запустить» — «Включить/Выключить» */
    hasListener: boolean;
    isActive: boolean;
    isToggling: boolean;
    onToggleActive: () => void;
    isRunning: boolean;
    onRun: () => void;
    onStop: () => void;
    checkLevel: "ok" | "warning" | "error";
    checkCount: number;
    onCheck: () => void;
    showAiChat: boolean;
    onToggleAiChat: () => void;
    showLog: boolean;
    onToggleLog: () => void;
    onOpenPanel: (panel: ToolPanel) => void;
    onImport: () => void;
    onExport: () => void;
    schemaVersion?: string | null;
    presence?: ReactNode;
    /** Ветка и состояние истории: показываются рядом с названием, как в Git */
    branchName?: string | null;
    hasUncommitted?: boolean;
    visibility?: "private" | "link" | "public";
    /** owner — всё; editor — правит рабочую копию, но не запускает, не публикует и не меняет доступ */
    role?: "owner" | "editor";
    /** Сколько запросов на доступ ждут решения: число на значке доступа */
    pendingRequests?: number;
    /** Колокольчик уведомлений */
    notifications?: ReactNode;
}

const MOD = typeof navigator !== "undefined" && /Mac|iPhone|iPad/i.test(navigator.platform) ? "⌘" : "Ctrl";

/** Кнопка второго уровня: значок всегда, подпись — на широких экранах. */
function ToolButton({
    icon,
    label,
    title,
    active,
    onClick,
    badge,
}: {
    icon: ReactNode;
    label: string;
    title: string;
    active?: boolean;
    onClick: () => void;
    badge?: ReactNode;
}) {
    return (
        <button
            type="button"
            onClick={onClick}
            title={title}
            aria-label={label}
            aria-pressed={active}
            className={`relative flex h-9 items-center gap-2 rounded-lg px-2.5 text-sm font-medium transition-colors xl:px-3 ${
                active ? "bg-indigo-50 text-indigo-700" : "text-gray-600 hover:bg-gray-100 hover:text-gray-900"
            }`}
        >
            {icon}
            <span className="hidden xl:inline">{label}</span>
            {badge}
        </button>
    );
}

interface MenuItem {
    key: string;
    icon: ReactNode;
    label: string;
    hint?: string;
    disabled?: boolean;
    onSelect: () => void;
}

function MoreMenu({ groups, footer }: { groups: { title: string; items: MenuItem[] }[]; footer?: string | null }) {
    const [open, setOpen] = useState(false);
    const rootRef = useRef<HTMLDivElement>(null);

    useEffect(() => {
        if (!open) return;
        const onPointer = (e: MouseEvent) => {
            if (!rootRef.current?.contains(e.target as Node)) setOpen(false);
        };
        const onKey = (e: KeyboardEvent) => {
            if (e.key === "Escape") {
                setOpen(false);
                rootRef.current?.querySelector<HTMLButtonElement>("[data-menu-trigger]")?.focus();
                return;
            }
            if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
            e.preventDefault();
            const items = Array.from(rootRef.current?.querySelectorAll<HTMLButtonElement>("[role=menuitem]:not(:disabled)") ?? []);
            if (!items.length) return;
            const index = items.indexOf(document.activeElement as HTMLButtonElement);
            const next = e.key === "ArrowDown" ? (index + 1) % items.length : (index - 1 + items.length) % items.length;
            items[next].focus();
        };
        document.addEventListener("mousedown", onPointer);
        document.addEventListener("keydown", onKey);
        return () => {
            document.removeEventListener("mousedown", onPointer);
            document.removeEventListener("keydown", onKey);
        };
    }, [open]);

    return (
        <div ref={rootRef} className="relative">
            <button
                type="button"
                data-menu-trigger
                onClick={() => setOpen((v) => !v)}
                aria-haspopup="menu"
                aria-expanded={open}
                title="Ещё: версии, переменные, тесты, импорт и экспорт"
                className={`flex h-9 items-center gap-2 rounded-lg px-2.5 text-sm font-medium transition-colors xl:px-3 ${
                    open ? "bg-gray-100 text-gray-900" : "text-gray-600 hover:bg-gray-100 hover:text-gray-900"
                }`}
            >
                <MoreHorizontal className="h-4 w-4" />
                <span className="hidden xl:inline">Ещё</span>
            </button>
            {open && (
                <div
                    role="menu"
                    className="absolute right-0 top-full z-40 mt-1.5 w-64 rounded-xl border border-gray-200 bg-white p-1.5 shadow-xl"
                >
                    {groups.map((group, gi) => (
                        <div key={group.title} className={gi > 0 ? "mt-1 border-t border-gray-100 pt-1" : ""}>
                            <div className="px-2.5 pb-1 pt-1.5 text-[11px] font-semibold uppercase tracking-wide text-gray-400">
                                {group.title}
                            </div>
                            {group.items.map((item) => (
                                <button
                                    key={item.key}
                                    type="button"
                                    role="menuitem"
                                    disabled={item.disabled}
                                    onClick={() => {
                                        setOpen(false);
                                        item.onSelect();
                                    }}
                                    className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-sm text-gray-700 hover:bg-gray-100 focus:bg-gray-100 focus:outline-none disabled:cursor-not-allowed disabled:opacity-40"
                                >
                                    <span className="text-gray-500">{item.icon}</span>
                                    <span className="flex-1">{item.label}</span>
                                    {item.hint && <span className="text-[11px] text-gray-400">{item.hint}</span>}
                                </button>
                            ))}
                        </div>
                    ))}
                    {footer && <div className="mt-1 border-t border-gray-100 px-2.5 pb-1 pt-2 text-[11px] text-gray-400">{footer}</div>}
                </div>
            )}
        </div>
    );
}

export default function EditorToolbar(p: EditorToolbarProps) {
    const status = !p.isEditing
        ? { text: "Новый", cls: "bg-gray-100 text-gray-500", dot: "bg-gray-400" }
        : p.isDirty
          ? { text: "Не сохранено", cls: "bg-amber-50 text-amber-700", dot: "bg-amber-500" }
          : { text: "Сохранено", cls: "bg-emerald-50 text-emerald-700", dot: "bg-emerald-500" };

    const checkColor = p.checkLevel === "error" ? "text-red-500" : p.checkLevel === "warning" ? "text-amber-500" : "text-emerald-600";

    return (
        <header className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-gray-200 bg-white px-4 py-2">
            {/* Слева: что редактируем и в каком оно состоянии */}
            <div className="min-w-[12rem] flex-1">
                <div className="flex items-center gap-2">
                    <input
                        value={p.name}
                        onChange={(e) => p.onNameChange(e.target.value)}
                        placeholder="Название сценария"
                        aria-label="Название сценария"
                        className="min-w-0 flex-1 truncate border-none bg-transparent p-0 text-base font-bold text-gray-900 outline-none focus:ring-0"
                    />
                    <span
                        className={`flex shrink-0 items-center gap-1.5 rounded-full px-2 py-0.5 text-[11px] font-medium ${status.cls}`}
                        role="status"
                    >
                        <span className={`h-1.5 w-1.5 rounded-full ${status.dot}`} />
                        {status.text}
                    </span>
                    {p.isEditing && p.branchName && (
                        <button
                            type="button"
                            onClick={() => p.onOpenPanel("versions")}
                            title={p.hasUncommitted ? "Есть незафиксированные изменения. Открыть историю и ветки" : "История и ветки"}
                            className="flex shrink-0 items-center gap-1 rounded-full bg-indigo-50 px-2 py-0.5 text-[11px] font-medium text-indigo-700 hover:bg-indigo-100"
                        >
                            <GitBranch className="h-3 w-3" />
                            <span className="max-w-[8rem] truncate">{p.branchName}</span>
                            {p.hasUncommitted && <span aria-label="есть незафиксированные изменения" className="h-1.5 w-1.5 rounded-full bg-amber-500" />}
                        </button>
                    )}
                    {p.isEditing && p.role !== "editor" && (
                        <button
                            type="button"
                            onClick={() => p.onOpenPanel("share")}
                            title="Доступ к сценарию"
                            className="flex shrink-0 items-center gap-1 rounded-full bg-gray-100 px-2 py-0.5 text-[11px] font-medium text-gray-600 hover:bg-gray-200"
                        >
                            {p.visibility === "public" ? <Globe className="h-3 w-3" /> : p.visibility === "link" ? <Link2 className="h-3 w-3" /> : <Lock className="h-3 w-3" />}
                            <span className="hidden sm:inline">{p.visibility === "public" ? "Публичный" : p.visibility === "link" ? "По ссылке" : "Закрыт"}</span>
                            {!!p.pendingRequests && (
                                <span
                                    aria-label={`запросов на доступ: ${p.pendingRequests}`}
                                    className="min-w-[16px] rounded-full bg-amber-500 px-1 text-center text-[10px] font-semibold leading-4 text-white"
                                >
                                    {p.pendingRequests}
                                </span>
                            )}
                        </button>
                    )}
                    {p.role === "editor" && (
                        <span className="shrink-0 rounded-full bg-sky-50 px-2 py-0.5 text-[11px] font-medium text-sky-700" title="Вы редактор: правите рабочую копию вместе с владельцем">Вы редактор</span>
                    )}
                    {p.hasListener && (
                        <span
                            className={`flex shrink-0 items-center gap-1.5 rounded-full px-2 py-0.5 text-[11px] font-medium ${
                                p.isActive ? "bg-emerald-50 text-emerald-700" : "bg-gray-100 text-gray-500"
                            }`}
                            title="Включённый сценарий реагирует только на новые события: сообщения и письма, которые придут после включения"
                        >
                            <span className={`h-1.5 w-1.5 rounded-full ${p.isActive ? "animate-pulse bg-emerald-500" : "bg-gray-400"}`} />
                            {p.isActive ? "Включён" : "Выключен"}
                        </span>
                    )}
                </div>
                {/* Описание показываем, только если оно есть: пустая строка-подсказка загромождала бы шапку */}
                {p.description && (
                    <button
                        type="button"
                        onClick={p.onEditDescription}
                        title="Изменить описание"
                        className="mt-0.5 block max-w-full truncate rounded text-left text-xs text-gray-400 hover:text-gray-700"
                    >
                        {p.description}
                    </button>
                )}
            </div>

            {/* Справа: частые инструменты → меню → главные действия */}
            <div className="flex items-center gap-1">
                <ToolButton
                    icon={<ShieldCheck className={`h-4 w-4 ${checkColor}`} />}
                    label="Проверить"
                    title="Проверить сценарий на ошибки"
                    onClick={p.onCheck}
                    badge={
                        p.checkCount > 0 ? (
                            <span
                                className={`absolute -right-0.5 -top-0.5 min-w-[16px] rounded-full px-1 text-center text-[10px] font-semibold leading-4 text-white ${
                                    p.checkLevel === "error" ? "bg-red-500" : "bg-amber-500"
                                }`}
                            >
                                {p.checkCount}
                            </span>
                        ) : null
                    }
                />
                <ToolButton
                    icon={<Sparkles className="h-4 w-4" />}
                    label="ИИ помощник"
                    title="ИИ помощник: опишите сценарий словами"
                    active={p.showAiChat}
                    onClick={p.onToggleAiChat}
                />
                <ToolButton
                    icon={<Terminal className="h-4 w-4" />}
                    label="Журнал"
                    title="Журнал выполнения"
                    active={p.showLog}
                    onClick={p.onToggleLog}
                />
                <MoreMenu
                    footer={p.schemaVersion ? `Версия схемы: ${p.schemaVersion}` : null}
                    groups={[
                        {
                            title: "Сценарий",
                            items: [
                                { key: "versions", icon: <History className="h-4 w-4" />, label: "История и ветки", disabled: !p.isEditing, onSelect: () => p.onOpenPanel("versions") },
                                ...(p.role === "editor" ? [] : [{ key: "share", icon: <Share2 className="h-4 w-4" />, label: "Доступ и участники", disabled: !p.isEditing, onSelect: () => p.onOpenPanel("share") }]),
                                { key: "variables", icon: <Braces className="h-4 w-4" />, label: "Переменные", onSelect: () => p.onOpenPanel("variables") },
                                { key: "tests", icon: <FlaskConical className="h-4 w-4" />, label: "Тест-кейсы", disabled: !p.isEditing, onSelect: () => p.onOpenPanel("tests") },
                                { key: "simple", icon: <ListChecks className="h-4 w-4" />, label: "Простой режим", onSelect: () => p.onOpenPanel("simple") },
                                { key: "description", icon: <FileText className="h-4 w-4" />, label: p.description ? "Изменить описание" : "Добавить описание", onSelect: p.onEditDescription },
                            ],
                        },
                        {
                            title: "Обмен",
                            items: [
                                { key: "import", icon: <Upload className="h-4 w-4" />, label: "Импорт из JSON", onSelect: p.onImport },
                                { key: "export", icon: <Download className="h-4 w-4" />, label: "Экспорт в JSON", hint: "без секретов", disabled: !p.isEditing, onSelect: p.onExport },
                            ],
                        },
                        {
                            title: "Расширения",
                            items: [{ key: "market", icon: <Store className="h-4 w-4" />, label: "Маркетплейс", onSelect: () => p.onOpenPanel("marketplace") }],
                        },
                    ]}
                />
            </div>

            {p.presence}
            {p.notifications}

            <div className="flex items-center gap-2 border-l border-gray-200 pl-3">
                {p.hasListener ? (
                    <button
                        data-tour="run"
                        onClick={p.onToggleActive}
                        disabled={p.isToggling || !p.isEditing}
                        className={`flex h-9 items-center gap-2 rounded-lg px-4 text-sm font-semibold text-white disabled:opacity-50 ${
                            p.isActive ? "bg-red-600 hover:bg-red-700" : "bg-emerald-600 hover:bg-emerald-700"
                        }`}
                    >
                        {p.isActive ? <Square className="h-4 w-4" /> : <Play className="h-4 w-4" />}
                        {p.isActive ? "Выключить" : "Включить"}
                    </button>
                ) : (
                    <button
                        data-tour="run"
                        onClick={p.isRunning ? p.onStop : p.onRun}
                        disabled={!p.isEditing || p.role === "editor"}
                        title={p.role === "editor" ? "Запускать сценарий может владелец" : p.isEditing ? `${p.isRunning ? "Остановить" : "Запустить"} (${MOD}+Enter)` : "Сначала сохраните сценарий"}
                        className={`flex h-9 items-center gap-2 rounded-lg px-4 text-sm font-semibold text-white disabled:opacity-50 ${
                            p.isRunning ? "bg-red-600 hover:bg-red-700" : "bg-emerald-600 hover:bg-emerald-700"
                        }`}
                    >
                        {p.isRunning ? <Square className="h-4 w-4" /> : <Play className="h-4 w-4" />}
                        {p.isRunning ? "Остановить" : "Запустить"}
                    </button>
                )}
                <button
                    data-tour="save"
                    onClick={p.onSave}
                    disabled={p.isSaving}
                    title={`Сохранить (${MOD}+S)`}
                    className="flex h-9 items-center gap-2 rounded-lg bg-blue-600 px-4 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-60"
                >
                    <Save className="h-4 w-4" />
                    {p.isSaving ? "Сохранение…" : "Сохранить"}
                </button>
            </div>
        </header>
    );
}
