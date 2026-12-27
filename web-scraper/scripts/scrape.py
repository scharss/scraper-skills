#!/usr/bin/env python3
"""AI Web Scraper CLI: URL -> clean markdown (--raw) or images (--images / --download).

Extracted from the original Flask "AI Web Scraper" app as a standalone,
portable tool for AI agents. It only fetches and structures page content;
the calling agent performs any data extraction from the markdown.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
import urllib.request
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urljoin, urlparse

EXIT_OK = 0
EXIT_UNEXPECTED = 1
EXIT_USAGE = 2
EXIT_CRAWL = 3


class UsageError(Exception):
    """Invalid arguments (exit code 2)."""


class CrawlError(Exception):
    """The page could not be crawled or produced no content (exit code 3)."""


class DependencyError(CrawlError):
    """A required dependency is missing (exit code 3, never retried)."""


def validate_url(url: str) -> str:
    candidate = url.strip()
    parsed = urlparse(candidate)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise UsageError(
            f"Invalid URL {url!r}: only absolute http:// and https:// URLs are supported."
        )
    return candidate


# --------------------------------------------------------------------------- #
# Crawling (crawl4ai)
# --------------------------------------------------------------------------- #

@dataclass
class PageData:
    url: str
    markdown: str
    html: str
    media_images: list[dict[str, Any]] = field(default_factory=list)


def _extract_markdown(result: Any) -> str:
    markdown = getattr(result, "markdown", None)
    if markdown is None:
        return ""
    if isinstance(markdown, str):
        text = markdown
    else:
        raw_markdown = getattr(markdown, "raw_markdown", None)
        if isinstance(raw_markdown, str) and raw_markdown.strip():
            text = raw_markdown
        else:
            text = str(markdown)
    return text.strip()


def _extract_html(result: Any) -> str:
    for attr in ("html", "cleaned_html", "raw_html"):
        value = getattr(result, attr, None)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def _extract_media_images(result: Any) -> list[dict[str, Any]]:
    media = getattr(result, "media", None)
    if not isinstance(media, dict):
        return []
    items = media.get("images") or []
    return [item for item in items if isinstance(item, dict) and item.get("src")]


async def _crawl_page_with_crawl4ai(url: str) -> PageData:
    # Hide crawl4ai's promotional banner; progress logs still go to stderr.
    os.environ.setdefault("CRAWL4AI_NO_CLOUD_NOTICE", "1")
    from crawl4ai import AsyncWebCrawler  # type: ignore[import-not-found]

    async with AsyncWebCrawler() as crawler:
        result = await crawler.arun(url=url)

    if result is None:
        raise CrawlError("crawl4ai returned no result.")

    error_message = getattr(result, "error_message", None)
    if getattr(result, "success", True) is False or (
        isinstance(error_message, str) and error_message.strip()
    ):
        detail = " ".join(str(error_message or "unknown error").split())[:300]
        raise CrawlError(f"Crawl failed for {url}: {detail}")

    page_url = str(
        getattr(result, "url", None) or getattr(result, "redirected_url", None) or url
    )
    markdown = _extract_markdown(result)
    html = _extract_html(result)
    if not markdown and not html:
        raise CrawlError(
            "The page returned no extractable content. It may require "
            "JavaScript, login, or be blocking automated crawlers."
        )
    return PageData(
        url=page_url,
        markdown=markdown,
        html=html,
        media_images=_extract_media_images(result),
    )


def _crawl_once(url: str) -> PageData:
    try:
        return asyncio.run(_crawl_page_with_crawl4ai(url))
    except CrawlError:
        raise
    except ModuleNotFoundError as exc:
        if (exc.name or "").split(".")[0] == "crawl4ai":
            raise DependencyError(
                "crawl4ai is not installed. From the skill directory run:\n"
                "  python -m pip install -r requirements.txt\n"
                "  crawl4ai-setup"
            ) from exc
        raise DependencyError(f"Missing dependency while crawling: {exc}") from exc
    except Exception as exc:
        raise CrawlError(f"Crawl failed for {url}: {exc}") from exc


def crawl_page(url: str, attempts: int = 2) -> PageData:
    """Crawl a URL, retrying once on transient failures (network, timeouts)."""
    last_error: CrawlError | None = None
    for attempt in range(attempts):
        try:
            return _crawl_once(url)
        except DependencyError:
            raise
        except CrawlError as exc:
            last_error = exc
            if attempt + 1 < attempts:
                print(
                    f"note: crawl attempt {attempt + 1} failed; retrying once...",
                    file=sys.stderr,
                )
                time.sleep(1)
    assert last_error is not None
    raise last_error


def crawl_markdown(url: str) -> str:
    page = crawl_page(url)
    if not page.markdown:
        raise CrawlError(
            "The page returned no extractable markdown content. It may require "
            "JavaScript, login, or be blocking automated crawlers."
        )
    return page.markdown


# --------------------------------------------------------------------------- #
# Images (--images / --download)
# --------------------------------------------------------------------------- #

_CSS_URL_RE = re.compile(r"url\(\s*(['\"]?)(.*?)\1\s*\)", re.IGNORECASE)
_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".avif", ".bmp", ".ico"}
_CONTENT_TYPE_EXTENSIONS = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/svg+xml": ".svg",
    "image/avif": ".avif",
    "image/bmp": ".bmp",
    "image/x-icon": ".ico",
}
_META_IMAGE_KEYS = {
    "og:image",
    "og:image:url",
    "og:image:secure_url",
    "twitter:image",
    "twitter:image:src",
}
_MAX_IMAGE_BYTES = 25 * 1024 * 1024
_IMAGE_USER_AGENT = "Mozilla/5.0 (compatible; AI-Web-Scraper/1.0)"


def _resolve_image_url(base_url: str, raw: str) -> str | None:
    candidate = (raw or "").strip().strip("'\"").strip()
    if not candidate or candidate.lower().startswith(
        ("data:", "javascript:", "about:", "blob:")
    ):
        return None
    if candidate.startswith("//"):
        candidate = f"{urlparse(base_url).scheme or 'https'}:{candidate}"
    absolute = urljoin(base_url, candidate)
    parsed = urlparse(absolute)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    return absolute


class _ImageHTMLParser(HTMLParser):
    """Collect image URLs from img/source tags, CSS urls, and social meta tags."""

    def __init__(self, add_image: Any) -> None:
        super().__init__(convert_charrefs=True)
        self._add = add_image
        self._in_style = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attr = {key.lower(): (value or "") for key, value in attrs}

        if tag in ("img", "source"):
            alt = attr.get("alt", "").strip()
            for key in ("src", "data-src", "data-original", "data-lazy-src"):
                if attr.get(key):
                    self._add(attr[key], alt, "img")
            srcset = attr.get("srcset") or attr.get("data-srcset") or ""
            for candidate in srcset.split(","):
                url_part = candidate.strip().split(" ")[0]
                if url_part:
                    self._add(url_part, alt, "img")

        style = attr.get("style", "")
        if style:
            self._add_css(style)

        if tag == "meta":
            key = (attr.get("property") or attr.get("name") or "").lower()
            if key in _META_IMAGE_KEYS and attr.get("content"):
                self._add(attr["content"], "", "meta")

        if tag == "style":
            self._in_style = True

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "style":
            self._in_style = False

    def handle_data(self, data: str) -> None:
        if self._in_style:
            self._add_css(data)

    def _add_css(self, css: str) -> None:
        for match in _CSS_URL_RE.finditer(css):
            self._add(match.group(2), "", "css")


def extract_images(page: PageData) -> list[dict[str, str]]:
    """Return unique images found in the page HTML plus crawl4ai's media list."""
    found: dict[str, dict[str, str]] = {}

    def add_image(raw_url: str, alt: str, source: str) -> None:
        absolute = _resolve_image_url(page.url, raw_url)
        if not absolute or absolute in found:
            return
        found[absolute] = {"url": absolute, "alt": alt.strip(), "source": source}

    if page.html:
        parser = _ImageHTMLParser(add_image)
        try:
            parser.feed(page.html)
            parser.close()
        except Exception:
            pass

    for item in page.media_images:
        add_image(str(item.get("src", "")), str(item.get("alt") or ""), "img")

    return list(found.values())


def filter_images(
    images: list[dict[str, str]], pattern: str | None
) -> list[dict[str, str]]:
    if not pattern:
        return images
    needle = pattern.lower()
    return [image for image in images if needle in image["url"].lower()]


def _unique_path(directory: Path, filename: str) -> Path:
    stem = Path(filename).stem
    suffix = Path(filename).suffix
    candidate = directory / filename
    counter = 1
    while candidate.exists():
        candidate = directory / f"{stem}-{counter}{suffix}"
        counter += 1
    return candidate


def _image_filename(url: str, content_type: str) -> str:
    raw_name = unquote(Path(urlparse(url).path).name)
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", raw_name).strip("._") or "image"
    if Path(name).suffix.lower() not in _IMAGE_EXTENSIONS:
        name += _CONTENT_TYPE_EXTENSIONS.get(content_type, "")
    return name


def download_images(
    images: list[dict[str, str]], directory: Path, limit: int
) -> dict[str, Any]:
    """Download up to `limit` images into `directory` and return a manifest."""
    directory.mkdir(parents=True, exist_ok=True)
    downloaded: list[dict[str, Any]] = []
    failed: list[dict[str, str]] = []

    for image in images[:limit]:
        url = image["url"]
        try:
            request = urllib.request.Request(
                url,
                headers={
                    "User-Agent": _IMAGE_USER_AGENT,
                    "Accept": "image/avif,image/webp,image/*,*/*;q=0.8",
                },
            )
            with urllib.request.urlopen(request, timeout=30) as response:
                content_type = (
                    (response.headers.get("Content-Type") or "")
                    .split(";")[0]
                    .strip()
                    .lower()
                )
                if not content_type.startswith("image/"):
                    raise ValueError(
                        f"not an image (Content-Type: {content_type or 'unknown'})"
                    )
                data = response.read(_MAX_IMAGE_BYTES + 1)
            if not data:
                raise ValueError("empty response")
            if len(data) > _MAX_IMAGE_BYTES:
                raise ValueError(
                    f"file exceeds the {_MAX_IMAGE_BYTES // (1024 * 1024)} MB limit"
                )

            target = _unique_path(directory, _image_filename(url, content_type))
            target.write_bytes(data)
            downloaded.append(
                {
                    "url": url,
                    "file": str(target),
                    "content_type": content_type,
                    "bytes": len(data),
                }
            )
        except Exception as exc:
            failed.append({"url": url, "error": str(exc)})

    return {"directory": str(directory), "downloaded": downloaded, "failed": failed}


def truncate_text(text: str, max_chars: int) -> str:
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    print(
        f"note: markdown truncated from {len(text)} to {max_chars} characters (--max-chars).",
        file=sys.stderr,
    )
    return text[:max_chars]


# --------------------------------------------------------------------------- #
# Diagnostics (--check)
# --------------------------------------------------------------------------- #

def _module_info(module_name: str) -> tuple[bool, str | None]:
    try:
        import importlib

        module = importlib.import_module(module_name)
        version = getattr(module, "__version__", None)
        if version is not None and not isinstance(version, str):
            # Some packages (e.g. crawl4ai) expose __version__ as a submodule.
            version = getattr(version, "__version__", None) or getattr(
                version, "version", None
            )
        return True, str(version) if version else None
    except Exception:
        return False, None


def check_environment() -> int:
    print("AI Web Scraper - environment check")
    crawl_ok, crawl_version = _module_info("crawl4ai")
    print(
        "crawl4ai : "
        + (f"OK {crawl_version}".strip() if crawl_ok else "MISSING (required)")
    )
    print()

    if not crawl_ok:
        print("Status: NOT READY - install dependencies from the skill directory:")
        print("  python -m pip install -r requirements.txt")
        print("  crawl4ai-setup")
        return EXIT_USAGE

    print("Status: READY for --raw, --images and --download modes.")
    return EXIT_OK


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="scrape.py",
        description=(
            "Fetch a web page as clean markdown (--raw) or as a list/download "
            "of its images. The calling agent extracts structured data from the markdown."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  python scripts/scrape.py --check\n"
            '  python scripts/scrape.py "https://example.com" --raw\n'
            '  python scripts/scrape.py "https://example.com" --raw --out page.md\n'
            '  python scripts/scrape.py "https://example.com" --images\n'
            '  python scripts/scrape.py "https://example.com" --download 2 --image-filter "cdn.example.com/img/" --out-dir images\n'
            "\n"
            "Exit codes:\n"
            "  0  success\n"
            "  2  invalid arguments\n"
            "  3  crawl failed, the page returned no content, or no image could be found/downloaded\n"
        ),
    )
    parser.add_argument(
        "url",
        nargs="?",
        help="Absolute http(s) URL of the page to scrape.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Check installed dependencies, then exit.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--raw",
        action="store_true",
        help="Print the page as clean markdown (default when no other mode is given).",
    )
    mode.add_argument(
        "--images",
        action="store_true",
        help=(
            "Print a JSON list of images found on the page: img/source tags, "
            "lazy/srcset attributes, CSS urls (including background-image) and social meta tags."
        ),
    )
    mode.add_argument(
        "--download",
        type=int,
        metavar="N",
        help="Download up to N images from the page into --out-dir and print a JSON manifest.",
    )
    parser.add_argument(
        "--max-chars",
        type=int,
        metavar="N",
        default=None,
        help="Truncate markdown to N characters (default: unlimited).",
    )
    parser.add_argument(
        "--image-filter",
        metavar="TEXT",
        default=None,
        help="Only keep images whose URL contains TEXT (case-insensitive). Use with --images or --download.",
    )
    parser.add_argument(
        "--out-dir",
        metavar="DIR",
        default=None,
        help="Directory for --download (default: ./downloaded_images).",
    )
    parser.add_argument(
        "--out",
        metavar="FILE",
        default=None,
        help="Also write the result to FILE (UTF-8).",
    )
    return parser


def _force_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except Exception:
            pass


def _write_out(path_value: str, content: str) -> None:
    out_path = Path(path_value).expanduser()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(content + "\n", encoding="utf-8")
    print(f"Saved result to {out_path}", file=sys.stderr)


def run(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.check:
        return check_environment()

    if not args.url:
        parser.error("the following arguments are required: url (or use --check)")

    if args.max_chars is not None and args.max_chars < 0:
        raise UsageError("--max-chars must be zero or a positive integer.")

    image_mode = args.images or args.download is not None
    if args.image_filter and not image_mode:
        raise UsageError("--image-filter can only be used with --images or --download.")
    if args.out_dir and args.download is None:
        raise UsageError("--out-dir can only be used with --download.")
    if args.download is not None and args.download < 1:
        raise UsageError("--download must be a positive integer.")

    url = validate_url(args.url)

    if image_mode:
        page = crawl_page(url)
        images = filter_images(extract_images(page), args.image_filter)
        if args.images:
            result = json.dumps(images, ensure_ascii=False, indent=2)
            exit_code = EXIT_OK
        else:
            if not images:
                hint = f" matching {args.image_filter!r}" if args.image_filter else ""
                raise CrawlError(f"No images found on the page{hint}.")
            directory = Path(args.out_dir or "downloaded_images").expanduser()
            manifest = download_images(images, directory, args.download or 0)
            result = json.dumps(manifest, ensure_ascii=False, indent=2)
            exit_code = EXIT_OK if manifest["downloaded"] else EXIT_CRAWL
            if not manifest["downloaded"]:
                print("error: could not download any image.", file=sys.stderr)
        if args.out:
            _write_out(args.out, result)
        sys.stdout.write(result + "\n")
        return exit_code

    markdown = crawl_markdown(url)
    result = truncate_text(markdown, args.max_chars) if args.max_chars else markdown
    if args.out:
        _write_out(args.out, result)
    sys.stdout.write(result + "\n")
    return EXIT_OK


def cli(argv: list[str] | None = None) -> int:
    _force_utf8_stdio()
    try:
        return run(argv)
    except UsageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except CrawlError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_CRAWL
    except KeyboardInterrupt:
        print("error: interrupted", file=sys.stderr)
        return 130
    except SystemExit:
        raise
    except Exception as exc:  # pragma: no cover - defensive fallback
        print(f"error: unexpected failure: {exc}", file=sys.stderr)
        return EXIT_UNEXPECTED


if __name__ == "__main__":
    sys.exit(cli())
