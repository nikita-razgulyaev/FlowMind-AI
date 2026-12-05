// @vitest-environment jsdom
import { afterEach, describe, expect, it } from "vitest";
import { getSettings, setCloudOnly } from "./settings";

afterEach(() => {
    localStorage.clear();
    setCloudOnly(false);
});

describe("настройки по умолчанию", () => {
    it("в облачной версии сохранённый режим Local не попадает в новые шаги", () => {
        localStorage.setItem("flowmind_settings", JSON.stringify({ defaultMode: "local" }));
        expect(getSettings().defaultMode).toBe("local");
        setCloudOnly(true);
        expect(getSettings().defaultMode).toBe("cloud");
    });
});
