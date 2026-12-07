"""Serve the React front end (built into static/web/) at the site's main addresses.

Visitors opening /, /<sport>-picks, /<sport>-projections, /player-props or /all-sports-picks get the
React page; the same pages stay at /classic/... (see _ClassicPrefix in NHL77FINAL). Only real visitor
requests get React: the site's own in-process page builds (test client, saved-page rebuilds) keep
getting the classic HTML they read. PL_REACT=0 turns React off and serves the classic pages again.
"""
import os
import re
from pathlib import Path

from site_words import RENAMED, SERVED_BY

ROOT = Path(__file__).resolve().parent
SHELL_FILE = ROOT / 'static' / 'web' / 'index.html'
CANONICAL = 'https://predictionlab.io'

_STYLE_LINK = re.compile(r'<link rel="stylesheet"(?: crossorigin)? href="(/static/[^"?]+\.css)"(?: crossorigin)?\s*/?>')


def _inline_styles(html):
    """Put the site's own stylesheets in the page, so the first paint does not wait on them."""
    def swap(m):
        try:
            css = (ROOT / m.group(1).lstrip('/')).read_text(encoding='utf-8')
        except OSError:
            return m.group(0)
        css = _minify_css(css).replace('</', '<\\/')
        return f'<style data-href="{m.group(1)}">{css}</style>'
    html = _STYLE_LINK.sub(swap, html)
    return re.sub(r'(<style\b[^>]*>)(.*?)(</style>)',
                  lambda m: m.group(1) + _minify_css(m.group(2)) + m.group(3), html, flags=re.S)


def _minify_css(css):
    css = re.sub(r'/\*.*?\*/', '', css, flags=re.S)
    css = re.sub(r'\s+', ' ', css)
    return re.sub(r'\s*([{};,])\s*', r'\1', css).replace(';}', '}').strip()


SPORT_NAMES = {
    'nhl': 'NHL', 'nba': 'NBA', 'mlb': 'MLB', 'nfl': 'NFL', 'ncaab': 'NCAAB', 'ncaaf': 'NCAAF',
    'ncaaw': 'NCAAW', 'wnba': 'WNBA', 'cfl': 'CFL', 'soccer': 'Soccer', 'tennis': 'Tennis', 'ufc': 'UFC',
    'golf': 'Golf',
}
_SPORT_PAGE = re.compile(r'^/(%s)-(picks|projections|predictions)/?$' % '|'.join(SPORT_NAMES))
_OLD_SPORT_PAGE = re.compile(r'^/(%s|all-sports)-(picks|projections)/?$' % '|'.join(SPORT_NAMES))
_NEW_SPORT_PAGE = re.compile(r'^/(%s|all-sports)-predictions(/?)$' % '|'.join(SPORT_NAMES))
_OTHER_PAGES = {
    '/blog': ('Prediction Lab Blog | predictionlab.io',
              'Original sports roundups, verified final scores, and the latest from Prediction Lab.'),
    '/sports-props': ('Sports Props | Prediction Lab',
                      'Explore player props by sport and review recorded results by model and prop type.'),
    '/all-sports-predictions': ('All Sports Predictions Today | Prediction Lab',
                                "Every sport's AI predictions on one page, with each prediction type's recent record."),
    '/': ('PredictionLab | Machine Learning Sports Forecasting',
          'Explore machine learning sports forecasting powered by predictive models, '
          'statistical analysis and data-driven insights across NBA, NFL, NHL, MLB and more.'),
    '/player-props': ('Players | Prediction Lab',
                      'AI player forecasts with each model graded in public.'),
    '/player-props-results': ('Prop Results | Prediction Lab',
                              'Recorded player-prop results by sport, model, and prop type.'),
    '/dogs': ('Dogs — Underdog Predictions | Prediction Lab',
              'Underdog moneyline and spread picks by sport, with graded dogs results.'),
    '/dogs-picks': ('Dogs — Underdog Predictions | Prediction Lab',
                   'Underdog moneyline and spread picks by sport, with graded dogs results.'),
    '/all-sports-picks': ('All Sports Predictions Today | Prediction Lab',
                          "Every sport's AI predictions on one page, with each prediction type's recent record."),
    '/all-sports-projections': ('All Sports Predictions Today | Prediction Lab',
                                "Every sport's AI projections on one page, with each pick type's recent record."),
    # Props & Models menu + Daily Results (blog feed box beside the classic page).
    # Every visitor URL + rename target must be listed or React never mounts BlogFeedBox.
    '/performance': ('Model Performance | Prediction Lab',
                     'Model performance records across sports on Prediction Lab.'),
    '/ladder-picks': ('The Ladder | Prediction Lab',
                     'The Prediction Lab ladder — parlays backed by graded records.'),
    '/ladder': ('The Ladder | Prediction Lab',
                'The Prediction Lab ladder — parlays backed by graded records.'),
    '/daily-report': ('Daily Results | Prediction Lab',
                     'Daily model results across every sport on Prediction Lab.'),
    '/our-model-vs-sportsbooks': ('Model vs Market Consensus | Prediction Lab',
                                 'How Prediction Lab models compare with market-implied probabilities.'),
    '/our-model-vs-market': ('Model vs Market Consensus | Prediction Lab',
                             'How Prediction Lab models compare with market-implied probabilities.'),
    '/tutorial': ('Tutorial | Prediction Lab',
                  'How to read Prediction Lab model predictions, scores, spreads, and totals.'),
    '/ai-sports-betting-picks-today': ('AI Projections Today | Prediction Lab',
                                      "Today's AI sports projections from Prediction Lab."),
    '/ai-sports-predictions-today': ('AI Projections Today | Prediction Lab',
                                    "Today's AI sports projections from Prediction Lab."),
    '/ai-sports-projections-today': ('AI Projections Today | Prediction Lab',
                                    "Today's AI sports projections from Prediction Lab."),
    '/tools': ('Quantitative Sports Analytics Calculators | PredictionLab',
               'Free calculators for implied probability, expected value, market hold, no-vig fair value, '
               'closing line value, and the Kelly criterion.'),
}

_TOOL_PAGES = {
    '/tools/odds-conversion-calculator': (
        'Free Implied Probability Calculator | Quantitative Sports Analytics',
        'Convert American, decimal, and fractional prices to implied probability.',
    ),
    '/tools/parlay-calculator': (
        'Parlay Calculator — Combined Odds, Payout & Profit | PredictionLab',
        'Free parlay calculator for American odds: add legs, see combined decimal and American odds, '
        'implied win probability, total payout, and net profit.',
    ),
    '/tools/hold-calculator': (
        'Hold Calculator — Sportsbook Overround & Vig | PredictionLab',
        'Enter both sides, or a three-way price, and see implied probability, overround, and hold.',
    ),
    '/tools/no-vig-calculator': (
        'No-Vig Fair Odds Calculator | PredictionLab',
        'Remove the margin from a two-way or three-way price to see fair probabilities.',
    ),
    '/tools/clv-calculator': (
        'CLV Calculator — Closing Line Value | PredictionLab',
        'Free closing line value (CLV) calculator: compare odds taken vs closing odds, optional '
        'no-vig close, and see CLV % with a clear positive/negative badge.',
    ),
    '/tools/kelly-criterion-calculator': (
        'Kelly Criterion Calculator — Stake Sizing | PredictionLab',
        'Free Kelly criterion calculator: compute EV, full Kelly, and half/quarter Kelly stake '
        'recommendations from bankroll, American odds, and true win probability.',
    ),
}


def _page_meta(path):
    """(title, description) for a React page, or None when the path is not one."""
    clean = path.rstrip('/') or '/'
    if clean in _OTHER_PAGES:
        return _OTHER_PAGES[clean]
    if clean in _TOOL_PAGES:
        return _TOOL_PAGES[clean]
    match = _SPORT_PAGE.match(path)
    if not match:
        return None
    name = SPORT_NAMES[match.group(1)]
    return (f'{name} Predictions Today: AI Win Probabilities | Prediction Lab',
            f"Today's {name} predictions from Prediction Lab: win probabilities from six models, "
            'model lines, and every result graded in public.')


def _esc(text):
    return text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')


def _real_visitor(environ):
    """A browser or crawler, not the site's own in-process page builds (test client, saved-page rebuilds)."""
    if 'gunicorn.socket' not in environ and 'werkzeug.socket' not in environ:
        return False
    return not environ.get('HTTP_X_PL_RESULTS_REBUILD') and not environ.get('pl.classic')


class PublicPaths:
    """Sport pages are public at /<sport>-predictions; the old -picks / -projections addresses forward there (301).
    The server's own builds keep reading the -picks paths, so nothing that builds or saves pages changes."""

    def __init__(self, wsgi_app):
        self.wsgi_app = wsgi_app

    def __call__(self, environ, start_response):
        path = environ.get('PATH_INFO', '')
        # /classic/... iframes must hit the Flask page; never 301 them away.
        if environ.get('pl.classic'):
            return self.wsgi_app(environ, start_response)
        renamed = RENAMED.get(path.rstrip('/') or '/')
        if renamed and environ.get('REQUEST_METHOD') in ('GET', 'HEAD') and _real_visitor(environ):
            target = renamed + ('?' + environ['QUERY_STRING'] if environ.get('QUERY_STRING') else '')
            start_response('301 Moved Permanently', [('Location', target), ('Content-Length', '0'),
                                                     ('Cache-Control', 'public, max-age=3600')])
            return [b'']
        match = _OLD_SPORT_PAGE.match(path)
        host = (environ.get('HTTP_HOST') or '').split(':')[0].lower()
        if (match and environ.get('REQUEST_METHOD') in ('GET', 'HEAD') and _real_visitor(environ)
                and not host.startswith('www.') and not host.endswith('underdogs.bet')):
            target = f'/{match.group(1)}-predictions'
            if environ.get('QUERY_STRING'):
                target += '?' + environ['QUERY_STRING']
            start_response('301 Moved Permanently', [('Location', target), ('Content-Length', '0'),
                                                     ('Cache-Control', 'public, max-age=3600')])
            return [b'']
        return self.wsgi_app(environ, start_response)


class PredictionsToPicks:
    """Inside the app the sport pages are still the -picks routes: /<sport>-predictions is read as /<sport>-picks."""

    def __init__(self, wsgi_app):
        self.wsgi_app = wsgi_app

    def __call__(self, environ, start_response):
        path = environ.get('PATH_INFO', '')
        match = _NEW_SPORT_PAGE.match(path)
        if match:
            environ['PATH_INFO'] = f'/{match.group(1)}-picks{match.group(2)}'
        elif (path.rstrip('/') or '/') in SERVED_BY:
            environ['PATH_INFO'] = SERVED_BY[path.rstrip('/')]
        return self.wsgi_app(environ, start_response)


class ReactShell:
    """WSGI wrapper: hands real visitors the React page for the main addresses."""

    # Anonymous chrome is identical for every guest — reuse it so HTML TTFB is not
    # a full /api/web/chrome rebuild on every homepage hit (field CrUX TTFB).
    _ANON_CHROME_TTL = 45.0
    _anon_chrome = None
    _anon_chrome_at = 0.0

    def __init__(self, wsgi_app, add_site_tags=None):
        self.wsgi_app = wsgi_app
        self.add_site_tags = add_site_tags
        self._shell = None
        self._shell_mtime = None

    def _shell_html(self):
        try:
            mtime = SHELL_FILE.stat().st_mtime
        except OSError:
            return None
        if self._shell is None or mtime != self._shell_mtime:
            self._shell = _inline_styles(SHELL_FILE.read_text(encoding='utf-8'))
            self._shell_mtime = mtime
        return self._shell

    @staticmethod
    def _wants_react(environ):
        if os.environ.get('PL_REACT', '1') == '0' or environ.get('pl.classic'):
            return False
        if environ.get('REQUEST_METHOD') not in ('GET', 'HEAD'):
            return False
        # A real visitor arrives through the server; the site's own page builds use the test client.
        if 'gunicorn.socket' not in environ and 'werkzeug.socket' not in environ:
            return False
        if environ.get('HTTP_X_PL_RESULTS_REBUILD'):
            return False
        host = (environ.get('HTTP_HOST') or '').split(':')[0].lower()
        if host.endswith('underdogs.bet') or host.startswith('www.'):
            return False  # the app redirects these to the canonical address first
        if host.endswith('predictionlab.io') and environ.get('HTTP_X_FORWARDED_PROTO', 'https') != 'https':
            return False
        return True

    @staticmethod
    def _is_anonymous(environ):
        cookie = environ.get('HTTP_COOKIE') or ''
        # Flask session + remember-me cookies — any of these means personalized chrome.
        return not re.search(r'(?:^|;\s*)(?:session|remember_token)=', cookie, re.I)

    def _visitor_chrome(self, environ):
        """This visitor's header + footer from /api/web/chrome (same cookies), as a dict."""
        import json
        import time
        anon = self._is_anonymous(environ)
        if anon and self._anon_chrome and (time.time() - self._anon_chrome_at) < self._ANON_CHROME_TTL:
            return self._anon_chrome
        sub = {k: v for k, v in environ.items() if k not in ('wsgi.input', 'HTTP_ACCEPT_ENCODING')}
        sub.update({'PATH_INFO': '/api/web/chrome', 'QUERY_STRING': '', 'REQUEST_METHOD': 'GET',
                    'CONTENT_LENGTH': '0', 'HTTP_ACCEPT': 'application/json'})
        sub['wsgi.input'] = __import__('io').BytesIO(b'')
        status = []
        try:
            chunks = self.wsgi_app(sub, lambda s, h, exc_info=None: status.append(s) or (lambda _b: None))
            try:
                body = b''.join(chunks)
            finally:
                if hasattr(chunks, 'close'):
                    chunks.close()
        except Exception:
            return None
        if not status or not status[0].startswith('200') or not body.startswith(b'{'):
            return None
        try:
            data = json.loads(body)
        except ValueError:
            return None
        if not isinstance(data, dict) or not data.get('header'):
            return None
        if anon:
            ReactShell._anon_chrome = data
            ReactShell._anon_chrome_at = time.time()
        return data

    @staticmethod
    def _chrome_script(data):
        import json
        return (json.dumps(data, separators=(',', ':'))
                .replace('</', '<\\/')
                .replace('\u2028', '\\u2028')
                .replace('\u2029', '\\u2029'))

    @staticmethod
    def _soccer_league_wants_classic(environ):
        """League-filtered soccer picks stay on classic HTML (SSR cards + SEO).

        React has no card SSR; ?league=english-premier-league must keep EPL
        cards in the response for the checker and for indexable league pages.
        """
        path = (environ.get('PATH_INFO') or '').rstrip('/') or '/'
        if not re.match(r'^/soccer-(picks|projections|predictions)$', path):
            return False
        qs = environ.get('QUERY_STRING') or ''
        return bool(re.search(r'(?:^|&)league=', qs))

    def __call__(self, environ, start_response):
        path = environ.get('PATH_INFO', '')
        wants = self._wants_react(environ) and not self._soccer_league_wants_classic(environ)
        meta = _page_meta(path) if wants else None
        shell = self._shell_html() if meta else None
        if not shell:
            return self.wsgi_app(environ, start_response)
        title, description = meta
        schema = ""
        clean = path.rstrip("/") or "/"
        if clean in ("/", "/tools") or clean.startswith("/tools/"):
            try:
                from seo_schema import software_application
                schema = "\n    " + software_application()
            except Exception:
                schema = ""
        head = (
            f'<title>{_esc(title)}</title>\n'
            f'    <meta name="description" content="{_esc(description)}" />\n'
            f'    <link rel="canonical" href="{CANONICAL}{_esc(path.rstrip("/") or "/")}" />\n'
            f'    <meta property="og:title" content="{_esc(title)}" />\n'
            f'    <meta property="og:description" content="{_esc(description)}" />\n'
            f'    <meta property="og:type" content="website" />\n'
            f'    <meta property="og:url" content="{CANONICAL}{_esc(path.rstrip("/") or "/")}" />'
            f'{schema}'
        )
        html = re.sub(r'<title>.*?</title>', head, shell, count=1, flags=re.S)
        if path.rstrip('/') == '/blog':
            html = html.replace('</head>',
                                '<meta name="robots" content="index,follow" />'
                                '<meta property="og:type" content="website" />'
                                f'<meta property="og:image" content="{CANONICAL}/static/apple-touch-icon.png" />\n</head>', 1)
        chrome = self._visitor_chrome(environ)
        if chrome:
            html = html.replace(
                '</head>',
                f'<script>window.__PL_CHROME__={self._chrome_script(chrome)}</script>\n</head>',
                1,
            )
            # Real header/footer in a <template> so crawlers and the checker see Sports /
            # Models / Results links without painting a second chrome (React still mounts).
            header = chrome.get('header') or ''
            footer = chrome.get('footer') or ''
            if 'pl2-header' in header and 'site-directory-footer' in footer:
                ssr = f'<template id="pl-chrome-ssr">{header}{footer}</template>\n    '
                html = html.replace('<div id="root"></div>', ssr + '<div id="root"></div>', 1)
        if path.rstrip('/') == '/blog':
            html = self._blog_index(environ, html)
        if self.add_site_tags:
            try:
                html = self.add_site_tags(html)
            except Exception:
                pass
        body = html.encode('utf-8')
        start_response('200 OK', [
            ('Content-Type', 'text/html; charset=utf-8'),
            ('Content-Length', str(len(body))),
            ('Cache-Control', 'private, no-store'),
            ('Vary', 'Cookie'),
        ])
        return [b''] if environ.get('REQUEST_METHOD') == 'HEAD' else [body]

    def _blog_index(self, environ, html):
        import io
        import json
        from blog_feed import initial_html
        sub = {key: value for key, value in environ.items() if key not in ('wsgi.input', 'HTTP_ACCEPT_ENCODING')}
        sub.update(PATH_INFO='/api/web/blog', QUERY_STRING='', REQUEST_METHOD='GET',
                   CONTENT_LENGTH='0', HTTP_ACCEPT='application/json')
        sub['wsgi.input'] = io.BytesIO(b'')
        status = []
        fallback = '<div id="root"><a href="/classic/blog">Read the PredictionLab Blog</a></div>'
        try:
            chunks = self.wsgi_app(sub, lambda s, h, exc_info=None: status.append(s) or (lambda _b: None))
            try:
                payload = json.loads(b''.join(chunks))
            finally:
                if hasattr(chunks, 'close'):
                    chunks.close()
            if not status or not status[0].startswith('200') or not all(key in payload for key in ('news', 'latest')):
                return html.replace('<div id="root"></div>', fallback, 1)
            bootstrap = json.dumps(payload).replace('</', '<\\/').replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')
            html = html.replace('</head>', f'<script>window.__PL_BLOG__={bootstrap}</script>\n</head>', 1)
            return html.replace('<div id="root"></div>', '<div id="root">' + initial_html(payload) + '</div>', 1)
        except Exception:
            return html.replace('<div id="root"></div>', fallback, 1)
