"""Branded "Page not found" page: /404.html (English only, at the site root). stdlib only.

GitHub Pages serves /404.html (with HTTP 404) for every path that has no file. Until Dec 9, 2026 there was none, so the
URLs retired on Oct 25, 2026 (coin pages such as /xrp/, /trades/, /classic/ in every language) and any mistyped link
showed GitHub's plain grey "File not found" page with no way back into the site.

The same file answers at any depth (/xrp/, /es/trades/T001/, ...), so every link and asset here is root-absolute ("/...").
It is noindex, has no canonical, og:url or hreflang, and is not in the sitemap. Built from build_pages.py (English pass)
and published by scripts/build_site.py (ROOT_FILES).
"""
import re

PATH = "404.html"
TITLE = "Page not found | Lumi Trades"
DESC = "There is no page at this address on lumitrades.io. Go to the vendor trust list, the free seller check or the home page."
R = "/"   # root-absolute: the page is served at whatever path was missing

LINKS = (
    ("trust/", "Vendor trust list",
     "Dated results of Lumi's small paid test-buys of x402 sellers on Base, XRPL and Stellar."),
    ("agents/#trust", "Check a seller before you pay",
     "The free check for an x402 seller, for people and AI agents."),
    ("how-it-works/", "How Lumi tests x402 sellers",
     "What a test-buy is, what Lumi records and how a result becomes a label."),
    ("", "Home", "Start from the lumitrades.io home page."),
)


def _head_fixups(page):
    """noindex, and nothing that names this URL as a page of its own (it answers at every missing path)."""
    page = page.replace('<meta name="robots" content="index, follow, max-image-preview:large">',
                        '<meta name="robots" content="noindex, follow">', 1)
    page = re.sub(r'<link rel="canonical" href="[^"]*">\n?', "", page)
    page = re.sub(r'<meta property="og:url" content="[^"]*">\n?', "", page)
    page = re.sub(r'<link rel="alternate" hreflang="[^"]*" href="[^"]*">\n?', "", page)
    page = re.sub(r'<meta property="og:locale:alternate" content="[^"]*">\n?', "", page)
    page = re.sub(r'<script type="application/ld\+json">.*?</script>\n?', "", page, count=1, flags=re.S)
    return re.sub(r'<details class="lang-menu">.*?</details>', "", page, flags=re.S)


def page(h, tp, V, gen_date):
    E = h.E
    cards = "".join(f'<section class="card cp-sec"><h2><a href="{R}{href}">{E(name)}</a></h2><p>{E(txt)}</p>'
                    f'<a class="cp-link" href="{R}{href}">{E("Open →")}</a></section>\n' for href, name, txt in LINKS)
    body = f"""<main class="wrap cp-main ag-main">
<p class="cp-crumb"><a href="{R}">Lumi Trades</a> › Page not found</p>
<h1>Page not found</h1>
<p class="cp-lede">There is no page at this address. It may have moved, or the link may be out of date.</p>
<p>Some older pages were retired on Oct 25, 2026, when this site became a trust list for x402 sellers.</p>
<div class="cp-cols">
{cards}</div>
<p>Followed a link from this site that should work? Email <a href="mailto:hello@lumitrades.io">hello@lumitrades.io</a>.</p>
</main>
"""
    head = tp.page_head(h, TITLE, DESC, h.SITE + PATH, V, "", "website").replace("{ASSETS}", tp.assets(h, R, V, mono=False))
    return _head_fixups(head + tp.chrome(h, R, R, [], V, "", None) + body + tp.footer(h, R, gen_date))


def build(h, tp, V, gen_date, write):
    """English only (h.L.en). Not in the sitemap: returns nothing."""
    write(PATH, page(h, tp, V, gen_date))
