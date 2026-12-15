// @vitest-environment jsdom
import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import LivePeers from "./LivePeers";
import CollabCursors from "./CollabCursors";
import { createCursorStore } from "../../hooks/useLiveCollab";
import type { PeerInfo } from "../../utils/collab/client";

vi.mock("@xyflow/react", () => ({ useViewport: () => ({ x: 100, y: 50, zoom: 2 }) }));

afterEach(cleanup);

const peer = (id: string, name: string, color = "#ef4444"): PeerInfo => ({ id, user_id: 1, name, color, selection: null });

describe("участники", () => {
    it("один — «только вы», с коллегами — их имена и цвета курсоров", () => {
        const { rerender } = render(<LivePeers status="live" peers={[peer("me", "Я")]} meId="me" />);
        expect(screen.getByText("только вы")).toBeTruthy();
        rerender(<LivePeers status="live" peers={[peer("me", "Я"), peer("p1", "Анна", "#10b981")]} meId="me" />);
        expect(screen.getByText("Анна")).toBeTruthy();
        expect((screen.getAllByTitle("Анна").find((e) => e.textContent === "А") as HTMLElement).style.background).toBe("rgb(16, 185, 129)");
    });

    it("при потере связи честно говорит об этом, а при подключении показывает ожидание", () => {
        const { rerender } = render(<LivePeers status="offline" peers={[]} />);
        expect(screen.getByText(/нет связи/)).toBeTruthy();
        rerender(<LivePeers status="connecting" peers={[]} />);
        expect(screen.getByText(/подключение/)).toBeTruthy();
    });
});

describe("курсоры", () => {
    it("координаты холста пересчитываются в экранные с учётом масштаба и сдвига", () => {
        const store = createCursorStore();
        store.set("p1", 10, 20);
        render(<CollabCursors store={store} peers={[peer("p1", "Анна")]} />);
        const cursor = screen.getByText("Анна").parentElement as HTMLElement;
        expect(cursor.style.transform).toBe("translate(120px, 90px)");                // 10*2+100, 20*2+50
    });

    it("курсор появляется после сообщения, исчезает у ушедшего и не рисуется без координат", async () => {
        const store = createCursorStore();
        render(<CollabCursors store={store} peers={[peer("p1", "Анна"), peer("p2", "Борис")]} />);
        expect(screen.queryByText("Анна")).toBeNull();
        await act(async () => { store.set("p1", 1, 1); await new Promise((r) => setTimeout(r, 40)); });
        expect(screen.getByText("Анна")).toBeTruthy();
        expect(screen.queryByText("Борис")).toBeNull();
        await act(async () => { store.remove("p1"); await new Promise((r) => setTimeout(r, 40)); });
        expect(screen.queryByText("Анна")).toBeNull();
    });

    it("давно не двигавшийся курсор убирается", () => {
        const store = createCursorStore();
        store.set("p1", 1, 1);
        store.map.get("p1")!.at -= 20000;
        store.prune(8000);
        expect(store.map.size).toBe(0);
    });
});
