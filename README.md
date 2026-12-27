# scraper-skills

A portable collection of web scraping skills for AI agents.

## Included skills

### `web-scraper/` — AI Web Scraper

Fetches a URL as clean markdown so the agent can extract whatever information it needs, and lists or downloads the page's images. Works with any AI agent: no dependency on a model provider or API keys.

- **Markdown (`--raw`):** returns the page as clean markdown; the agent answers by extracting the requested data.
- **Images (`--images` / `--download N`):** lists the page's images (`<img>`, lazy/`srcset`, CSS `background-image`, and social meta tags) and downloads the first N with `--image-filter` and `--out-dir`.

## Structure

```text
scraper-skills/
├── .gitignore
├── LICENSE
├── README.md
└── web-scraper/
    ├── SKILL.md              # agent instructions (frontmatter + workflow)
    ├── requirements.txt      # crawl4ai
    ├── scripts/
    │   └── scrape.py         # standalone CLI (no Flask, DB, or Docker)
    └── references/
        ├── setup.md
        └── troubleshooting.md
```

## Installation

Requirements: Python 3.10+ and internet access. No Docker or API keys required.

```powershell
cd web-scraper
python -m pip install -r requirements.txt
crawl4ai-setup
python scripts/scrape.py --check
```

`crawl4ai-setup` downloads Chromium (Playwright) and may take a few minutes. Then copy the `web-scraper/` folder into your agent's skills directory (or point your agent at it) and it is ready to use.

## Usage

```powershell
# Fetch the page as clean markdown
python scripts/scrape.py "https://example.com" --raw

# List the page's images (includes CSS background-image)
python scripts/scrape.py "https://freesewing.eu/designs/" --images

# Download a couple of images filtered by URL
python scripts/scrape.py "https://freesewing.eu/designs/" --download 2 --image-filter "cdn.freesewing.eu/design/" --out-dir freesewing-images

# Save the result to a file
python scripts/scrape.py "https://example.com" --raw --out page.md

# Environment check
python scripts/scrape.py --check
```

Output: the result goes to `stdout`; notes and errors go to `stderr`. Exit codes: `0` ok, `2` invalid arguments, `3` crawl failure, empty page, or no image found/downloaded.

## Relationship to `../scraper`

The skill was extracted from the logic in `scraper/app/main/routes.py`: crawling with `crawl4ai` to obtain the page content. The original Flask app is **not modified**; the skill is standalone and adds:

- A CLI with clean stdout output and meaningful exit codes.
- Data extraction performed by the agent itself from the markdown (no external services or API keys).
- An images mode (`--images`, `--download N`, `--image-filter`, `--out-dir`), including visuals defined via CSS `background-image`.
- Automatic retry on transient network failures, a size limit (`--max-chars`), and prompt-injection protection for page content.
- No default credentials, database, or Docker.

## Credits and support

- Author: **Scharss** — <https://github.com/scharss>
- Support the project on PayPal: <https://paypal.me/mercaplace>

## License

MIT — see [`LICENSE`](LICENSE). Derived from *AI Web Scraper* (Copyright (c) 2025 Scharss).
