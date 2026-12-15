import type { Workflow, Connection } from "../types/workflow";
import type { AppNotification } from "../types/notifications";
import type {
    HistoryData, PublicWorkflow, SharedWithMe, SharingData, Visibility,
} from "../types/collab";
import type {
    AiChatMessage, AppConfig, CardInput, FeedbackInput, FeedbackItem, FeedbackStatus, FeedbackType, MeResponse, Payment, Period, Plan,
    Quote, Subscription, User,
} from "../types/app";

const API_BASE = "/api";

export interface ApiResponse<T> {
    data: T;
    error?: string;
    code?: string;
    status?: number;
}

let accessToken: string | null = null;
let refreshInFlight: Promise<boolean> | null = null;
let onSessionLost: (() => void) | null = null;

export function setAccessToken(token: string | null) {
    accessToken = token;
}

export function getAccessToken(): string | null {
    return accessToken;
}

export function setSessionLostHandler(handler: () => void) {
    onSessionLost = handler;
}

function extractError(data: any, status?: number): { message: string; code?: string } {
    const detail = data?.detail;
    if (typeof detail === "string") return { message: detail };
    if (detail && typeof detail === "object" && !Array.isArray(detail)) {
        return { message: detail.message ?? JSON.stringify(detail), code: detail.code };
    }
    if (Array.isArray(detail) && detail.length) {
        // ошибки валидации FastAPI/Pydantic
        const first = detail[0];
        const field = Array.isArray(first.loc) ? first.loc[first.loc.length - 1] : "";
        return { message: `${field ? field + ": " : ""}${first.msg ?? "Некорректные данные"}`, code: "validation_error" };
    }
    if (typeof data?.error === "string") return { message: data.error };
    // 502/503/504 от прокси (Render, Caddy) — тело часто HTML или пустое
    if (status === 502 || status === 503 || status === 504) {
        return {
            message: "Сервер временно недоступен. Подождите 30–60 секунд и обновите страницу (на бесплатном тарифе сервис «засыпает» после простоя).",
            code: "server_unavailable",
        };
    }
    if (status !== undefined && status >= 500) {
        return { message: "Внутренняя ошибка сервера. Попробуйте ещё раз через минуту.", code: "server_error" };
    }
    return { message: "Неизвестная ошибка" };
}

async function rawRequest(endpoint: string, options: RequestInit): Promise<Response> {
    const headers: Record<string, string> = { "Content-Type": "application/json", ...(options.headers as any) };
    if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
    return fetch(`${API_BASE}${endpoint}`, { ...options, headers, credentials: "same-origin" });
}

export async function refreshSession(): Promise<boolean> {
    if (!refreshInFlight) {
        refreshInFlight = (async () => {
            try {
                const res = await fetch(`${API_BASE}/auth/refresh`, { method: "POST", credentials: "same-origin" });
                if (!res.ok) return false;
                const data = await res.json();
                accessToken = data.access_token;
                return true;
            } catch {
                return false;
            } finally {
                setTimeout(() => (refreshInFlight = null), 0);
            }
        })();
    }
    return refreshInFlight;
}

async function request<T>(endpoint: string, options: RequestInit = {}, retry = true): Promise<ApiResponse<T>> {
    let response: Response;
    try {
        response = await rawRequest(endpoint, options);
    } catch {
        return { data: null as any, error: "Нет соединения с сервером", code: "network_error" };
    }

    if (response.status === 401 && retry && !endpoint.startsWith("/auth/")) {
        if (await refreshSession()) return request<T>(endpoint, options, false);
        accessToken = null;
        onSessionLost?.();
    }

    let data: any = null;
    try {
        data = await response.json();
    } catch {
        /* пустое тело */
    }

    if (!response.ok) {
        const { message, code } = extractError(data, response.status);
        return { data: null as any, error: message, code, status: response.status };
    }
    return { data, status: response.status };
}

const json = (method: string, body?: unknown): RequestInit => ({
    method,
    body: body === undefined ? undefined : JSON.stringify(body),
});

class ApiClient {
    // ───── система / авторизация ─────
    getConfig() { return request<AppConfig>("/config"); }

    login(email: string, password: string) {
        return request<{ access_token?: string; user?: User; mfa_required?: boolean; mfa_token?: string }>(
            "/auth/login",
            json("POST", { email, password })
        );
    }
    loginMfa(mfaToken: string, code: string) {
        return request<{ access_token: string; user: User }>("/auth/login/mfa", json("POST", { mfa_token: mfaToken, code }));
    }
    setup2fa() {
        return request<{ secret: string; otpauth_url: string; enabled: boolean }>("/auth/2fa/setup", json("POST"));
    }
    confirm2fa(code: string) {
        return request<{ ok: boolean; totp_enabled: boolean; recovery_codes?: string[] }>("/auth/2fa/confirm", json("POST", { code }));
    }
    disable2fa(password: string, code: string) {
        return request<{ ok: boolean; totp_enabled: boolean }>("/auth/2fa/disable", json("POST", { password, code }));
    }
    register(email: string, password: string, name: string) {
        return request<{ verification_required: boolean; dev_link?: string | null; access_token?: string; user?: User }>(
            "/auth/register", json("POST", { email, password, name }));
    }
    logout() { return request<{ ok: boolean }>("/auth/logout", json("POST")); }
    verifyEmail(token: string) {
        return request<{ access_token: string; user: User }>("/auth/verify-email", json("POST", { token }));
    }
    resendVerification(email: string) {
        return request<{ ok: boolean; dev_link?: string | null }>("/auth/resend-verification", json("POST", { email }));
    }
    forgotPassword(email: string) {
        return request<{ ok: boolean; dev_link?: string | null }>("/auth/forgot-password", json("POST", { email }));
    }
    resetPassword(token: string, password: string) {
        return request<{ ok: boolean }>("/auth/reset-password", json("POST", { token, password }));
    }

    // ───── профиль ─────
    getMe() { return request<MeResponse>("/me"); }
    updateProfile(name: string) { return request<User>("/me", json("PATCH", { name })); }
    changePassword(current_password: string, new_password: string) {
        return request<{ ok: boolean }>("/me/password", json("POST", { current_password, new_password }));
    }
    deleteAccount(password: string) { return request<{ ok: boolean }>("/me", json("DELETE", { password })); }
    getUserSettings() { return request<Record<string, any>>("/me/settings"); }
    saveUserSettings(settings: Record<string, any>) { return request<Record<string, any>>("/me/settings", json("PUT", settings)); }

    // ───── воркфлоу ─────
    getWorkflows() { return request<Workflow[]>("/workflows/"); }
    getWorkflow(id: number) { return request<Workflow>(`/workflows/${id}`); }
    createWorkflow(workflow: Omit<Workflow, "id" | "created_at">) { return request<Workflow>("/workflows/", json("POST", workflow)); }
    updateWorkflow(id: number, workflow: Omit<Workflow, "id" | "created_at">) {
        return request<Workflow>(`/workflows/${id}`, json("PUT", workflow));
    }
    deleteWorkflow(id: number) { return request<{ message: string }>(`/workflows/${id}`, json("DELETE")); }
    bulkDeleteWorkflows(ids: number[]) { return request<{ deleted: number }>("/workflows/bulk-delete", json("POST", { ids })); }
    bulkDeleteExecutions(ids: number[]) { return request<{ deleted: number }>("/executions/bulk-delete", json("POST", { ids })); }
    testNode(node: { id: string; type: string; config: Record<string, any> }, input: string, context: Record<string, unknown>) {
        return request<{ output: any; branch: string | null }>("/workflows/test-node", json("POST", { node, input, context }));
    }
    executeWorkflow(id: number, triggerData?: Record<string, any>) {
        return request<{ execution_id: number; status: string; result: any }>(
            `/workflows/${id}/execute`, json("POST", triggerData || {}));
    }
    executeWorkflowAsync(id: number, triggerData?: Record<string, any>) {
        return request<{ execution_id: number; status: string }>(
            `/workflows/${id}/execute-async`, json("POST", triggerData || {}));
    }
    activateWorkflow(id: number) { return request<Workflow>(`/workflows/${id}/activate`, json("POST")); }
    deactivateWorkflow(id: number) { return request<Workflow>(`/workflows/${id}/deactivate`, json("POST")); }
    cancelExecution(id: number) { return request<{ status: string }>(`/executions/${id}/cancel`, json("POST")); }
    getExecutionProgress(id: number) {
        return request<{ status: string; nodes: Record<string, { status: string; ms: number | null }> }>(
            `/executions/${id}/progress`);
    }
    getWebhookUrl(id: number) { return request<{ url: string }>(`/workflows/${id}/webhook-url`); }
    createFromTemplate(templateName: string) { return request<Workflow>(`/workflows/from-template/${templateName}`, json("POST")); }
    publishWorkflow(id: number, versionId?: string, message?: string) {
        return request<Workflow>(`/workflows/${id}/publish`, json("POST", { version_id: versionId, message }));
    }
    // ---- история, ветки ----
    getHistory(id: number, branchId?: string) {
        return request<HistoryData>(`/workflows/${id}/history${branchId ? `?branch_id=${encodeURIComponent(branchId)}` : ""}`);
    }
    commitWorkflow(id: number, message: string) { return request<any>(`/workflows/${id}/commits`, json("POST", { message })); }
    checkoutVersion(id: number, versionId: string, discardChanges = false) {
        return request<Workflow>(`/workflows/${id}/checkout`, json("POST", { version_id: versionId, discard_changes: discardChanges }));
    }
    discardChanges(id: number) { return request<Workflow>(`/workflows/${id}/discard-changes`, json("POST")); }
    createBranch(id: number, name: string, fromVersionId?: string) {
        return request<Workflow>(`/workflows/${id}/branches`, json("POST", { name, from_version_id: fromVersionId }));
    }
    switchBranch(id: number, branchId: string) { return request<Workflow>(`/workflows/${id}/branches/${branchId}/switch`, json("POST")); }
    deleteBranch(id: number, branchId: string) { return request<{ ok: boolean }>(`/workflows/${id}/branches/${branchId}`, json("DELETE")); }
    // ---- доступ и совместная работа ----
    getSharing(id: number) { return request<SharingData>(`/workflows/${id}/sharing`); }
    setSharing(id: number, visibility: Visibility) { return request<SharingData>(`/workflows/${id}/sharing`, json("PUT", { visibility })); }
    rotateShareLink(id: number) { return request<SharingData>(`/workflows/${id}/sharing/rotate`, json("POST")); }
    addCollaborator(id: number, email: string, role: "editor" | "viewer") {
        return request<SharingData>(`/workflows/${id}/collaborators`, json("POST", { email, role }));
    }
    setCollaboratorRole(id: number, userId: number, role: "editor" | "viewer") {
        return request<SharingData>(`/workflows/${id}/collaborators/${userId}`, json("PUT", { role }));
    }
    removeCollaborator(id: number, userId: number) { return request<SharingData>(`/workflows/${id}/collaborators/${userId}`, json("DELETE")); }
    approveAccess(id: number, requestId: number, role: "editor" | "viewer" = "editor") {
        return request<SharingData>(`/workflows/${id}/access-requests/${requestId}/approve`, json("POST", { role }));
    }
    denyAccess(id: number, requestId: number) { return request<SharingData>(`/workflows/${id}/access-requests/${requestId}/deny`, json("POST")); }
    // ---- уведомления ----
    listNotifications(limit = 30, beforeId?: number) {
        return request<{ items: AppNotification[]; unread: number }>(`/notifications?limit=${limit}${beforeId ? `&before_id=${beforeId}` : ""}`);
    }
    unreadNotifications() { return request<{ unread: number }>("/notifications/unread-count"); }
    markNotificationRead(id: number) { return request<{ unread: number }>(`/notifications/${id}/read`, json("POST")); }
    markAllNotificationsRead() { return request<{ unread: number }>("/notifications/read-all", json("POST")); }
    sharedWithMe() { return request<SharedWithMe[]>("/workflows/shared-with-me"); }
    getPublicWorkflow(publicId: string, key?: string | null) {
        return request<PublicWorkflow>(`/public/workflows/${encodeURIComponent(publicId)}${key ? `?key=${encodeURIComponent(key)}` : ""}`);
    }
    requestEditAccess(publicId: string, key: string | null | undefined, message: string) {
        return request<{ ok: boolean }>(`/public/workflows/${encodeURIComponent(publicId)}/access-request${key ? `?key=${encodeURIComponent(key)}` : ""}`, json("POST", { message }));
    }
    forkPublicWorkflow(publicId: string, key?: string | null) {
        return request<{ id: number; name: string }>(`/public/workflows/${encodeURIComponent(publicId)}/fork${key ? `?key=${encodeURIComponent(key)}` : ""}`, json("POST"));
    }
    getWorkflowVersion(workflowId: number, versionId: string) {
        return request<any>(`/workflows/${workflowId}/versions/${versionId}`);
    }
    restoreWorkflowVersion(workflowId: number, versionId: string) {
        return request<Workflow>(`/workflows/${workflowId}/versions/${versionId}/restore`, json("POST"));
    }
    listWorkflowVersions(id: number) {
        return request<{
            workflow_id: number;
            versions: Array<Record<string, unknown>>;
            schema_version: string;
        }>(`/workflows/${id}/versions`);
    }
    compileSimple(body: { steps: any[]; name?: string; description?: string; save?: boolean }) {
        return request<any>("/simple/compile", json("POST", body));
    }
    simpleFromGraph(nodes: any[], edges: any[]) {
        return request<{ steps: any[] }>("/simple/from-graph", json("POST", { nodes, edges }));
    }
    getWorkflowSimple(id: number) {
        return request<{ steps: any[]; workflow_id: number }>(`/workflows/${id}/simple`);
    }
        presenceHeartbeat(workflowId: number, name?: string) {
        return request<{ viewers: Array<{ user_id: number; name: string; email: string }>; ttl_seconds: number }>(
            "/presence/heartbeat",
            json("POST", { workflow_id: workflowId, name })
        );
    }
    presenceLeave(workflowId: number) {
        return request<{ ok: boolean }>("/presence/leave", json("POST", { workflow_id: workflowId }));
    }
    listMarketplacePackages() {
        return request<{ items: any[]; count: number }>("/marketplace/packages");
    }
    getMarketplacePackage(slug: string) {
        return request<any>(`/marketplace/packages/${encodeURIComponent(slug)}`);
    }
    validateMarketplaceManifest(manifest: Record<string, unknown>) {
        return request<{ valid: boolean; errors: any[]; warnings: any[] }>("/marketplace/validate", json("POST", { manifest }));
    }
    listMyVariables() {
        return request<{ organization_id: string; workspace_id?: string; project_id?: string; items: any[] }>("/variables/mine");
    }
    upsertMyVariable(body: { key: string; value?: unknown; scope?: string; is_secret?: boolean; description?: string }) {
        return request<any>("/variables/mine", json("POST", body));
    }
    deleteVariable(id: string, organizationId: string) {
        return request<{ ok: boolean }>(`/variables/${id}?organization_id=${encodeURIComponent(organizationId)}`, json("DELETE"));
    }
    listTestCases(workflowId: number) {
        return request<{ items: any[] }>(`/workflows/${workflowId}/test-cases`);
    }
    createTestCase(workflowId: number, body: Record<string, unknown>) {
        return request<any>(`/workflows/${workflowId}/test-cases`, json("POST", body));
    }
    updateTestCase(workflowId: number, caseId: string, body: Record<string, unknown>) {
        return request<any>(`/workflows/${workflowId}/test-cases/${caseId}`, json("PUT", body));
    }
    deleteTestCase(workflowId: number, caseId: string) {
        return request<{ ok: boolean }>(`/workflows/${workflowId}/test-cases/${caseId}`, json("DELETE"));
    }
    runTestCase(workflowId: number, caseId: string) {
        return request<any>(`/workflows/${workflowId}/test-cases/${caseId}/run`, json("POST", {}));
    }
    runAllTestCases(workflowId: number) {
        return request<any>(`/workflows/${workflowId}/test-cases/run-all`, json("POST", {}));
    }
    listDlq() {
        return request<{ items: any[] }>("/dlq");
    }
    replayExecution(executionId: number, body?: Record<string, unknown>) {
        return request<any>(`/executions/${executionId}/replay`, json("POST", body || {}));
    }
    resumeExecution(executionId: number) {
        return request<any>(`/executions/${executionId}/resume`, json("POST", {}));
    }
    compensateExecution(executionId: number) {
        return request<any>(`/executions/${executionId}/compensate`, json("POST", {}));
    }
        exportWorkflow(id: number) {
        return request<Record<string, unknown>>(`/workflows/${id}/export`);
    }
    importWorkflow(document: Record<string, unknown>, name?: string) {
        return request<Workflow>("/workflows/import", json("POST", { document, name }));
    }
    validateWorkflowGraph(id: number, body?: { nodes?: unknown[]; edges?: unknown[]; use_stored?: boolean }) {
        return request<{
            valid: boolean;
            errors: unknown[];
            warnings: unknown[];
            recommendations: unknown[];
            summary?: Record<string, number>;
        }>(`/workflows/${id}/validate`, json("POST", body || { use_stored: true }));
    }
    getExecutions(workflowId?: number) {
        return request<any[]>(`/executions${workflowId ? `?workflow_id=${workflowId}` : ""}`);
    }
    getExecution(id: number) { return request<any>(`/executions/${id}`); }
    getTemplates() { return request<Record<string, any>>("/templates"); }

    // ───── подключения ─────
    getConnections(category?: "ai_api" | "tool") {
        return request<Connection[]>(`/connections${category ? `?category=${category}` : ""}`);
    }
    createConnection(connection: Omit<Connection, "id" | "created_at">) {
        return request<Connection>("/connections", json("POST", connection));
    }
    deleteConnection(id: number) { return request<{ deleted: number }>(`/connections/${id}`, json("DELETE")); }
    startOAuth(provider: string, name: string, reconnectId?: number) {
        const extra = reconnectId ? `&reconnect_id=${reconnectId}` : "";
        return request<{ auth_url: string }>(
            `/oauth/start?provider=${encodeURIComponent(provider)}&name=${encodeURIComponent(name)}${extra}`);
    }
    getAiModels() { return request<{ default: string; models: { name: string; model: string; host: string; main: boolean; state: string }[] }>("/ai/models"); }
    getOAuthStatus() { return request<Record<string, boolean>>("/oauth/status"); }

    // ───── Telegram ─────
    getTelegramStatus() {
        return request<{ mode: string; public_url_configured: boolean; connections: { id: number; name: string; webhook_registered: boolean }[] }>("/telegram/status");
    }
    syncTelegram() { return request<{ mode: string; results: any[] }>("/telegram/sync", json("POST")); }

    // ───── AI-чат ─────
    aiChat(messages: AiChatMessage[], workflow: { nodes: any[]; edges: any[] } | null, connectionId?: number | null) {
        return request<{ reply: string; workflow: { nodes: any[]; edges: any[] } | null }>(
            "/ai/chat", json("POST", { messages, workflow, connection_id: connectionId ?? null }));
    }

    // ───── тарифы и оплата ─────
    getPlans() { return request<Plan[]>("/plans"); }
    getSubscription() { return request<Subscription>("/billing/subscription"); }
    quote(plan_code: string, period: Period) { return request<Quote>("/billing/quote", json("POST", { plan_code, period })); }
    checkout(plan_code: string, period: Period) {
        return request<{ action: string; payment?: Payment; effective_at?: string | null }>(
            "/billing/checkout", json("POST", { plan_code, period }));
    }
    cancelSubscription() { return request<{ action: string }>("/billing/cancel", json("POST")); }
    getPayments() { return request<Payment[]>("/billing/payments"); }
    getPayment(id: number) { return request<Payment>(`/billing/payments/${id}`); }
    getTestCards() { return request<{ number: string; result: string }[]>("/billing/test-cards"); }
    mockPay(id: number, card: CardInput) { return request<Payment>(`/billing/mock/${id}/pay`, json("POST", card)); }
    mockConfirm3ds(id: number, approve: boolean) {
        return request<Payment>(`/billing/mock/${id}/confirm-3ds`, json("POST", { approve }));
    }
    demoRenewNow() { return request<{ outcome: Record<string, number>; subscription: Subscription }>("/billing/demo/renew-now", json("POST")); }
    demoFailNext() { return request<Subscription>("/billing/demo/fail-next", json("POST")); }

    // ───── админка ─────
    adminStats() { return request<any>("/admin/stats"); }

    // ───── обратная связь ─────
    sendFeedback(input: FeedbackInput) { return request<{ ok: boolean }>("/feedback", json("POST", input)); }
    adminFeedback(params: { status?: string; type?: string; q?: string; offset?: number; limit?: number }) {
        const query = new URLSearchParams();
        Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== "") query.set(k, String(v)); });
        return request<{ total: number; items: FeedbackItem[]; counts: Record<FeedbackStatus, number> }>(`/admin/feedback?${query}`);
    }
    adminFeedbackUpdate(id: number, patch: { status?: FeedbackStatus; admin_note?: string }) {
        return request<FeedbackItem>(`/admin/feedback/${id}`, json("PATCH", patch));
    }
    adminFeedbackDelete(id: number) { return request<{ ok: boolean }>(`/admin/feedback/${id}`, json("DELETE")); }
    adminFeedbackClearSpam() { return request<{ deleted: number }>("/admin/feedback?status=spam", json("DELETE")); }
    adminFeedbackForward(id: number) { return request<{ forward_status: FeedbackItem["forward_status"] }>(`/admin/feedback/${id}/forward`, json("POST")); }
    /** CSV нужно скачивать запросом с токеном, обычная ссылка не передаст авторизацию. */
    async adminFeedbackCsv(params: { status?: string; type?: FeedbackType | ""; q?: string }): Promise<{ blob?: Blob; error?: string }> {
        const query = new URLSearchParams();
        Object.entries(params).forEach(([k, v]) => { if (v) query.set(k, String(v)); });
        try {
            const res = await rawRequest(`/admin/feedback/export.csv?${query}`, {});
            if (!res.ok) return { error: "Не удалось выгрузить CSV" };
            return { blob: await res.blob() };
        } catch {
            return { error: "Нет соединения с сервером" };
        }
    }
    adminUsers(q = "", offset = 0) {
        return request<{ total: number; items: any[] }>(`/admin/users?q=${encodeURIComponent(q)}&offset=${offset}&limit=25`);
    }
    adminUser(id: number) { return request<any>(`/admin/users/${id}`); }
    adminPatchUser(id: number, body: Record<string, any>) { return request<any>(`/admin/users/${id}`, json("PATCH", body)); }
    adminGrant(id: number, body: { plan_code: string; period: Period; days?: number }) {
        return request<Subscription>(`/admin/users/${id}/grant`, json("POST", body));
    }
    adminPlans() { return request<Plan[]>("/admin/plans"); }
    adminUpdatePlan(code: string, body: Record<string, any>) { return request<Plan>(`/admin/plans/${code}`, json("PUT", body)); }
    adminPayments(status = "") { return request<Payment[]>(`/admin/payments?status=${status}`); }
    adminSettings() { return request<{ ai_enabled: boolean; ai_daily_cap: number }>("/admin/settings"); }
    adminSaveSettings(body: Record<string, any>) { return request<{ ai_enabled: boolean; ai_daily_cap: number }>("/admin/settings", json("PUT", body)); }
    adminAudit() { return request<any[]>("/admin/audit"); }
}

export const api = new ApiClient();
