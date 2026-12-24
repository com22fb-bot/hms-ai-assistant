"use client";

import { adminLabel } from "@/lib/i18n/adminLabels";
import {
  Activity,
  CalendarClock,
  ArrowLeft,
  CreditCard,
  Gauge,
  Wallet,
  Inbox,
  Info,
  Loader2,
  MessageSquareWarning,
  RefreshCw,
  Server,
  Shield,
  Tag,
  Users,
  ScrollText,
  Mail,
} from "lucide-react";
import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";

import { ConfirmEmailGate } from "@/components/auth/ConfirmEmailGate";
import { useAppAuth } from "@/hooks/useAppAuth";
import { PRODUCT_APP_ORIGIN } from "@/lib/adminCanonical";
import { LanguageProvider } from "@/lib/i18n/LanguageProvider";
import { HmsApiError, hmsJson } from "@/lib/hmsApi";
import "@/app/admin/admin.css";
import { AdminLogin } from "@/app/admin/AdminLogin";
import { ContactInbox } from "@/app/admin/ContactInbox";
import AttentionPanel from "@/app/admin/AttentionPanel";
import { ExpensesPanel } from "@/app/admin/ExpensesPanel";
import { PerformancePanel } from "@/app/admin/PerformancePanel";
import { ToolsAgenda } from "@/app/admin/ToolsAgenda";
import { HealthBar } from "@/app/admin/HealthBar";
import { InfoPanel } from "@/app/admin/InfoPanel";
import { EventsPanel } from "@/app/admin/EventsPanel";
import { AgendaVivo } from "@/app/admin/AgendaVivo";
import { OverviewDashboard } from "@/app/admin/OverviewDashboard";
import { PaymentsAgenda } from "@/app/admin/PaymentsAgenda";
import { MailboxesPanel } from "@/app/admin/MailboxesPanel";

type AdminTab =
  | "overview"
  | "agenda"
  | "users"
  | "billing"
  | "messages"
  | "feedback"
  | "promotions"
  | "system"
  | "performance"
  | "expenses"
  | "info"
  | "events"
  | "mailboxes";

type OverviewResponse = {
  status: string;
  counts: {
    users: number | null;
    trials_active: number | null;
    active_paid: number | null;
    mailbox_connected: number | null;
    feedback_open: number | null;
    signed_up_no_product_use_24h: number | null;
    contact_nuevo?: number | null;
    contact_unread?: number | null;
  };
  schema?: {
    migrations_hint?: string | null;
  };
  product_health?: string;
  notes?: {
    account_vs_mailbox?: string;
  };
};

type UsersResponse = {
  users: Array<{
    id: string;
    email?: string | null;
    full_name?: string | null;
    is_active?: boolean;
    created_at?: string;
    country_code?: string | null;
    mailbox_connected?: boolean;
    subscription_status?: string | null;
    plan_code?: string | null;
    first_product_use_at?: string | null;
    protected?: boolean;
    is_test?: boolean;
    trial_started_at?: string | null;
    trial_ends_at?: string | null;
    messages_saved?: number | null;
    mail_counts_status?: "ok" | "error";
    mailboxes?: Array<{
      account_id: string;
      provider?: string | null;
      email?: string | null;
      status?: string | null;
      last_sync_at?: string | null;
      messages: number;
    }> | null;
  }>;
  total: number;
  mail_counts_status?: "ok" | "error";
};

type BillingResponse = {
  stub?: boolean;
  note?: string;
  summary: {
    customers: number;
    subscriptions_active: number;
    subscriptions_trialing: number;
    events_recorded: number;
    charges_cents: number;
    deposits_cents: number;
    app_expenses_cents: number;
    net_cash_cents_stub: number;
    currency_default: string;
  };
  geo_subscribed_stub: Array<{ country_code: string; users: number }>;
};

type FeedbackResponse = {
  feedback: Array<{
    id: string;
    kind: string;
    status: string;
    subject?: string;
    body: string;
    contact_email?: string | null;
    created_at?: string;
  }>;
  total: number;
};

type PromotionsResponse = {
  promotions: Array<{
    id: string;
    code: string;
    title?: string;
    discount_type: string;
    discount_value: number;
    is_active: boolean;
    redemption_count?: number;
    max_redemptions?: number | null;
    created_at?: string;
  }>;
  total: number;
};

type HealthResponse = {
  status: string;
  version?: string;
  deploy_marker?: string;
  database?: { ok?: boolean; detail?: string };
  process?: {
    process_uptime_seconds?: number;
    process_memory_rss_mb?: number | null;
    process_cpu_percent?: number | null;
    source?: string;
    host?: string;
    external_apm?: {
      sentry?: boolean;
      datadog?: boolean;
      note?: string;
    };
  };
  admin_configured?: boolean;
  admin_allowlist_count?: number;
};

const TABS: Array<{ id: AdminTab; label: string; icon: typeof Activity }> = [
  { id: "overview", label: "Resumen", icon: Activity },
  { id: "agenda", label: "Agenda en vivo", icon: CalendarClock },
  { id: "users", label: "Usuarios", icon: Users },
  { id: "mailboxes", label: "Buzones", icon: Mail },
  { id: "billing", label: "Cobros", icon: CreditCard },
  { id: "expenses", label: "Mis gastos", icon: Wallet },
  { id: "info", label: "Información", icon: Info },
  { id: "messages", label: "Mensajes", icon: Inbox },
  { id: "feedback", label: "Quejas e ideas", icon: MessageSquareWarning },
  { id: "promotions", label: "Promociones", icon: Tag },
  { id: "performance", label: "Rendimiento", icon: Gauge },
  { id: "events", label: "Bitácora", icon: ScrollText },
  { id: "system", label: "Sistema", icon: Server },
];

function formatWhen(value?: string | null): string {
  if (!value) return "—";
  try {
    return new Date(value).toLocaleString("es-MX", {
      dateStyle: "medium",
      timeStyle: "short",
    });
  } catch {
    return value;
  }
}

function AdminPasswordReset({
  onUpdatePassword,
  onCancel,
}: {
  onUpdatePassword: (password: string) => Promise<void>;
  onCancel: () => Promise<void>;
}) {
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    if (password.length < 8) {
      setError("La nueva contraseña Donexto debe tener al menos 8 caracteres.");
      return;
    }
    if (password !== confirmation) {
      setError("Las dos contraseñas no coinciden.");
      return;
    }
    setBusy(true);
    try {
      await onUpdatePassword(password);
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : "No fue posible actualizar la contraseña Donexto.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="dx-admin-login">
      <form className="dx-admin__form" onSubmit={(event) => void submit(event)}>
        <h1>Nueva contraseña</h1>
        <p>Elige la contraseña de tu cuenta Donexto. El panel sigue en español.</p>
        <label>
          Contraseña
          <input
            required
            type="password"
            autoComplete="new-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </label>
        <label>
          Confirmar
          <input
            required
            type="password"
            autoComplete="new-password"
            value={confirmation}
            onChange={(event) => setConfirmation(event.target.value)}
          />
        </label>
        {error && <p className="dx-admin__alert is-error">{error}</p>}
        <button type="submit" className="dx-admin__btn" disabled={busy}>
          {busy ? "Guardando…" : "Guardar contraseña"}
        </button>
        <button
          type="button"
          className="dx-admin__btn dx-admin__btn--ghost"
          onClick={() => void onCancel()}
        >
          Cancelar
        </button>
      </form>
    </div>
  );
}

function AdminPage() {
  const {
    session,
    loading: authLoading,
    needsEmailConfirm,
    signIn,
    sendDonextoVerifyEmail,
    signOut,
    refreshSession,
    passwordRecovery,
    updatePassword,
    cancelPasswordRecovery,
  } = useAppAuth();
  const [tab, setTab] = useState<AdminTab>("overview");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [forbidden, setForbidden] = useState(false);

  const [overview, setOverview] = useState<OverviewResponse | null>(null);
  const [users, setUsers] = useState<UsersResponse | null>(null);
  const [billing, setBilling] = useState<BillingResponse | null>(null);
  const [feedback, setFeedback] = useState<FeedbackResponse | null>(null);
  const [promotions, setPromotions] = useState<PromotionsResponse | null>(null);
  const [health, setHealth] = useState<HealthResponse | null>(null);

  const [feedbackForm, setFeedbackForm] = useState({
    kind: "suggestion",
    subject: "",
    body: "",
  });
  const [promoForm, setPromoForm] = useState({
    code: "",
    title: "",
    discount_type: "percent",
    discount_value: 10,
  });
  const [saving, setSaving] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [courtesyId, setCourtesyId] = useState<string | null>(null);
  const [contactUnread, setContactUnread] = useState(0);
  const [contactFocus, setContactFocus] = useState<string | null>(null);
  const [inboxReload, setInboxReload] = useState(0);

  const onContactUnread = useCallback((count: number) => {
    setContactUnread(count);
  }, []);

  const sessionEmail = session?.email ?? "";

  const loadTab = useCallback(
    async (target: AdminTab) => {
      if (!session) return;
      if (target === "messages" || target === "performance" || target === "expenses" || target === "info" || target === "events" || target === "agenda") {
        setError(null);
        setForbidden(false);
        setLoading(false);
        return;
      }
      setLoading(true);
      setError(null);
      setForbidden(false);

      try {
        if (target === "overview") {
          const data = await hmsJson<OverviewResponse>(
            "/api/hms/admin/overview",
            { cache: "no-store" },
          );
          setOverview(data);
        } else if (target === "users" || target === "mailboxes") {
          const data = await hmsJson<UsersResponse>(
            "/api/hms/admin/users?limit=80",
            { cache: "no-store" },
          );
          setUsers(data);
        } else if (target === "billing") {
          const data = await hmsJson<BillingResponse>(
            "/api/hms/admin/billing/summary",
            { cache: "no-store" },
          );
          setBilling(data);
        } else if (target === "feedback") {
          const data = await hmsJson<FeedbackResponse>(
            "/api/hms/admin/feedback?limit=80",
            { cache: "no-store" },
          );
          setFeedback(data);
        } else if (target === "promotions") {
          const data = await hmsJson<PromotionsResponse>(
            "/api/hms/admin/promotions?limit=80",
            { cache: "no-store" },
          );
          setPromotions(data);
        } else if (target === "system") {
          const data = await hmsJson<HealthResponse>(
            "/api/hms/admin/health-extended",
            { cache: "no-store" },
          );
          setHealth(data);
        }
      } catch (err) {
        if (err instanceof HmsApiError) {
          if (err.status === 403 || err.status === 503) {
            setForbidden(true);
          }
          setError(err.message);
        } else {
          setError(
            err instanceof Error
              ? err.message
              : "No fue posible cargar el panel de administración.",
          );
        }
      } finally {
        setLoading(false);
      }
    },
    [session],
  );

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const openMessages = params.get("tab") === "mensajes";
    const openAgenda = params.get("tab") === "agenda";
    const focus = params.get("id");
    if (!openMessages && !openAgenda && !focus) return;
    const frame = window.requestAnimationFrame(() => {
      if (openMessages) setTab("messages");
      if (openAgenda) setTab("agenda");
      if (focus) setContactFocus(focus);
    });
    return () => window.cancelAnimationFrame(frame);
  }, []);

  useEffect(() => {
    if (authLoading) return;
    if (!session) return;
    const frame = window.requestAnimationFrame(() => {
      void loadTab(tab);
    });
    return () => window.cancelAnimationFrame(frame);
  }, [authLoading, session, tab, loadTab]);

  useEffect(() => {
    if (!session) return;
    let cancelled = false;
    void hmsJson<{ unread: number }>(
      "/api/hms/admin/contact-messages?limit=1",
      { cache: "no-store" },
    )
      .then((data) => {
        if (!cancelled) setContactUnread(data.unread || 0);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [session]);

  const headerMeta = useMemo(() => {
    // No se muestra el correo del administrador en pantalla (capturas, pantallas compartidas).
    if (!sessionEmail) return "Sin sesión";
    return "Sesión de administrador";
  }, [sessionEmail]);

  async function onToggleComplimentary(userId: string, email: string | null | undefined, isComplimentary: boolean) {
    if (!userId || courtesyId) return;
    const label = email || userId;
    setCourtesyId(userId);
    setError(null);
    try {
      if (isComplimentary) {
        const ok = window.confirm(`¿Revocar la licencia de cortesía de ${label}?`);
        if (!ok) return;
        await hmsJson(`/api/hms/admin/users/${encodeURIComponent(userId)}/complimentary`, { method: "DELETE" });
      } else {
        const note = window.prompt(`Nota para la cortesía de ${label} (ej. Familiar / Conocido):`, "Cortesía Donexto");
        if (note === null) return;
        await hmsJson(`/api/hms/admin/users/${encodeURIComponent(userId)}/complimentary`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ note: note.trim() || "Cortesía Donexto" }),
        });
      }
      await loadTab("users");
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo actualizar la licencia de cortesía.");
    } finally {
      setCourtesyId(null);
    }
  }

  async function onDeleteUser(userId: string, email: string | null | undefined) {
    if (!userId || deletingId) return;
    const label = email || userId;
    const confirmed = window.confirm(
      `¿Borrar la cuenta de prueba ${label}? Se borran todos sus datos: correos, buzones, casos, clasificaciones y credenciales, sin respaldo. Esta acción no se puede deshacer.`,
    );
    if (!confirmed) return;
    setDeletingId(userId);
    setError(null);
    try {
      await hmsJson(`/api/hms/admin/users/${encodeURIComponent(userId)}`, {
        method: "DELETE",
      });
      await loadTab("users");
    } catch (err) {
      setError(
        err instanceof HmsApiError
          ? err.message
          : "No se pudo borrar esa cuenta.",
      );
    } finally {
      setDeletingId(null);
    }
  }

  async function onCreateFeedback(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    try {
      await hmsJson("/api/hms/admin/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(feedbackForm),
      });
      setFeedbackForm({ kind: "suggestion", subject: "", body: "" });
      await loadTab("feedback");
    } catch (err) {
      setError(
        err instanceof HmsApiError
          ? err.message
          : "No se pudo registrar la queja o idea.",
      );
    } finally {
      setSaving(false);
    }
  }

  async function onCreatePromo(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    try {
      await hmsJson("/api/hms/admin/promotions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(promoForm),
      });
      setPromoForm({
        code: "",
        title: "",
        discount_type: "percent",
        discount_value: 10,
      });
      await loadTab("promotions");
    } catch (err) {
      setError(
        err instanceof HmsApiError
          ? err.message
          : "No se pudo crear la promoción.",
      );
    } finally {
      setSaving(false);
    }
  }

  if (authLoading) {
    return (
      <div className="dx-admin dx-admin--center">
        <Loader2 className="dx-admin__spin" size={28} />
        <p>Cargando sesión Donexto…</p>
      </div>
    );
  }

  if (passwordRecovery) {
    return (
      <AdminPasswordReset
        onUpdatePassword={updatePassword}
        onCancel={cancelPasswordRecovery}
      />
    );
  }

  if (!session) {
    // Owner login, not the consumer "Conecta Gmail" screen.
    return <AdminLogin onSignIn={signIn} />;
  }

  if (needsEmailConfirm) {
    return (
      <ConfirmEmailGate
        email={session.email}
        onResend={sendDonextoVerifyEmail}
        onRefresh={refreshSession}
        onSignOut={signOut}
      />
    );
  }

  return (
    <div className="dx-admin dx-admin--shell">
      <header className="dx-admin__header">
        <div className="dx-admin__brand">
          <Shield size={22} aria-hidden />
          <div>
            <p className="dx-admin__eyebrow">Donexto · Operaciones</p>
            <h1>Centro de control</h1>
          </div>
        </div>
        <div className="dx-admin__header-actions">
          <span className="dx-admin__session" title={headerMeta}>
            {headerMeta}
          </span>
          <button
            type="button"
            className="dx-admin__btn dx-admin__btn--ghost"
            onClick={() => {
              if (tab === "messages") setInboxReload((value) => value + 1);
              void loadTab(tab);
            }}
            disabled={loading}
          >
            <RefreshCw size={16} />
            Click para actualizar
          </button>
          <a href={PRODUCT_APP_ORIGIN} className="dx-admin__btn dx-admin__btn--ghost">
            <ArrowLeft size={16} />
            Click para ir a la app
          </a>
          <button
            type="button"
            className="dx-admin__btn"
            onClick={() => void signOut()}
          >
            Click para cerrar sesión
          </button>
        </div>
      </header>

      <nav className="dx-admin__nav" aria-label="Secciones de administración">
        <div className="dx-admin__navbrand" aria-hidden>
          <span className="dx-admin__logo">D</span>Donexto
        </div>
        {TABS.map((item) => {
          const Icon = item.icon;
          return (
            <button
              key={item.id}
              type="button"
              className={
                tab === item.id
                  ? "dx-admin__tab is-active"
                  : "dx-admin__tab"
              }
              onClick={() => setTab(item.id)}
            >
              <Icon size={16} />
              {item.label}
              {item.id === "messages" && contactUnread > 0 && (
                <span
                  className="dx-admin__badge"
                  aria-label={`${contactUnread} mensajes por atender`}
                >
                  {contactUnread}
                </span>
              )}
            </button>
          );
        })}
      </nav>

      <main className="dx-admin__main">
        {error && (
          <div
            className={
              forbidden
                ? "dx-admin__alert is-warn"
                : "dx-admin__alert is-error"
            }
            role="alert"
          >
            {error}
            {forbidden && (
              <p className="dx-admin__hint">
                Tu correo debe estar en <code>ADMIN_EMAILS</code> del backend
                (p. ej. <code>hmcelinfo@gmail.com</code>).
              </p>
            )}
          </div>
        )}

        {loading && !forbidden && (
          <div className="dx-admin__loading">
            <Loader2 className="dx-admin__spin" size={20} />
            Cargando…
          </div>
        )}

        {!forbidden && tab === "overview" && overview && (
          <section className="dx-admin__section">
            <header className="dx-admin__section-head">
              <h2>Resumen operativo</h2>
              <p>
                Salud del producto, pruebas free 24&nbsp;h, cobros y quejas.
                Cuenta Donexto ≠ buzón conectado.
              </p>
            </header>
            <OverviewDashboard counts={overview.counts} onOpen={setTab} />
            <AttentionPanel />
            {overview.schema?.migrations_hint && (
              <p className="dx-admin__hint">
                Esquema: {overview.schema.migrations_hint}
              </p>
            )}
            {overview.notes?.account_vs_mailbox && (
              <p className="dx-admin__note">
                {overview.notes.account_vs_mailbox}
              </p>
            )}
          </section>
        )}

        {!forbidden && tab === "users" && users && (
          <section className="dx-admin__section">
            <header className="dx-admin__section-head">
              <h2>Usuarios</h2>
              <p>
                Cuentas actuales en Supabase Auth. Borrar quita la cuenta de
                prueba, el perfil y el espacio de trabajo para poder repetir
                el alta. No puedes borrar tu sesión ni un correo de
                ADMIN_EMAILS.
              </p>
            </header>
            <div className="dx-admin__table-wrap">
              <table className="dx-admin__table">
                <thead>
                  <tr>
                    <th>Correo</th>
                    <th>Nombre</th>
                    <th>Buzones · Correos guardados</th>
                    <th>Plan / estado</th>
                    <th>Alta</th>
                    <th>Acciones</th>
                  </tr>
                </thead>
                <tbody>
                  {users.users.length === 0 && (
                    <tr>
                      <td colSpan={6}>Sin usuarios en Supabase Auth.</td>
                    </tr>
                  )}
                  {users.users.map((user) => (
                    <tr key={user.id}>
                      <td>{user.email || "—"}</td>
                      <td>{user.full_name || "—"}</td>
                      <td className="dx-admin__mail">
                        {user.mail_counts_status === "error" || user.messages_saved == null ? (
                          <span className="dx-admin__pill is-warn" title="No se pudo consultar el conteo">
                            Error de consulta
                          </span>
                        ) : !user.mailboxes || user.mailboxes.length === 0 ? (
                          <span className="dx-admin__pill">Sin buzón · 0</span>
                        ) : (
                          <details>
                            <summary>
                              <strong>{user.messages_saved.toLocaleString("es-MX")}</strong>{" "}
                              en {user.mailboxes.length}{" "}
                              {user.mailboxes.length === 1 ? "buzón" : "buzones"}
                            </summary>
                            <ul className="dx-admin__mail-list">
                              {user.mailboxes.map((box) => (
                                <li key={box.account_id}>
                                  <span className="dx-admin__mail-addr">{box.email || box.provider || "Buzón"}</span>{" "}
                                  <strong>{box.messages.toLocaleString("es-MX")}</strong>
                                  <small>
                                    {" · "}
                                    {adminLabel(box.status || "desconocido")}
                                    {" · última sincronización: "}
                                    {box.last_sync_at ? formatWhen(box.last_sync_at) : "desconocida"}
                                  </small>
                                </li>
                              ))}
                            </ul>
                          </details>
                        )}
                      </td>
                      <td>
                        {adminLabel(user.plan_code)}{" "}
                        {user.subscription_status
                          ? `(${adminLabel(user.subscription_status)})`
                          : ""}
                        {user.is_test ? (
                          <span className="dx-admin__pill" title="Cuenta de prueba">
                            Prueba
                          </span>
                        ) : null}
                      </td>
                      <td>{formatWhen(user.created_at)}</td>
                      <td>
                        <button
                          type="button"
                          className="dx-admin__btn dx-admin__btn--ghost"
                          style={{ marginRight: 6 }}
                          disabled={courtesyId !== null}
                          onClick={() =>
                            void onToggleComplimentary(
                              user.id,
                              user.email,
                              user.plan_code === "complimentary",
                            )
                          }
                        >
                          {courtesyId === user.id
                            ? "Guardando…"
                            : user.plan_code === "complimentary"
                              ? "Revocar cortesía"
                              : "Dar cortesía"}
                        </button>
                        <button
                          type="button"
                          className="dx-admin__btn dx-admin__btn--danger"
                          disabled={Boolean(user.protected) || deletingId !== null}
                          onClick={() => void onDeleteUser(user.id, user.email)}
                        >
                          {deletingId === user.id
                            ? "Borrando…"
                            : user.protected
                              ? "Protegido"
                              : "Borrar"}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {!forbidden && tab === "mailboxes" && users && <MailboxesPanel users={users.users} />}

        {!forbidden && tab === "billing" && billing && (
          <section className="dx-admin__section">
            <header className="dx-admin__section-head">
              <h2>Cobros y gastos</h2>
              <p>
                Stub provider-agnostic (Stripe/PayPal después). No hay Checkout
                real todavía.
              </p>
            </header>
            {billing.stub && (
              <p className="dx-admin__note">{billing.note}</p>
            )}
            <p className="dx-admin__note">Cobros a clientes: Pendiente de instrumentación (Stripe no está activado). Los gastos propios viven en «Mis gastos». Ninguna cifra aquí es simulada.</p>
          </section>
        )}

        {!forbidden && tab === "messages" && (
          <ContactInbox
            onUnread={onContactUnread}
            initialId={contactFocus}
            reloadToken={inboxReload}
          />
        )}

        {!forbidden && tab === "feedback" && (
          <section className="dx-admin__section">
            <header className="dx-admin__section-head">
              <h2>Quejas y sugerencias</h2>
              <p>
                Registro manual por ahora. El endpoint público de usuarios
                llegará después.
              </p>
            </header>
            <form className="dx-admin__form" onSubmit={onCreateFeedback}>
              <label>
                Tipo
                <select
                  value={feedbackForm.kind}
                  onChange={(e) =>
                    setFeedbackForm((prev) => ({
                      ...prev,
                      kind: e.target.value,
                    }))
                  }
                >
                  <option value="suggestion">Sugerencia</option>
                  <option value="complaint">Queja</option>
                  <option value="bug">Falla</option>
                  <option value="other">Otro</option>
                </select>
              </label>
              <label>
                Asunto
                <input
                  value={feedbackForm.subject}
                  onChange={(e) =>
                    setFeedbackForm((prev) => ({
                      ...prev,
                      subject: e.target.value,
                    }))
                  }
                  placeholder="Breve"
                />
              </label>
              <label className="dx-admin__full">
                Detalle
                <textarea
                  required
                  rows={3}
                  value={feedbackForm.body}
                  onChange={(e) =>
                    setFeedbackForm((prev) => ({
                      ...prev,
                      body: e.target.value,
                    }))
                  }
                  placeholder="Describe la queja o idea…"
                />
              </label>
              <button
                type="submit"
                className="dx-admin__btn"
                disabled={saving}
              >
                {saving ? "Guardando…" : "Registrar"}
              </button>
            </form>
            <div className="dx-admin__table-wrap">
              <table className="dx-admin__table">
                <thead>
                  <tr>
                    <th>Tipo</th>
                    <th>Estado</th>
                    <th>Asunto</th>
                    <th>Contacto</th>
                    <th>Fecha</th>
                  </tr>
                </thead>
                <tbody>
                  {(feedback?.feedback || []).length === 0 && (
                    <tr>
                      <td colSpan={5}>Sin quejas ni ideas todavía.</td>
                    </tr>
                  )}
                  {(feedback?.feedback || []).map((row) => (
                    <tr key={row.id}>
                      <td>{adminLabel(row.kind)}</td>
                      <td>{adminLabel(row.status)}</td>
                      <td title={row.body}>
                        {row.subject || row.body.slice(0, 80)}
                      </td>
                      <td>{row.contact_email || "—"}</td>
                      <td>{formatWhen(row.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {!forbidden && tab === "promotions" && (
          <section className="dx-admin__section">
            <header className="dx-admin__section-head">
              <h2>Cupones y ofertas</h2>
              <p>
                Alta de códigos stub. Redención en Checkout llegará con Stripe.
              </p>
            </header>
            <form className="dx-admin__form" onSubmit={onCreatePromo}>
              <label>
                Código
                <input
                  required
                  minLength={3}
                  value={promoForm.code}
                  onChange={(e) =>
                    setPromoForm((prev) => ({
                      ...prev,
                      code: e.target.value.toUpperCase(),
                    }))
                  }
                  placeholder="BIENVENIDA10"
                />
              </label>
              <label>
                Título
                <input
                  value={promoForm.title}
                  onChange={(e) =>
                    setPromoForm((prev) => ({
                      ...prev,
                      title: e.target.value,
                    }))
                  }
                  placeholder="Descuento de lanzamiento"
                />
              </label>
              <label>
                Tipo
                <select
                  value={promoForm.discount_type}
                  onChange={(e) =>
                    setPromoForm((prev) => ({
                      ...prev,
                      discount_type: e.target.value,
                    }))
                  }
                >
                  <option value="percent">Porcentaje</option>
                  <option value="fixed_cents">Monto fijo (centavos)</option>
                  <option value="trial_extension_hours">
                    Extender prueba (horas)
                  </option>
                </select>
              </label>
              <label>
                Valor
                <input
                  type="number"
                  min={0}
                  value={promoForm.discount_value}
                  onChange={(e) =>
                    setPromoForm((prev) => ({
                      ...prev,
                      discount_value: Number(e.target.value) || 0,
                    }))
                  }
                />
              </label>
              <button
                type="submit"
                className="dx-admin__btn"
                disabled={saving}
              >
                {saving ? "Creando…" : "Crear cupón"}
              </button>
            </form>
            <div className="dx-admin__table-wrap">
              <table className="dx-admin__table">
                <thead>
                  <tr>
                    <th>Código</th>
                    <th>Título</th>
                    <th>Descuento</th>
                    <th>Activo</th>
                    <th>Usos</th>
                  </tr>
                </thead>
                <tbody>
                  {(promotions?.promotions || []).length === 0 && (
                    <tr>
                      <td colSpan={5}>Sin promociones.</td>
                    </tr>
                  )}
                  {(promotions?.promotions || []).map((row) => (
                    <tr key={row.id}>
                      <td>
                        <code>{row.code}</code>
                      </td>
                      <td>{row.title || "—"}</td>
                      <td>
                        {row.discount_type}: {row.discount_value}
                      </td>
                      <td>{row.is_active ? "Sí" : "No"}</td>
                      <td>
                        {row.redemption_count ?? 0}
                        {row.max_redemptions != null
                          ? ` / ${row.max_redemptions}`
                          : ""}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {!forbidden && tab === "performance" && <><ToolsAgenda /><PerformancePanel /></>}
        {!forbidden && tab === "expenses" && <><PaymentsAgenda /><ExpensesPanel /></>}
        {!forbidden && tab === "info" && <InfoPanel />}
        {!forbidden && tab === "events" && <EventsPanel />}
        {!forbidden && tab === "agenda" && <AgendaVivo />}

        {!forbidden && tab === "system" && <HealthBar />}
        {!forbidden && tab === "system" && health && (
          <section className="dx-admin__section">
            <header className="dx-admin__section-head">
              <h2>Salud del sistema</h2>
              <p>
                Métricas del proceso backend (no CPU del host Railway). APM
                externo es opcional.
              </p>
            </header>
            <div className="dx-admin__kpis">
              <article>
                <span>Estado</span>
                <strong>{adminLabel(health.status)}</strong>
              </article>
              <article>
                <span>Versión</span>
                <strong>{health.version || "—"}</strong>
              </article>
              <article>
                <span>Uptime (s)</span>
                <strong>
                  {health.process?.process_uptime_seconds ?? "—"}
                </strong>
              </article>
              <article>
                <span>Memoria RSS (MB)</span>
                <strong>
                  {health.process?.process_memory_rss_mb ?? "—"}
                </strong>
              </article>
              <article>
                <span>CPU proceso %</span>
                <strong>
                  {health.process?.process_cpu_percent ?? "—"}
                </strong>
              </article>
              <article>
                <span>Origen métrica</span>
                <strong>{health.process?.source || "—"}</strong>
              </article>
            </div>
            <ul className="dx-admin__list">
              <li>
                Marker: <code>{health.deploy_marker || "—"}</code>
              </li>
              <li>
                Base de datos:{" "}
                {health.database?.ok ? "conectada" : "con problemas"}{" "}
                {health.database?.detail
                  ? `(${health.database.detail})`
                  : ""}
              </li>
              <li>
                ADMIN_EMAILS:{" "}
                {health.admin_configured
                  ? `${health.admin_allowlist_count} correo(s)`
                  : "no configurado"}
              </li>
              <li>
                Host: {health.process?.host || "—"}
              </li>
              <li>
                Sentry:{" "}
                {health.process?.external_apm?.sentry
                  ? "DSN detectado"
                  : "no configurado"}{" "}
                · Datadog:{" "}
                {health.process?.external_apm?.datadog
                  ? "clave detectada"
                  : "no configurado"}
              </li>
            </ul>
            {health.process?.external_apm?.note && (
              <p className="dx-admin__hint">
                {health.process.external_apm.note}
              </p>
            )}
          </section>
        )}
      </main>
    </div>
  );
}

export default function AdminRoute() {
  return (
    <LanguageProvider lockedLanguage="es">
      <AdminPage />
    </LanguageProvider>
  );
}
