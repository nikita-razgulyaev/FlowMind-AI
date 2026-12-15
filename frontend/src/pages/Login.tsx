import { useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api } from "../api/client";
import { useAuth } from "../store/auth";
import AuthLayout from "../components/auth/AuthLayout";
import { Alert, Button, Field } from "../components/common/ui";

export default function Login() {
    const { t } = useTranslation();
    const navigate = useNavigate();
    const location = useLocation();
    const startSession = useAuth((s) => s.startSession);
    const [email, setEmail] = useState("");
    const [password, setPassword] = useState("");
    const [mfaToken, setMfaToken] = useState<string | null>(null);
    const [totp, setTotp] = useState("");
    const [error, setError] = useState<string | null>(null);
    const [needsVerification, setNeedsVerification] = useState(false);
    const [notice, setNotice] = useState<string | null>(null);
    const [loading, setLoading] = useState(false);
    const from = (location.state as { from?: string } | null)?.from ?? "/";

    const finishSession = async (accessToken: string) => {
        await startSession(accessToken);
        navigate(from, { replace: true });
    };

    const submit = async (e: FormEvent) => {
        e.preventDefault();
        setLoading(true);
        setError(null);
        setNeedsVerification(false);

        if (mfaToken) {
            const { data, error: err } = await api.loginMfa(mfaToken, totp);
            setLoading(false);
            if (data?.access_token) {
                await finishSession(data.access_token);
                return;
            }
            setError(err ?? t("errors.unknown"));
            return;
        }

        const { data, error: err, code } = await api.login(email, password);
        setLoading(false);
        if (data?.mfa_required && data.mfa_token) {
            setMfaToken(data.mfa_token);
            setNotice("Введите код из приложения-аутентификатора или recovery-код");
            return;
        }
        if (data?.access_token) {
            await finishSession(data.access_token);
            return;
        }
        setNeedsVerification(code === "email_not_verified");
        setError(err ?? t("errors.unknown"));
    };

    const resend = async () => {
        const { data } = await api.resendVerification(email);
        setNotice(data?.dev_link ? `${t("auth.verificationSent")} ${data.dev_link}` : t("auth.verificationSent"));
    };

    return (
        <AuthLayout title={t("auth.loginTitle")} subtitle={t("auth.loginSubtitle")}>
            <form onSubmit={submit} className="space-y-4">
                {!mfaToken ? (
                    <>
                        <Field label={t("auth.email")} type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} />
                        <Field label={t("auth.password")} type="password" required autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
                    </>
                ) : (
                    <Field label="Код 2FA" type="text" inputMode="numeric" required autoComplete="one-time-code" value={totp} onChange={(e) => setTotp(e.target.value)} placeholder="6 цифр" />
                )}
                {error && <Alert type="error">{error}</Alert>}
                {needsVerification && (
                    <button type="button" onClick={resend} className="text-sm text-blue-600 hover:underline">
                        {t("auth.resendVerification")}
                    </button>
                )}
                {notice && (
                    <Alert type="info">
                        <span className="break-all">{notice}</span>
                    </Alert>
                )}
                <Button type="submit" loading={loading} className="w-full">
                    {mfaToken ? "Подтвердить" : t("auth.login")}
                </Button>
                {mfaToken && (
                    <button
                        type="button"
                        className="w-full text-sm text-gray-500 hover:underline"
                        onClick={() => {
                            setMfaToken(null);
                            setTotp("");
                            setNotice(null);
                        }}
                    >
                        Назад
                    </button>
                )}
            </form>
            {!mfaToken && (
                <div className="mt-5 flex justify-between text-sm">
                    <Link to="/forgot-password" className="text-gray-500 hover:text-gray-700">
                        {t("auth.forgot")}
                    </Link>
                    <Link to="/register" className="text-blue-600 hover:underline">
                        {t("auth.noAccount")}
                    </Link>
                </div>
            )}
        </AuthLayout>
    );
}
