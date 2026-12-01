import os
import re

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # TAUKA_ENV_FILE=.env.demo points a run at the local Supabase stack
        # (DEMO.md). Unset, nothing changes.
        env_file=os.environ.get("TAUKA_ENV_FILE", ".env"),
        case_sensitive=False,
        extra="ignore",
    )

    # ── AI providers ──────────────────────────────────────────────────────────
    openai_api_key: str = ""
    deepseek_api_key: str = ""
    gemini_api_key: str = ""
    model_name: str = "deepseek-chat"
    # Explore annotation (personalised-practice-plan.md §4.7, D12): which
    # provider and model annotate uploads. Gemini and DeepSeek only. Empty model
    # = that provider's default (EXPLORE_ANNOTATE_DEFAULT_MODEL in ai_services).
    explore_annotate_provider: str = "deepseek"
    explore_annotate_model: str = ""
    token_limit: int = 100_000

    # ── Supabase ──────────────────────────────────────────────────────────────
    supabase_url: str = ""
    supabase_key: str = ""          # service role key (env: SUPABASE_KEY)
    supabase_anon_key: str = ""     # anon key (env: SUPABASE_ANON_KEY)
    supabase_jwt_secret: str = ""

    # ── Redis ─────────────────────────────────────────────────────────────────
    redis_url: str = "redis://localhost:6379"

    # ── Video calling ─────────────────────────────────────────────────────────
    #
    # FIELD NAMES MUST MATCH THE .env KEYS EXACTLY. pydantic-settings maps a
    # field to the upper-cased field name, and `extra="ignore"` means a mismatch
    # is SILENT: the field keeps its "" default and nothing complains.
    #
    # That had already happened. `.env` carries LIVEKIT_API_SECRET and
    # LIVEKIT_URL; this block declared `livekit_secret` (→ LIVEKIT_SECRET) and no
    # url field at all, so two of the four credentials never loaded. The empty
    # secret does not raise either — `jwt.encode(payload, "")` happily signs with
    # an empty key and LiveKit rejects the result at connect time, a long way
    # from the cause.
    daily_api_key: str = ""
    livekit_url: str = ""
    livekit_api_key: str = ""
    livekit_api_secret: str = ""
    # §159 XE-10: Daily signs its webhooks with this (base64, from the Daily dashboard).
    # LiveKit webhooks are signed with livekit_api_secret. Empty = that provider's webhooks are refused.
    daily_webhook_secret: str = ""
    # §159 XE-24: Exchange+ (XE-25) one-month price, minor units. 0 = not on sale.
    exchange_plus_kes_minor: int = 0
    exchange_plus_usd_minor: int = 0

    # ── One-off payments (§145, payment_service): gift cards, sponsored seats ──
    # 'paystack', or 'demo' for the local test checkout (local API_BASE_URL only).
    payment_provider: str = "paystack"
    paystack_secret_key: str = ""
    # Monthly plans (§151): plan codes from the Paystack dashboard, one per tier.
    paystack_plan_learner: str = ""
    paystack_plan_tutor: str = ""
    paystack_plan_intensive: str = ""
    # Error reporting (API-6). Empty = off.
    sentry_dsn: str = ""

    # ── Stripe ────────────────────────────────────────────────────────────────
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    stripe_price_learner_monthly: str = ""
    stripe_price_tutor_monthly: str = ""
    stripe_price_intensive_monthly: str = ""
    # Termly commitment (plan Phase 4). D-18: DEFINED AND UNSET — no Stripe
    # price objects exist yet, and `featureStatus.js` gates the UI at
    # 'coming' until they do. commitment_service refuses checkout by name
    # rather than letting Stripe reject an empty price id.
    stripe_price_term_prepay: str = ""
    stripe_price_term_installment: str = ""
    stripe_price_gift_1mo: str = ""
    stripe_price_gift_3mo: str = ""
    # Push (plan 6.2): off until Firebase is configured and send-push deployed (FC-008, O-20).
    push_enabled: bool = False
    # WhatsApp (plan 6.1, §133): console | meta. Behind the whatsapp_reminders flag too.
    whatsapp_provider: str = "console"
    whatsapp_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_verify_token: str = ""
    whatsapp_app_secret: str = ""
    # Telegram for tutor ops (plan 6.4): one bot, one ops group. Empty = off.
    telegram_bot_token: str = ""
    telegram_ops_chat_id: str = ""
    # M-Pesa (plan 2.4, §130): Daraja STK push. All empty = M-Pesa refuses
    # with not_configured. Prices are whole Kenyan shillings per month.
    mpesa_env: str = "sandbox"
    mpesa_consumer_key: str = ""
    mpesa_consumer_secret: str = ""
    mpesa_shortcode: str = ""
    mpesa_passkey: str = ""
    mpesa_callback_token: str = ""
    mpesa_kes_learner: int = 0
    mpesa_kes_tutor: int = 0
    mpesa_kes_intensive: int = 0
    # The milestone guarantee (Track 10, §2b): a 100%-off coupon for the granted months.
    stripe_coupon_guarantee: str = ""
    # 1:1 add-ons (plan 2.6, §129): one-time prices, the pricing page's products.
    stripe_price_addon_1v1_50: str = ""
    stripe_price_addon_1v1_25: str = ""
    stripe_price_addon_bundle4_50: str = ""
    stripe_price_addon_bundle4_25: str = ""

    # ── Email ─────────────────────────────────────────────────────────────────
    # Provider: "resend" (production), "smtp" (any SMTP host, incl. a local
    # Mailpit/MailHog catcher), or "console" (render to disk + log, no network).
    # "console" is the local default so a dev run never needs a provider account
    # and never risks mailing a real address from a test session.
    email_provider: str = "resend"
    email_api_key: str = ""
    # Must be the authenticated SMTP mailbox or a verified alias of it. Zoho (and
    # most hosts) accept any sender at MAIL FROM and then reject at DATA with
    # "553 Sender is not allowed to relay emails", so a mismatch here fails every
    # send while looking fine at connection time.
    email_from_address: str = "Tauka <support@tauka.io>"

    # Internal recipient for operational notifications (new testimonial, etc).
    # Unlike email_from_address this is a plain address, not a display-name form —
    # it is only ever a recipient. Empty disables those notifications outright.
    admin_email: str = "support@tauka.io"

    # SMTP — used only when email_provider == "smtp".
    # Mailpit/MailHog: host=localhost, port=1025, no user/password, no TLS.
    # A real host wants exactly one of the two TLS modes, chosen by port:
    #   port 587 → smtp_starttls=True   (connect plaintext, upgrade with STARTTLS)
    #   port 465 → smtp_ssl=True        (TLS from the first byte; STARTTLS is
    #                                    not offered and is skipped if also set)
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_starttls: bool = False
    smtp_ssl: bool = False

    # Where the "console" provider writes rendered messages, relative to the
    # backend root. Each send lands as a timestamped .html you can open.
    email_outbox_dir: str = ".outbox"

    # Socket timeout for a single SMTP send. Was hard-coded at 15s, which is
    # longer than the ENTIRE function budget on Vercel Hobby (10s) — a stalled
    # send would be killed by the platform mid-connection with no response
    # returned at all, rather than failing cleanly and letting the request
    # finish. Keep this comfortably below the platform limit.
    smtp_timeout_seconds: int = 8

    # ── Follow-up work ────────────────────────────────────────────────────────
    # Ceiling for post-request effects (emails, referral linkage, usage logging)
    # now that they run inline — see app/core/followup.py. Sized for Vercel
    # Hobby's 10s function limit with room for the request itself; raise it on
    # Pro (60s default) or on any persistent host.
    followup_timeout_seconds: float = 6.0

    # ── Scheduled jobs ────────────────────────────────────────────────────────
    # Shared secret for GET /tasks/daily. Vercel Cron sends it automatically as
    # `Authorization: Bearer $CRON_SECRET` when the env var of that name is set
    # on the project. Empty means the endpoint refuses every request — it fails
    # CLOSED, because an open endpoint here would let anyone trigger mail to
    # every supporter you have.
    cron_secret: str = ""

    # ── App URLs ──────────────────────────────────────────────────────────────
    # Both are injected into every email template as Jinja globals, so a wrong
    # value here silently ships dead links in mail already sent.
    #
    # There is deliberately no app_base_url. Everything this service links to is
    # a browser destination — Stripe success/cancel/return targets and email
    # CTAs — and account management lives on the web by design; the Flutter app
    # is for usage only. The setting used to default to https://app.tauka.com,
    # a host that exists nowhere in the system (the app's real deep-link host is
    # app.tauka.app, for tauka:// universal links, which Stripe cannot redirect
    # a browser to anyway). Use web_base_url.
    web_base_url: str = "https://tauka.io"

    # This service's own public origin. Needed because the unsubscribe and
    # milestone opt-out links in email resolve to FastAPI routes here
    # (GET /supporters/unsubscribe/{id}, /supporters/opt-out/{id}, both
    # HTMLResponse), NOT to pages on the marketing site. Templates built those
    # two links from web_base_url, which 404s on the React router.
    api_base_url: str = "https://api.tauka.io"

    # ── Installers (§155, download_service) ───────────────────────────────────
    # Object names in the private `downloads` bucket. Empty = that platform isn't available.
    download_path_windows: str = ""
    download_path_macos: str = ""
    download_path_android: str = ""
    # SHA-256 of each current installer (64 hex characters), shown on /downloads so a learner can
    # check the file. build_installer.ps1 prints it. Set it together with the path.
    download_sha256_windows: str = ""
    download_sha256_macos: str = ""
    download_sha256_android: str = ""
    # Signs the update feed address a signed-in desktop app is given.
    download_token_secret: str = ""

    # ── CORS ──────────────────────────────────────────────────────────────────
    # Comma-separated browser origins allowed to call this API. The browser
    # sends a preflight OPTIONS for every request carrying
    # `Content-Type: application/json`, so without the matching origin listed
    # here every tauka-react-web call fails before it reaches a route — which
    # the web app reports as "the assessment service is unreachable".
    # Parsed as a plain string rather than list[str]: pydantic-settings expects
    # JSON for list-typed fields, and `a,b` in a .env would raise at startup.
    cors_origins: str = (
        "http://localhost:5173,http://127.0.0.1:5173,"
        "https://tauka.io,https://www.tauka.io,"
        "https://www.tauka.com,https://tauka.com"
    )

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    # ── Deployment sanity ─────────────────────────────────────────────────────

    @staticmethod
    def _is_local(value: str) -> bool:
        v = (value or "").lower()
        return any(h in v for h in ("localhost", "127.0.0.1", "0.0.0.0", "[::1]"))

    @property
    def mail_leaves_this_machine(self) -> bool:
        """
        Will a send actually reach a stranger's inbox?

        `console` writes to disk. `smtp` against a local host is a catcher
        (Mailpit), which is also local-only. Anything else — Resend, or SMTP
        against a real host like smtp.zoho.com — delivers for real.
        """
        if self.email_provider == "console":
            return False
        if self.email_provider == "smtp":
            return not self._is_local(self.smtp_host)
        return True

    def deployment_problems(self) -> list[str]:
        """
        Misconfigurations that are silent at startup and only visible to a
        recipient, checked once when the app boots.

        The specific failure this exists to catch: the dev `.env` points
        WEB_BASE_URL at the Vite dev server so links in locally-caught mail are
        clickable, which is correct locally — but deploying that same file sends
        real Zoho mail to real people containing `http://localhost:5173/...`.
        Nothing raises, nothing logs, and the send is reported as `sent`. The
        recipient sees a dead link.

        Inferred rather than gated on an ENVIRONMENT var deliberately: a var
        that has to be set on the host is one more thing a deploy can forget,
        and forgetting it would silence the check exactly when it matters. A
        real mail provider paired with a localhost URL is a contradiction in any
        environment, so it needs no flag to detect.
        """
        problems: list[str] = []
        # API-4: a public API_BASE_URL means this is a real deployment.
        if not self._is_local(self.api_base_url):
            if (self.payment_provider or "").strip().lower() == "demo":
                problems.append("PAYMENT_PROVIDER=demo on a public API_BASE_URL. The test checkout "
                                "refuses to run there, so gift cards and gifted seats can't be bought.")
            if not self.daily_api_key and not (self.livekit_url and self.livekit_api_key and self.livekit_api_secret):
                problems.append("No video provider is configured: set DAILY_API_KEY, or LIVEKIT_URL, "
                                "LIVEKIT_API_KEY and LIVEKIT_API_SECRET. Rooms can't be created.")
            # A Vercel Preview is where test keys belong. Anywhere else, Paystack's published
            # test cards would buy real plans.
            if self.paystack_secret_key.startswith("sk_test_") and os.environ.get("VERCEL_ENV") != "preview":
                problems.append("PAYSTACK_SECRET_KEY is a test key outside a preview deployment: "
                                "anyone with a published test card gets a paid plan for free.")
            for name, value, why in (
                ("CRON_SECRET", self.cron_secret, "scheduled jobs can't be authenticated"),
                ("ENCRYPTION_KEY", self.encryption_key, "payout and M-Pesa details can't be encrypted"),
                ("DOWNLOAD_TOKEN_SECRET", self.download_token_secret, "installed desktop apps can't check for updates"),
                ("PAYSTACK_SECRET_KEY", self.paystack_secret_key, "plans, gift cards and gifted seats answer not_configured"),
                ("PAYSTACK_PLAN_LEARNER", self.paystack_plan_learner, "the Learner plan answers not_configured"),
                ("PAYSTACK_PLAN_TUTOR", self.paystack_plan_tutor, "the Tutor plan answers not_configured"),
                ("PAYSTACK_PLAN_INTENSIVE", self.paystack_plan_intensive, "the Intensive plan answers not_configured"),
            ):
                if not value:
                    problems.append(f"{name} is empty: {why}.")
            for platform, path, digest in (
                ("WINDOWS", self.download_path_windows, self.download_sha256_windows),
                ("MACOS", self.download_path_macos, self.download_sha256_macos),
                ("ANDROID", self.download_path_android, self.download_sha256_android),
            ):
                if path and not re.fullmatch(r"[0-9a-fA-F]{64}", digest or ""):
                    problems.append(f"DOWNLOAD_PATH_{platform} is set but DOWNLOAD_SHA256_{platform} isn't a "
                                    "SHA-256: /downloads shows no checksum for that installer.")
            if self.email_provider == "resend" and not self.email_api_key:
                problems.append("EMAIL_PROVIDER=resend with no EMAIL_API_KEY: no email will send.")
            if self.email_provider == "console":
                problems.append("EMAIL_PROVIDER=console on a public API_BASE_URL: mail is written to disk, not sent.")
        if not self.mail_leaves_this_machine:
            return problems

        for name, value in (("WEB_BASE_URL", self.web_base_url),
                            ("API_BASE_URL", self.api_base_url)):
            if self._is_local(value):
                problems.append(
                    f"{name}={value!r} is a local address, but EMAIL_PROVIDER="
                    f"{self.email_provider!r} delivers mail externally. Every "
                    f"link built from {name} will be dead for the recipient. "
                    f"Unset it to use the default, or set it to the public origin."
                )
        return problems

    # ── Encryption (payout settings at rest) ─────────────────────────────────
    # Generate with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    encryption_key: str = ""

    # ── Backward-compat uppercase properties (used by existing code) ──────────
    @property
    def OPENAI_API_KEY(self) -> str:
        return self.openai_api_key

    @property
    def DEEPSEEK_API_KEY(self) -> str:
        return self.deepseek_api_key

    @property
    def GEMINI_API_KEY(self) -> str:
        return self.gemini_api_key

    @property
    def MODEL_NAME(self) -> str:
        return self.model_name

    @property
    def TOKEN_LIMIT(self) -> int:
        return self.token_limit

    @property
    def SUPABASE_URL(self) -> str:
        return self.supabase_url

    @property
    def SUPABASE_KEY(self) -> str:
        return self.supabase_key

    @property
    def SUPABASE_JWT_SECRET(self) -> str:
        return self.supabase_jwt_secret

    @property
    def REDIS_URL(self) -> str:
        return self.redis_url

    @property
    def DAILY_API_KEY(self) -> str:
        return self.daily_api_key

    @property
    def LIVEKIT_API_KEY(self) -> str:
        return self.livekit_api_key

    @property
    def LIVEKIT_SECRET(self) -> str:
        return self.livekit_api_secret

    @property
    def LIVEKIT_URL(self) -> str:
        return self.livekit_url

    # Alias for service role key (spec uses supabase_service_key)
    @property
    def supabase_service_key(self) -> str:
        return self.supabase_key


settings = Settings()
