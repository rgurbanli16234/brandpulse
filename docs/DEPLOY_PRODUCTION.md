# SentrioPulse — Production Deployment Guide (Render, beginner friendly)

This guide walks you, click by click, through deploying **SentrioPulse** to
[Render](https://render.com) as **one Docker web service**, with accounts and data
persisted in **PostgreSQL** on [Neon.tech](https://neon.tech). You do not need to write
any code — everything happens in the Render and Neon dashboards.

- **Backend:** FastAPI, served by `uvicorn`, API under `/api/v1`
- **Frontend:** a built TanStack Start single-page app (SPA) served at `/`
- **Container:** `Dockerfile.render` builds both into ONE image
- **Blueprint:** `render.yaml` (in the repo root) describes the service
- **Database:** **PostgreSQL on Neon.tech** (external, persistent) — the Render free
  plan has **no disk**, and none is needed because the database lives outside Render
- **Target:** Render **Free** plan (512 MB RAM, sleeps when idle), **1 instance**, **1 worker**
- **Service name:** `brand-complaint-radar` — **do NOT rename it** (the DNS records, the
  slide QR code and the `onrender.com` address all depend on it)
- **Custom domain:** `https://sentriopulse.com`

> ℹ️ **CURRENT PLAN = FREE (no disk, no payment card).** Accounts, mentions, keywords
> and alerts are stored in **Neon PostgreSQL**, so they **survive restarts, redeploys and
> idle spin-downs**. Nothing is lost on boot. See the **"Free mode"** section below.
>
> ⚠️ **COST WARNING (paid variant only)** — the **paid** block at the bottom of
> `render.yaml` only removes the 30–60 s cold start (always-on instance). It is **not**
> needed for persistence: the database is on Neon either way. **Pushing the paid variant
> changes the bill** and the free plan needs **no card**.
>
> **This guide does NOT push anything.** Nothing is deployed or changed on Render by
> reading this file. Deploying only happens when *you* click the buttons in the Render
> dashboard and *you* paste the Neon connection string.

---

## 1. Overview

SentrioPulse runs as a single container:

- It serves the **API** at `/api/v1/...`
- It serves the **web app (SPA)** at `/`
- It exposes a **health check** at `/health`
- It stores all data in a **PostgreSQL** database (Neon.tech). The connection string is
  passed in `DATABASE_URL`, so the database is **external to Render** and survives every
  restart, redeploy and idle spin-down — even on the free plan.

This is a deliberately small production setup for **a maximum of 20 users**. The
heavy AI model is turned off (`ANALYZER=rules`), so the container fits in 512 MB of RAM.

The tables are created automatically on first start (`CREATE TABLE IF NOT EXISTS` style
`create_all`), so you only need an **empty** Neon database — no migrations to run.

---

## Free mode — persistence without a paid disk

The Render free plan has **no persistent disk**, so SQLite there would be wiped on every
restart. Instead, `render.yaml` points `DATABASE_URL` at **Neon PostgreSQL**, which is a
managed external service:

| What happens | Effect on your data |
|---|---|
| Render **restarts** the container | **Nothing lost** — the database is on Neon |
| Render **redeploys** (a push, "Deploy latest commit") | **Nothing lost** |
| Render **sleeps** after ~15 min idle, then wakes | **Nothing lost** — only the first request takes 30–60 s |
| You **delete** the Render service | Database survives (it is a separate Neon project) |

The only things that disappear are the temporary files inside the container (which the
app no longer depends on).

### Step 1 — Create the Neon PostgreSQL database

1. Go to <https://neon.tech> and create a **free** account / project.
2. Neon creates a database for you (usually named `neondb` with a `neondb_owner` role).
3. On the project dashboard click **"Connect"** and **copy the connection string**. It
   looks like:
   ```
   postgresql://USER:PASSWORD@ep-xxx-xxx.eu-central-1.aws.neon.tech/neondb?sslmode=require
   ```
   Keep the `?sslmode=require` part. Both `postgres://` and `postgresql://` prefixes are
   accepted — the app normalises them to the `psycopg` driver automatically.
4. **Keep this string secret.** It is the only thing that grants access to your data.
   It goes into the Render dashboard, **never** into the repo.

> Tip: Neon's free tier auto-suspends your database when idle and wakes it on the next
> query, which is why the app sets `pool_pre_ping` — a stale connection is re-created
> transparently instead of failing.

### Step 2 — Wake the site before a pitch

The free **web** instance sleeps when idle. **Open `https://sentriopulse.com` 2–3 minutes
before you present** and leave the tab open so the container is warm. The first request
after a sleep can take **30–60 seconds**; after that it is fast again.

**Keep it awake with UptimeRobot.** `GET /health` deliberately does **not** query the
database, so pinging it costs nothing on the database side:

1. Create a free monitor at <https://uptimerobot.com>.
2. Type **HTTP(s)**, URL `https://sentriopulse.com/health`, interval **5 minutes**.
3. To also verify the database by hand (not for the monitor), open
   `https://sentriopulse.com/health?db=true` — it returns `"database":"ok"` or a `503`.

This keeps the Render service warm 24/7 while letting Neon **scale to zero** between real
user requests (saving its free compute hours).

### Step 3 — Environment variables to type in the Render dashboard

These are **already in `render.yaml`** (Render fills them automatically):
`ENVIRONMENT`, `ANALYZER`, `AUTO_SEED`, `MAX_USERS`, `ENABLE_SCHEDULER`,
`PUBLIC_BASE_URL`, and the `generateValue` `JWT_SECRET`.

Everything below is marked **`sync: false`** — **you type it yourself** under
**Environment** in the dashboard:

| Name | Example | Secret? |
|---|---|---|
| `DATABASE_URL` | `postgresql://…@ep-xxx.eu-central-1.aws.neon.tech/neondb?sslmode=require` | **Yes** |
| `INVITE_CODE` | a code you choose | **Yes** |
| `SEED_ACCOUNT_EMAIL` | `owner@sentriopulse.com` | No |
| `SEED_ACCOUNT_PASSWORD` | a strong password | **Yes** |
| `SMTP_HOST` | `smtp.gmail.com` | No |
| `SMTP_PORT` | `587` | No |
| `SMTP_USER` | `you@example.com` | No |
| `SMTP_PASSWORD` | mail / app password | **Yes** |
| `SMTP_FROM` | `SentrioPulse <you@example.com>` | No |

> If you set **both** `SEED_ACCOUNT_EMAIL` and `SEED_ACCOUNT_PASSWORD`, that account is
> **created on every boot if missing, with a populated dashboard**, and it does **not**
> count toward `MAX_USERS`. The password is never written to the logs.

### Step 4 — Custom domain and certificate

1. Service → **Settings → Custom Domains** — `sentriopulse.com` should be listed and
   **verified**.
2. Add `www.sentriopulse.com` too and point it at the root domain; Render redirects
   `www` → root, and it just needs the DNS records Render shows.
3. Wait until the **certificate** shows **issued** (Let's Encrypt is automatic).
4. Verify: open `https://sentriopulse.com` and `https://www.sentriopulse.com` and confirm
   the padlock. The SPA and the API are the **same service** (same origin), so **no extra
   CORS setup is needed** for the custom domain or the `onrender.com` fallback.

### Backups in free mode

The database is on Neon, and **Neon handles backups** (branching + point-in-time
recovery). The app therefore **skips the old SQLite file backups** and logs that they are
provider-managed. There is nothing to prune and nothing that can fill a disk.

### Switching to the paid plan later

Paid is **optional** — it only removes the cold start. At the top of the paid variant in
`render.yaml` there is a clear note:

> ⚠️ **WARNING: pushing the paid variant changes the bill.**

To switch:

1. Render dashboard → **Billing** → **add a payment card**.
2. In `render.yaml`: change `plan: free` to `plan: starter`.
3. Re-sync the blueprint. **Nothing else changes** — `DATABASE_URL` still points at Neon,
   so your data is unaffected by the switch.

---

## 2. Prerequisites

Before you start, make sure you have all of these:

1. **A Render account** — sign up or log in at <https://dashboard.render.com>.
2. **A Neon account with a PostgreSQL database** — <https://neon.tech> (free). Copy its
   connection string (see **Step 1** above).
3. **The GitHub repo connected to Render** — Render needs permission to read the
   repo (you grant this when creating the service, in step 3).
4. **No payment card needed** for the free plan. A card is required *only* for the
   optional **paid variant** (dashboard → **Billing**).
5. **The exact repo and branch** — know which GitHub repository and which branch you
   are deploying (usually `main`). This is the branch Render will track and auto-sync.

---

## 3. Create the service (New → Blueprint)

1. In the Render dashboard, click **"New"** (top right).
2. Choose **"Blueprint"**.
3. Select the **GitHub repository** for SentrioPulse (and grant access if asked).
4. Select the **branch** you want to deploy (e.g. `main`).
5. Render reads `render.yaml` and shows a preview of what it will create:
   - **one web service** named `brand-complaint-radar` (keep this name!)
   - **plan: `free`** (no charge, no card required)
   - **no persistent disk** (the free plan has none; the database is external on Neon)
   - the **environment variables** defined in the file — it will prompt you for the
     `sync: false` ones, including **`DATABASE_URL`**
6. Paste your **Neon connection string** when prompted for `DATABASE_URL`, confirm you
   see the **free plan** and **no disk**, then click the button to create the service
   (Render labels it something like **"Apply"** / **"Create"** / **"Deploy Blueprint"**).

Render now builds the Docker image from `Dockerfile.render` and starts the service.
The first build can take several minutes.

---

## 4. Environment variables

Go to your service in the Render dashboard, then **Environment** (sometimes labeled
**"Environment Variables"**). There are two groups: values **already in
`render.yaml`** (Render fills them in for you) and values **you must type yourself**
because they are marked `sync: false` or are `generateValue: true`.

| Name | Example / Value | Where it comes from | Secret? |
|---|---|---|---|
| `ENVIRONMENT` | `production` | Already in `render.yaml` (non-secret) | No |
| `ANALYZER` | `rules` | Already in `render.yaml` (non-secret) | No |
| `AUTO_SEED` | `false` | Already in `render.yaml` (non-secret) | No |
| `MAX_USERS` | `20` | Already in `render.yaml` (non-secret) | No |
| `ENABLE_SCHEDULER` | `true` | Already in `render.yaml` (non-secret) | No |
| `JWT_SECRET` | *(long random value)* | Render **generates** it (`generateValue: true`) | **Yes** |
| `PUBLIC_BASE_URL` | `https://sentriopulse.com` | Already in `render.yaml` | No (but deployment-specific) |
| `DATABASE_URL` | `postgresql://…@ep-xxx.eu-central-1.aws.neon.tech/neondb?sslmode=require` | You type it in the dashboard (`sync: false`) | **Yes** |
| `INVITE_CODE` | *(a code you choose)* | You type it in the dashboard (`sync: false`) | **Yes** |
| `SMTP_HOST` | e.g. `smtp.gmail.com` | You type it in the dashboard (`sync: false`) | No |
| `SMTP_PORT` | `587` | You type it in the dashboard (`sync: false`) | No |
| `SMTP_USER` | e.g. `you@example.com` | You type it in the dashboard (`sync: false`) | No |
| `SMTP_PASSWORD` | *(mail password/app password)* | You type it in the dashboard (`sync: false`) | **Yes** |
| `SMTP_FROM` | e.g. `SentrioPulse <you@example.com>` | You type it in the dashboard (`sync: false`) | No |
| `SEED_ACCOUNT_EMAIL` *(optional)* | e.g. `owner@example.com` | You type it in the dashboard | No |
| `SEED_ACCOUNT_PASSWORD` *(optional)* | *(a password)* | You type it in the dashboard | **Yes** |
| `ADMIN_EMAILS` *(optional)* | e.g. `owner@example.com` | You type it in the dashboard | No |
| `ENABLE_ADMIN_BACKUP_DOWNLOAD` *(optional)* | `true` | You type it in the dashboard | No |

### What each one does

- **`DATABASE_URL`** — the **PostgreSQL connection string** from Neon.tech. Copy it
  exactly, including `?sslmode=require`. Both `postgres://` and `postgresql://` are
  accepted (they are normalised to the `psycopg` driver). **This is what makes data
  persist on the free plan** — without it the app refuses to start in production rather
  than silently using a throwaway file.
- **`ENVIRONMENT=production`** — turns on production rules. In production the app
  **refuses to start** with insecure defaults (for example a weak `JWT_SECRET`).
- **`ANALYZER=rules`** — uses the lightweight **rule-based** analyzer. This is what
  keeps the app inside 512 MB of RAM. Do **not** switch this to `hf` on a free instance.
- **`AUTO_SEED=false`** — tells the app **not** to create the legacy demo business.
  The configured **owner/demo account** (`SEED_ACCOUNT_*`) is still created on boot.
- **`MAX_USERS=20`** — a hard cap of 20 registered accounts for this small launch.
- **`ENABLE_SCHEDULER=true`** — runs exactly one in-process background scheduler (source
  sync + pipeline). It must run on **one** instance only. On PostgreSQL the file-backup
  job is skipped automatically.
- **`JWT_SECRET`** — the key used to sign login tokens. `render.yaml` uses
  `generateValue: true`, so **Render creates a long random value for you**. In
  production it must be a **real secret of at least 32 characters**, otherwise the app
  **refuses to start**. If you ever need to make one manually (e.g. to reproduce it
  locally), run:
  ```
  python -c "import secrets; print(secrets.token_urlsafe(48))"
  ```
  Never commit this value to the repo.
- **`PUBLIC_BASE_URL`** — the **public https URL** of your service
  (`https://sentriopulse.com`, or the `onrender.com` fallback address). It is used to
  build the **password-reset links** sent by email. If you leave it at the default
  (`http://localhost:8080`), reset links will incorrectly point at `localhost`. Set it
  to your real public URL.
- **`INVITE_CODE`** — a **shared invite code** required for anyone to register.
  It is marked `sync: false`, so **you type it in the dashboard**. Without it, no one
  can complete registration. Treat it as a secret and **never share it publicly**.
- **`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`** — outbound
  email settings used for **password-reset emails and alert emails**. All are
  `sync: false`, so **you type them in the dashboard**. `SMTP_PORT` defaults to `587`.
  **If you leave SMTP unset, password-reset emails cannot be delivered.**
- **`SEED_ACCOUNT_EMAIL` + `SEED_ACCOUNT_PASSWORD`** *(optional)* — create one
  **owner/demo account** at startup. It is only created when **BOTH** are set, and it
  **does NOT count toward `MAX_USERS`** (the app deliberately excludes it from the
  cap). Its **demo data** (keyword, ~300 EN/AZ/RU mentions and the full pipeline) is
  loaded on first creation too, so the dashboard is populated on the very first login.
  Because it is idempotent, it is a harmless safety net after every boot. Leave both
  blank if you do not want it.
- **`ADMIN_EMAILS` + `ENABLE_ADMIN_BACKUP_DOWNLOAD=true`** *(optional)* — enable an
  **admin-only backup download** endpoint. `ADMIN_EMAILS` is a **comma-separated** list
  of admin email addresses. This feature is **disabled by default**; set both to turn
  it on. *(On PostgreSQL the local file backups are skipped — Neon manages backups — so
  these options are only useful for the SQLite setup.)*

**Secrets must never be committed to the repo.** `DATABASE_URL`, `JWT_SECRET`,
`INVITE_CODE`, `SMTP_PASSWORD`, and `SEED_ACCOUNT_PASSWORD` are secrets — enter them
only in the Render dashboard.

---

## 5. Persistence test (works on the free plan)

This is the most important check: it proves accounts survive restarts and redeploys.
Because the database is on Neon, it **also passes on the free plan**.

1. Open your **service URL** (Render shows it at the top of the service page, e.g.
   `https://brand-complaint-radar.onrender.com` or `https://sentriopulse.com`) and
   **register an account** using your `INVITE_CODE`.
2. In the Render dashboard, force a restart or redeploy:
   - **Manual Deploy** → **Deploy latest commit**, **or**
   - **Restart** the service.
3. Wait until the service is back up (**"Live"** in the dashboard, and `/health`
   returns OK).
4. Reload the app and **log in again** — your **account should still exist**.

**Why it works:** the data lives in **Neon PostgreSQL**, outside the container, so
restarting and redeploying the service never touches it. The container's own filesystem
is temporary, but nothing depends on it any more.

---

## 6. Database operations (Neon)

There is no Render disk to manage. To inspect or manage the database, use Neon:

1. Open your project at <https://console.neon.tech>.
2. **Tables** — browse `businesses`, `users`, `mentions`, `keywords`, `threads`,
   `alerts` in the Neon SQL editor (read-only checks are safe).
3. **Backups / recovery** — Neon keeps history; use **Branches** to create a point-in-time
   copy, or **Restore** to roll back. This replaces the old SQLite backup files.
4. **Connection limits** — the free tier is generous for ~20 users. If you ever see
   connection errors, use Neon's **pooled** connection string (host contains `-pooler`).

> ⚠️ **Warning:** deleting the Neon **database/project** erases all data permanently.
> Deleting the **Render** service does not affect Neon.

---

## 7. Custom domain

1. Open your service → **Settings** → **Custom Domains**.
2. Click **"Add Custom Domain"** and type your domain (e.g. `sentriopulse.com`).
3. Render shows you the **DNS records** to create at your domain provider:
   - For a **subdomain** (e.g. `www.sentriopulse.com`): create a **CNAME** record
     pointing to your **`onrender.com` hostname** (`brand-complaint-radar.onrender.com`).
   - For an **apex/root domain** (e.g. `sentriopulse.com`): create an **A** (or
     **ALIAS**) record as shown by Render.
4. Save the DNS records at your domain provider and wait for propagation — usually
   **minutes to a few hours**.
5. Once the DNS resolves, Render **provisions HTTPS automatically** using
   **Let's Encrypt**. Wait until the certificate shows as **issued** in the dashboard.
6. **Verify:** visit `https://sentriopulse.com` (and `https://www.sentriopulse.com` —
   it redirects to the root domain) and confirm the padlock/HTTPS works, then make sure
   **`PUBLIC_BASE_URL`** is set to `https://sentriopulse.com`.

---

## 8. Backups

Because the database is a managed **Neon PostgreSQL** service, backups are handled for
you:

- **Automatic:** Neon keeps a history of your data and supports **point-in-time
  recovery** and **branches**. Nothing to configure.
- **In-app file backups are skipped:** the old SQLite backup job and the admin download
  only ever applied to a local SQLite file. On PostgreSQL the scheduler logs that the
  backup job is disabled (provider-managed) and never writes anything, so there is no
  disk to fill.

> If you want a one-off manual copy, use the Neon console (**Branches → create branch**)
> or `pg_dump` with your connection string, run from your own machine — never commit the
> dump or the connection string to the repo.

---

## 9. Storage / usage limits

- **Render:** the free instance has **no disk**; the container filesystem is temporary,
  which is fine because the database is external.
- **Neon:** the free tier limits **storage** and **compute hours**. The database
  **auto-suspends when idle** and wakes on the next query, which is why `/health` does
  not touch the database — an UptimeRobot ping keeps the *web* service awake without
  burning Neon compute. Check current usage in the Neon console.

---

## 10. What to do on "out of memory"

On a 512 MB instance (free or Starter), if the app uses too much RAM, Render marks the
instance **unhealthy** and/or **restarts** it (which can interrupt service).

The cheapest fix:

1. Confirm **`ANALYZER=rules`** is set (Environment tab). This guarantees the heavy
   neural sentiment model is **never loaded** — that model does not fit in 512 MB.
2. If it still runs out of memory, move the instance type from **Free/Starter** to
   **Standard** in the Render dashboard → **Settings** → **Instance Type** (Standard
   gives more RAM). This is a paid upgrade.

---

## 11. Go-live checklist (free plan + Neon)

- [ ] **Neon database** created and its **connection string** copied (with `?sslmode=require`).
- [ ] Service created from the **Blueprint** on the **Free** plan (no card needed).
- [ ] **Service name** is `brand-complaint-radar` (do not rename it).
- [ ] **No persistent disk** attached (expected on the free plan — not needed).
- [ ] **`DATABASE_URL`** set to the **Neon PostgreSQL** connection string.
- [ ] All other **environment variables** set (the ones already in `render.yaml` plus the
      ones you must type: `INVITE_CODE`, `SEED_ACCOUNT_EMAIL`/`SEED_ACCOUNT_PASSWORD`,
      and SMTP if wanted).
- [ ] **`JWT_SECRET`** is a real secret (Render-generated, or 32+ chars).
- [ ] **`PUBLIC_BASE_URL`** is `https://sentriopulse.com`.
- [ ] Health check **`/health`** is green (service shows **Live**).
- [ ] **`/health?db=true`** returns `"database":"ok"` (proves the Neon connection works).
- [ ] **UptimeRobot** monitor on `https://sentriopulse.com/health` every 5 minutes.
- [ ] **Register a test account**, then **restart** the service and confirm you can still
      log in (the persistence test in section 5).
- [ ] **Log in** with the demo/owner account and confirm the dashboard has data.
- [ ] **Wake test**: let the service sleep, then open `https://sentriopulse.com` and
      give it 30–60 s to wake.
- [ ] **Custom domain** `sentriopulse.com` verified and its certificate **issued**.
- [ ] Noted the **service URL**, the custom domain and the `onrender.com` fallback.

> Switching to the **paid variant**? See "Switching to the paid plan later" above
> (and remember: **pushing the paid variant changes the bill**). It only removes the
> cold start — persistence is already handled by Neon.

---

## 12. "Do not do" list

- **Never rename the Render service** (`brand-complaint-radar`) — the DNS records, the
  slide QR code and the `onrender.com` address depend on it.
- **Never delete the Neon database/project** — that deletes **all** data. Deleting the
  Render service does **not** delete the database.
- **Never share the `INVITE_CODE` or the `DATABASE_URL` publicly** — the connection
  string is a full credential to your data.
- **Never commit `.env`** or any **real secret** to the repo (secrets go in the
  Render dashboard only).
- **Never add more than one instance** or **more than one uvicorn worker** — the
  in-process scheduler assumes a **single scheduler**.
- **Never point `DATABASE_URL` at a local SQLite file in production** unless you know
  what you are doing: it is ephemeral on Render and the app will warn or refuse to
  start. Keep it on Neon for real persistence.
