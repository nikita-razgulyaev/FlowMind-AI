/** Типы для истории версий, веток, доступа по ссылке и совместной работы. */

export type Visibility = "private" | "link" | "public";
export type Role = "owner" | "editor" | "viewer";

export interface Commit {
    id: string;
    number: number;
    message: string;
    author: { id: number; name: string } | null;
    created_at: string | null;
    parent_id: string | null;
    branch_id: string | null;
    branch_name?: string | null;
    is_head: boolean;
    is_live: boolean;
}

export interface Branch {
    id: string;
    name: string;
    head_version_id: string | null;
    is_current: boolean;
}

export interface HistoryData {
    my_role: Role;
    current_branch_id: string;
    shown_branch_id: string;
    published_version_id: string | null;
    has_uncommitted: boolean;
    branches: Branch[];
    commits: Commit[];
}

export interface Collaborator {
    user_id: number;
    name: string;
    email: string;
    role: "editor" | "viewer";
}

export interface AccessRequest {
    id: number;
    user: { id: number; name: string; email: string };
    message: string;
    created_at: string | null;
}

export interface SharingData {
    public_id: string;
    visibility: Visibility;
    path: string;
    has_key: boolean;
    shared_version: { id: string; number: number; message: string } | null;
    collaborators: Collaborator[];
    requests: AccessRequest[];
}

export interface PublicWorkflow {
    public_id: string;
    name: string;
    description: string;
    visibility: Visibility;
    owner: string | null;
    forked_from: string | null;
    version: { id: string; number: number; message: string; created_at: string | null };
    nodes: Array<{ id: string; type: string; config: Record<string, unknown>; position?: { x: number; y: number } | null }>;
    edges: Array<{ id: string; from_node: string; to_node: string; type?: string; condition?: string | null }>;
    my_role: Role | null;
    workflow_id: number | null;
    request_status: "pending" | "approved" | "denied" | null;
    signed_in: boolean;
}

export interface SharedWithMe {
    id: number;
    name: string;
    description: string;
    role: "editor" | "viewer";
    public_id: string | null;
    owner: string;
    updated_at: string | null;
}
