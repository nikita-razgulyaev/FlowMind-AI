/**
 * Разбирает то, что пользователь вставил в поле «Открыть по ID»: сам ID («k7x2m9qa4d») или полную ссылку со словом /p/ и ключом.
 * Возвращает путь внутри приложения либо null, если на ID не похоже.
 */
export function pathFromIdOrLink(input: string): string | null {
    const text = (input || "").trim();
    if (!text) return null;
    let id = text;
    let key: string | null = null;
    const link = text.match(/\/p\/([a-zA-Z0-9]+)(?:\?([^#\s]*))?/);
    if (link) {
        id = link[1];
        key = new URLSearchParams(link[2] || "").get("key");
    }
    if (!/^[a-zA-Z0-9]{6,16}$/.test(id)) return null;
    return `/p/${id.toLowerCase()}${key ? `?key=${encodeURIComponent(key)}` : ""}`;
}
