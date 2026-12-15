/**
 * Minimal example integration (Stage 4).
 * Does not ship secrets; credentials.use callback is provided by runtime.
 */
const { validateManifest } = require("../src/index.js");

const manifest = {
  slug: "example-crm",
  name: "Example CRM",
  version: "1.0.0",
  sdkVersion: "^0.1.0",
  description: "Example CRM integration",
  publisher: "FlowMind",
  category: "crm",
  auth: [
    {
      type: "api_key",
      name: "API Key",
      fields: [
        { key: "api_key", label: "API Key", type: "password", required: true, secret: true },
      ],
    },
  ],
  actions: [
    {
      key: "create_contact",
      name: "Create Contact",
      inputSchema: {
        type: "object",
        properties: {
          email: { type: "string", format: "email" },
          name: { type: "string" },
        },
        required: ["email"],
      },
      supportsIdempotency: true,
      sideEffectLevel: "reversible",
    },
  ],
  triggers: [],
  capabilities: {
    networkHosts: ["api.example-crm.com"],
    supportsIdempotency: true,
  },
};

const errors = validateManifest(manifest);
if (errors.length) {
  console.error("manifest invalid", errors);
  process.exit(1);
}

const ExampleCrmIntegration = {
  manifest,

  async validateConnection(_connection, context) {
    try {
      await context.credentials.use("validate_connection", async (secret) => {
        const response = await context.http.request(
          {
            method: "GET",
            url: "https://api.example-crm.com/v1/me",
            headers: { Authorization: `Bearer ${secret.api_key}` },
            timeoutMs: 8000,
          },
          context.signal
        );
        if (response.status < 200 || response.status >= 300) {
          throw new Error(`CRM responded with ${response.status}`);
        }
      });
      return { valid: true };
    } catch (error) {
      return {
        valid: false,
        message: error instanceof Error ? error.message : "Connection validation failed",
      };
    }
  },

  async executeAction(actionKey, input, context) {
    if (actionKey !== "create_contact") throw new Error(`Unsupported action: ${actionKey}`);
    return context.credentials.use("create_contact", async (secret) => {
      const response = await context.http.request(
        {
          method: "POST",
          url: "https://api.example-crm.com/v1/contacts",
          headers: {
            Authorization: `Bearer ${secret.api_key}`,
            "Idempotency-Key": input.idempotencyKey || input.nodeExecutionId || "",
          },
          body: input.input,
          timeoutMs: 10000,
        },
        context.signal
      );
      return { output: response.data, metadata: { statusCode: response.status } };
    });
  },

  handleError(error) {
    const message = error instanceof Error ? error.message : "Unknown CRM error";
    return {
      code: "EXAMPLE_CRM_ERROR",
      message,
      retryable: /timeout|temporarily unavailable|429|5\d\d/i.test(message),
    };
  },
};

module.exports = { ExampleCrmIntegration, manifest };
