const rtf = typeof Intl !== "undefined" ? new Intl.RelativeTimeFormat("ru", { numeric: "auto" }) : null;

/** «5 минут назад», «вчера»: понятнее, чем дата, когда смотришь историю изменений. */
export function timeAgo(iso: string | null | undefined, now: number = Date.now()): string {
    if (!iso) return "";
    const diff = new Date(iso).getTime() - now;
    if (Number.isNaN(diff) || !rtf) return "";
    const sec = Math.round(diff / 1000);
    const abs = Math.abs(sec);
    if (abs < 45) return "только что";
    if (abs < 3600) return rtf.format(Math.round(sec / 60), "minute");
    if (abs < 86400) return rtf.format(Math.round(sec / 3600), "hour");
    if (abs < 86400 * 30) return rtf.format(Math.round(sec / 86400), "day");
    return new Date(iso).toLocaleDateString("ru-RU");
}
