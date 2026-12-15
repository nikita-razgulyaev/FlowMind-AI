async function api(method, params) {
  const q = new URLSearchParams({ ...params, v: params.v || "5.199" });
  const res = await fetch("https://api.vk.com/method/" + method + "?" + q.toString());
  const data = await res.json();
  if (data.error) throw new Error(data.error.error_msg || JSON.stringify(data.error));
  return data.response;
}

async function wall_post(input) {
  const { access_token, owner_id, message } = input || {};
  return api("wall.post", { access_token, owner_id, message: message || "" });
}

async function messages_send(input) {
  const { access_token, peer_id, message, random_id } = input || {};
  return api("messages.send", {
    access_token,
    peer_id,
    message: message || "",
    random_id: random_id || String(Date.now()),
  });
}

module.exports = { wall_post, messages_send, handlers: { wall_post, messages_send } };
