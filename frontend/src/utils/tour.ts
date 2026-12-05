const KEY = "flowmind.tour.v1";

/**
 * Идентификатор аккаунта для признака «видел обучение». Берём id вместе с датой создания:
 * если аккаунт удалили и создали заново (в том числе с тем же email, а в SQLite — и с тем же id), это уже другой пользователь.
 */
export function tourUserKey(user?: { id: number; created_at: string } | null): string | null {
    return user ? `${user.id}-${user.created_at}` : null;
}

function keyFor(userKey?: string | null): string {
    return userKey ? `${KEY}.${userKey}` : KEY;
}

/** Видел ли пользователь приветствие с предложением пройти обучение. */
export function tourSeen(userKey?: string | null): boolean {
    try {
        return localStorage.getItem(keyFor(userKey)) === "1";
    } catch {
        return true; // хранилище недоступно — не навязываем обучение при каждом открытии
    }
}

export function markTourSeen(userKey?: string | null): void {
    try {
        localStorage.setItem(keyFor(userKey), "1");
    } catch {
        /* хранилище недоступно — ничего страшного */
    }
}

/** Забывает всё про обучение этого аккаунта (при удалении аккаунта), чтобы мусор не копился в браузере. */
export function forgetTour(userKey?: string | null): void {
    try {
        localStorage.removeItem(keyFor(userKey));
        sessionStorage.removeItem("flowmind.tour.active");
        sessionStorage.removeItem("flowmind.tour.step");
    } catch {
        /* хранилище недоступно — ничего страшного */
    }
}
