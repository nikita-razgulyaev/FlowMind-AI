import { Loader2, Users, WifiOff } from "lucide-react";
import type { CollabStatus, PeerInfo } from "../../utils/collab/client";

const initials = (name: string) => (name.trim()[0] ?? "?").toUpperCase();

/** Кто сейчас в сценарии и есть ли связь. Свой цвет совпадает с цветом курсора, который видят остальные. */
export default function LivePeers({ status, peers, meId }: { status: CollabStatus; peers: PeerInfo[]; meId?: string }) {
    if (status === "connecting") {
        return <div className="flex items-center gap-1.5 rounded-lg bg-gray-50 px-2 py-1 text-[11px] text-gray-500"><Loader2 className="h-3.5 w-3.5 animate-spin" /> подключение…</div>;
    }
    if (status === "offline") {
        return (
            <div role="status" title="Правки сохраняются у вас и отправятся, когда связь появится" className="flex items-center gap-1.5 rounded-lg bg-amber-50 px-2 py-1 text-[11px] font-medium text-amber-800">
                <WifiOff className="h-3.5 w-3.5" /> нет связи, переподключаемся
            </div>
        );
    }
    const others = peers.filter((p) => p.id !== meId);
    const shown = others.slice(0, 4);
    return (
        <div role="status" className="flex items-center gap-2 rounded-lg border border-gray-200 bg-white px-2 py-1 text-[11px] text-gray-600"
            title={others.length ? others.map((p) => p.name).join(", ") : "Вы редактируете сценарий один"}>
            <Users className="h-3.5 w-3.5 text-gray-400" />
            {others.length === 0 ? (
                <span>только вы</span>
            ) : (
                <>
                    <span className="flex -space-x-1.5">
                        {shown.map((p) => (
                            <span key={p.id} className="flex h-5 w-5 items-center justify-center rounded-full border-2 border-white text-[10px] font-semibold text-white" style={{ background: p.color }} title={p.name}>
                                {initials(p.name)}
                            </span>
                        ))}
                    </span>
                    <span>{others.length === 1 ? others[0].name : `${others.length} участника`}{others.length > 4 ? "…" : ""}</span>
                </>
            )}
        </div>
    );
}
