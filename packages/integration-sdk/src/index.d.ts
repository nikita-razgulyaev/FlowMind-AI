/** FlowMind Integration SDK — minimum contract (Stage 4) */

export type JsonValue =
  | string
  | number
  | boolean
  | null
  | JsonValue[]
  | { [key: string]: JsonValue };

export type JsonObject = { [key: string]: JsonValue };

export type AuthType =
  | "api_key"
  | "oauth2"
  | "bearer"
  | "basic"
  | "none";

export interface AuthField {
  key: string;
  label: string;
  type: "string" | "password" | "url";
  required?: boolean;
  secret?: boolean;
}

export interface AuthScheme {
  type: AuthType;
  name: string;
  fields?: AuthField[];
}

export interface ActionDefinition {
  key: string;
  name: string;
  description?: string;
  inputSchema?: JsonObject;
  outputSchema?: JsonObject;
  supportsIdempotency?: boolean;
  sideEffectLevel?: "none" | "reversible" | "irreversible";
}

export interface TriggerDefinition {
  key: string;
  name: string;
  description?: string;
  mode?: "webhook" | "polling" | "schedule" | "event";
  inputSchema?: JsonObject;
}

export interface IntegrationManifest {
  slug: string;
  name: string;
  version: string;
  sdkVersion: string;
  description?: string;
  publisher?: string;
  category?: string;
  auth: AuthScheme[];
  actions: ActionDefinition[];
  triggers?: TriggerDefinition[];
  capabilities?: {
    networkHosts?: string[];
    supportsIdempotency?: boolean;
  };
}

export interface IntegrationContext {
  signal?: AbortSignal;
  executionId?: string;
  nodeExecutionId?: string;
  idempotencyKey?: string;
  http: {
    request: <T = unknown>(
      opts: {
        method: string;
        url: string;
        headers?: Record<string, string>;
        body?: unknown;
        timeoutMs?: number;
      },
      signal?: AbortSignal
    ) => Promise<{ status: number; data: T; headers: Record<string, string> }>;
  };
  credentials?: {
    use: <T>(
      purpose: string,
      fn: (secret: Record<string, string>) => Promise<T>
    ) => Promise<T>;
  };
  log?: (level: "info" | "warn" | "error", message: string, meta?: JsonObject) => void;
}

export interface ConnectionConfig {
  authType: AuthType;
  config?: JsonObject;
}

export interface ActionInput {
  input: JsonObject;
  idempotencyKey?: string;
  nodeExecutionId?: string;
}

export interface ActionResult {
  output: JsonValue;
  metadata?: JsonObject;
}

export interface ValidationResult {
  valid: boolean;
  message?: string;
}

export interface NormalizedIntegrationError {
  code: string;
  message: string;
  retryable?: boolean;
}

export interface FlowMindIntegration {
  manifest: IntegrationManifest;
  initialize?(context: IntegrationContext): Promise<void>;
  validateConnection(
    connection: ConnectionConfig,
    context: IntegrationContext
  ): Promise<ValidationResult>;
  testConnection?(
    connection: ConnectionConfig,
    context: IntegrationContext
  ): Promise<ValidationResult>;
  executeAction(
    actionKey: string,
    input: ActionInput,
    context: IntegrationContext
  ): Promise<ActionResult>;
  registerTrigger?(
    triggerKey: string,
    config: JsonObject,
    context: IntegrationContext
  ): Promise<{ mode: string; externalId?: string; callbackUrl?: string }>;
  handleError?(error: unknown, context: IntegrationContext): NormalizedIntegrationError;
}

export function validateManifest(manifest: IntegrationManifest): string[];
