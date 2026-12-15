import { useEffect, useState } from "react";
import { Users } from "lucide-react";
import { api } from "../../api/client";

type Viewer = { user_id: number; name: string; email: string };

/** Collab MVP: who is viewing this workflow (in-memory presence, ~45s TTL). */
export default function PresenceBar({ workflowId }: { workflowId?: number }) {
    const [viewers, setViewers] = useState<Viewer[]>([]);

    useEffect(() => {
        if (!workflowId) return;
        let alive = true;
        const tick = async () => {
            const { data } = await api.presenceHeartbeat(workflowId);
            if (alive && data?.viewers) setViewers(data.viewers);
        };
        tick();
        const id = window.setInterval(tick, 15000);
        return () => {
            alive = false;
            window.clearInterval(id);
            api.presenceLeave(workflowId).catch(() => {});
        };
    }, [workflowId]);

    if (!workflowId) return null;
    if (viewers.length === 0) {
        return (
            <div className="flex items-center gap-1.5 rounded-lg border border-gray-100 bg-gray-50 px-2 py-1 text-[11px] text-gray-400" title="Presence">
                <Users className="h-3.5 w-3.5" />
                только вы
            </div>
        );
    }

    return (
        <div
            className="flex items-center gap-1.5 rounded-lg border border-gray-200 bg-white px-2 py-1 text-[11px] text-gray-600"
            title={viewers.map((v) => v.name || v.email || v.user_id).join(", ")}
        >
            <Users className="h-3.5 w-3.5 text-gray-400" />
            {viewers.slice(0, 4).map((v) => (
                <span
                    key={v.user_id}
                    className="inline-flex h-5 max-w-[72px] items-center truncate rounded-full bg-indigo-50 px-1.5 font-medium text-indigo-700"
                >
                    {(v.name || v.email || "?").slice(0, 12)}
                </span>
            ))}
            {viewers.length > 4 && <span className="text-gray-400">+{viewers.length - 4}</span>}
        </div>
    );
}
