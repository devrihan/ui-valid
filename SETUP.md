# Setup

The LOAM dashboard validator signs in to LOAM, reads every number the dashboard shows, and checks
those numbers against each other and against the database (`loam_db`). Beaver's **Dashboard Testing**
page uses it to start runs and show reports.

See [README.md](README.md) for what it checks and all command options.

## What you need

* Python 3.12 or newer
* Access to the LOAM website, with a LOAM account that can see the classes to test
* Read-only access to `loam_db` (PostgreSQL), for the database comparison

## 1. Install

Windows (CMD):

```bat
git clone https://github.com/devrihan/ui-valid.git
cd ui-valid
py -m venv .venv
.venv\Scripts\activate.bat
python -m pip install -r requirements.txt -r requirements-db.txt
python -m playwright install chromium
```

Linux or macOS:

```bash
git clone https://github.com/devrihan/ui-valid.git
cd ui-valid
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r requirements-db.txt
python -m playwright install --with-deps chromium
```

Check that it works:

```bash
python -m pytest -q
```

## 2. Settings

Copy `.env.example` to `.env` and fill it in. Never commit `.env`: it's in `.gitignore`.

| Setting | What to put |
|---|---|
| `LOAM_BASE_URL` | The LOAM website, e.g. `https://dps.inferentics.com` |
| `LOAM_USERNAME`, `LOAM_PASSWORD` | The LOAM account the validator signs in with |
| `LOAM_DB_HOST`, `LOAM_DB_PORT`, `LOAM_DB_NAME`, `LOAM_DB_USER`, `LOAM_DB_PASSWORD` | Read-only `loam_db` connection |
| `LOAM_DB_SCHOOL_ID` | The school the LOAM account belongs to |
| `LOAM_REPORT_DIR` | Where reports are saved (default `reports`) |

Check the database connection:

```bash
python -m loam_validator db-check --connect
```

On a server, you can set these as environment variables instead of a `.env` file. Environment
variables take priority.

## 3. Run

**One subject, one section** (quick test):

```bash
python -m loam_validator extract --subject "Mathematics" --grade-section "12-A" --exam "Midterms 2026-27" --max-students 5
```

**Run page** (pick exam, classes and sections in a browser):

```bash
python -m loam_validator ui
```

It opens `http://127.0.0.1:8765/`.

## 4. Use it from Beaver

Beaver's **Dashboard Testing** page (branch `feat/dashboard-testing`) talks to the run page in the
background. Start the run page without opening a browser tab:

```bash
python -m loam_validator ui --no-open
```

Then open Beaver, click **Dashboard Testing**, pick an exam and press **Run**.

The run page only accepts connections from the same machine, so **the validator must run on the
same machine as Beaver**. Beaver looks for it at `http://127.0.0.1:8765`. Set `LOAM_VALIDATOR_URL`
in Beaver's settings only if you use a different port.

## 5. On a server

* Run `python -m loam_validator ui --no-open` as a service that's always on and restarts by itself
  (e.g. systemd on Linux), not in a terminal window.
* Put the settings in environment variables. Take the passwords from your secrets store.
* Give it disk space for reports. **Reports contain student names and marks**: keep the folder
  private and delete old runs from time to time.
* Restarting the service stops a run in progress.

## Good to know

* **One run at a time.** All runs share one LOAM login, and LOAM's sign-in rejects the same user
  signing in twice at once.
* **Runs are long.** One subject × section takes about 5–7 minutes. One exam across a 20-section class
  takes about 4–6 hours with all students, or 1½–2½ hours with `--max-students 5`.
