function baseUrl(subdomain) {
  return "https://" + String(subdomain).replace(/\\.amocrm\\.ru$/, "") + ".amocrm.ru";
}

async function create_lead(input) {
  const { subdomain, access_token, name, price, pipeline_id } = input || {};
  const body = [{ name: name || "Lead", price: price || 0 }];
  if (pipeline_id) body[0].pipeline_id = pipeline_id;
  const res = await fetch(baseUrl(subdomain) + "/api/v4/leads", {
    method: "POST",
    headers: {
      Authorization: "Bearer " + access_token,
      "Content-Type": "application/json",
    },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error("amoCRM " + res.status + " " + JSON.stringify(data));
  return data;
}

async function list_leads(input) {
  const { subdomain, access_token, limit } = input || {};
  const res = await fetch(baseUrl(subdomain) + "/api/v4/leads?limit=" + (limit || 20), {
    headers: { Authorization: "Bearer " + access_token },
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error("amoCRM " + res.status);
  return data;
}

module.exports = { create_lead, list_leads, handlers: { create_lead, list_leads } };
