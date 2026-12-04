# Setup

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
