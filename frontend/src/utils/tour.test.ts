// @vitest-environment jsdom
import { afterEach, describe, expect, it } from "vitest";
import { forgetTour, markTourSeen, tourSeen, tourUserKey } from "./tour";

afterEach(() => localStorage.clear());

describe("приветствие с обучением", () => {
    it("запоминается отдельно для каждого аккаунта в одном браузере", () => {
        const a = tourUserKey({ id: 1, created_at: "2026-12-01T10:00:00Z" });
        const b = tourUserKey({ id: 2, created_at: "2026-12-01T11:00:00Z" });
        markTourSeen(a);
        expect(tourSeen(a)).toBe(true);
        expect(tourSeen(b)).toBe(false);
    });

    it("пересозданный аккаунт (даже с тем же id) считается новым", () => {
        const old = tourUserKey({ id: 1, created_at: "2026-12-01T10:00:00Z" });
        const recreated = tourUserKey({ id: 1, created_at: "2026-12-05T18:00:00Z" });
        markTourSeen(old);
        expect(tourSeen(recreated)).toBe(false);
    });

    it("при удалении аккаунта признак стирается", () => {
        const key = tourUserKey({ id: 1, created_at: "2026-12-01T10:00:00Z" });
        markTourSeen(key);
        forgetTour(key);
        expect(tourSeen(key)).toBe(false);
    });
});
