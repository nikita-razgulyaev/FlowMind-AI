import { useEffect, useState } from "react";
import { useViewport } from "@xyflow/react";
import type { PeerInfo } from "../../utils/collab/client";
import type { CursorStore } from "../../hooks/useLiveCollab";

/** Курсоры других участников. Координаты приходят в системе холста и пересчитываются под текущие масштаб и сдвиг. */
export default function CollabCursors({ store, peers }: { store: CursorStore; peers: PeerInfo[] }) {
    const [, redraw] = useState(0);
    const { x, y, zoom } = useViewport();

    useEffect(() => {
        let frame = 0;
        const onChange = () => {
            if (!frame) frame = requestAnimationFrame(() => { frame = 0; redraw((n) => n + 1); });
        };
        store.subs.add(onChange);
        return () => { store.subs.delete(onChange); if (frame) cancelAnimationFrame(frame); };
    }, [store]);

    return (
        <div className="pointer-events-none absolute inset-0 z-20 overflow-hidden" aria-hidden="true" data-testid="collab-cursors">
            {peers.map((p) => {
                const c = store.map.get(p.id);
                if (!c) return null;
                return (
                    <div key={p.id} className="absolute left-0 top-0 transition-transform duration-75 ease-linear"
                        style={{ transform: `translate(${c.x * zoom + x}px, ${c.y * zoom + y}px)` }}>
                        <svg width="16" height="16" viewBox="0 0 16 16" fill={p.color} stroke="white" strokeWidth="1">
                            <path d="M1 1l5.5 13 2-5.2L14 6.8z" />
                        </svg>
                        <span className="ml-3 -mt-1 inline-block whitespace-nowrap rounded-md px-1.5 py-0.5 text-[11px] font-medium text-white shadow" style={{ background: p.color }}>
                            {p.name}
                        </span>
                    </div>
                );
            })}
        </div>
    );
}
