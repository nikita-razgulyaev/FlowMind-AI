async function send_smtp_info(input) {
  return {
    host: "smtp.yandex.ru",
    port: 465,
    secure: true,
    email: (input && input.email) || null,
    note: "Используйте пароль приложения. Отправка — через узел email_send / connection.",
  };
}
module.exports = { send_smtp_info, handlers: { send_smtp_info } };
