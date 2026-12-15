async function call(webhookUrl, method, params) {
  const base = String(webhookUrl || "").replace(/\/?$/, "/");
  const url = base + method + ".json";
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(params || {}),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error("Bitrix HTTP " + res.status);
  if (data.error) throw new Error(data.error_description || data.error);
  return data.result !== undefined ? data.result : data;
}

async function crm_lead_add(input) {
  const { webhook_url, fields, title, name, phone, email } = input || {};
  const f = { ...(fields || {}) };
  if (title) f.TITLE = title;
  if (name) f.NAME = name;
  if (phone) f.PHONE = [{ VALUE: phone, VALUE_TYPE: "WORK" }];
  if (email) f.EMAIL = [{ VALUE: email, VALUE_TYPE: "WORK" }];
  return call(webhook_url, "crm.lead.add", { fields: f });
}

async function crm_deal_list(input) {
  const { webhook_url, filter, select } = input || {};
  return call(webhook_url, "crm.deal.list", { filter: filter || {}, select: select || ["ID", "TITLE", "STAGE_ID"] });
}

async function raw(input) {
  const { webhook_url, method, params } = input || {};
  if (!method) throw new Error("method required");
  return call(webhook_url, method, params || {});
}

module.exports = { crm_lead_add, crm_deal_list, raw, handlers: { crm_lead_add, crm_deal_list, raw } };
