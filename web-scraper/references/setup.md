# Setup

## Prerequisites

- Python 3.10 or newer.
- Network access to the pages you want to scrape.

No Docker, database, server, or API keys are required.

## 1. Install Python dependencies

From the skill directory (the one containing `SKILL.md`):

```bash
python -m pip install -r requirements.txt
```

A virtual environment is recommended to keep dependencies isolated:

```bash
# Windows (PowerShell)
python -m venv .venv
.venv\Scripts\Activate.ps1

# macOS / Linux
python3 -m venv .venv
source .venv/bin/activate
```

Then run the `pip install` command above. `requirements.txt` installs only:

- `crawl4ai` — headless browser crawler that renders JavaScript pages and outputs clean markdown.

## 2. Install the crawl4ai browser

`crawl4ai` uses Playwright under the hood. Install the Chromium browser it needs:

```bash
crawl4ai-setup
```

This downloads Chromium and may take a few minutes and a few hundred MB. You can verify the installation with:

```bash
crawl4ai-doctor
```

## 3. Verify

```bash
python scripts/scrape.py --check
```

Expected when everything is ready:

```text
AI Web Scraper - environment check
crawl4ai : OK <version>

Status: READY for --raw, --images and --download modes.
```

`--check` exits with code `0` when `crawl4ai` is installed and code `2` otherwise.

## Portability

The whole `web-scraper/` folder is self-contained: `SKILL.md`, `scripts/scrape.py`, `references/`, and `requirements.txt`. Copy it into your agent's skills directory (or point your agent at it) and install the requirements. The `SKILL.md` format works with any agent that supports folder-based skills; nothing here is tied to a specific agent or AI provider.

## Credits

Created by Scharss — <https://github.com/scharss>. Support the project on PayPal: <https://paypal.me/mercaplace>.
