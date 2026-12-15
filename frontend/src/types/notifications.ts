export type NotificationKind = "access_request" | "access_approved" | "access_denied" | "added_collaborator";

export interface AppNotification {
    id: number;
    kind: NotificationKind;
    title: string;
    body: string;
    link: string | null;
    data: { workflow_id?: number; request_id?: number; user_id?: number; role?: string };
    read: boolean;
    created_at: string | null;
}
