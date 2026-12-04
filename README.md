# LOAM dashboard validator: setup

```bash
git clone https://github.com/devrihan/ui-valid.git
cd ui-valid
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt -r requirements-db.txt
python -m playwright install chromium
```

Copy `.env.example` to `.env` and fill in the LOAM login and the `loam_db` connection.

Start it:

```bash
python -m loam_validator ui --no-open
```

## Database tunnel

The validator reads `loam_db` through an SSH tunnel to the prod server. Each person needs their own
SSH user and key on that server (ask whoever manages it). Don't share keys.

Add this to `~/.bashrc` (Git Bash):

```bash
alias prod_tunnel='ssh -i ~/.ssh/<your_key> -N -o ServerAliveInterval=60 -L 5434:127.0.0.1:5432 <your_user>@<prod-db-server>'
```

Run `prod_tunnel` and leave that window open. In `.env` set `LOAM_DB_HOST=127.0.0.1`,
`LOAM_DB_PORT=5434`, and `LOAM_DB_PASSWORD` to the database password.

On a server that can reach the database directly, skip the tunnel and set `LOAM_DB_HOST` /
`LOAM_DB_PORT` to the database's address.

## run_prod.sh

`./run_prod.sh ui` starts the validator with the DB password taken from the `secret` tool
(`secret get rihan_prod_loam_ro_pw`), so the password isn't saved in a file. It only works where that
tool is installed. Otherwise put `LOAM_DB_PASSWORD` in `.env` and run:

```bash
python -m loam_validator ui --no-open
```
