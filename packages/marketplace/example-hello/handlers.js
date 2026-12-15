/** Optional Node handlers for hello-world package. */
async function greet(input) {
  const name = (input && (input.name || input.input)) || "world";
  return { message: `Hello from handlers.js, ${name}!` };
}
module.exports = { greet, handlers: { greet } };
