import { useEffect, useMemo, useRef, useState } from 'react';
import { getJson } from '../api.js';
import useCardPages from '../hooks/useCardPages.js';
import { todayET } from '../slateDates.js';
import { trimFrame } from '../frameTools.js';

// Same SportPage shell: left = DogsNav (App), center = real pl-pick cards, right = results.
const SPORTS = [
  'NBA', 'NFL', 'NHL', 'MLB', 'NCAAB', 'NCAAF', 'NCAAW',
  'WNBA', 'CFL', 'SOCCER', 'TENNIS', 'UFC', 'GOLF',
];

function sportFromQuery() {
  const raw = (new URLSearchParams(window.location.search).get('sport') || '').toUpperCase();
  return SPORTS.includes(raw) ? raw : '';
}

function sportSlug(sport) {
  return `${String(sport || 'nba').toLowerCase()}-picks`;
}

function cardGameId(card) {
  return /data-game-id="([^"]+)"/.exec(card?.html || '')?.[1] || '';
}

function dayLabel(iso, todayIso) {
  if (!iso) return 'Upcoming';
  if (iso === todayIso) return 'Today';
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(y, m - 1, d).toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' });
}

// Dogs board: hide prediction-market chips on the shared card face.
function stripKalshi(html) {
  return String(html || '')
    .replace(/<[^>]*\bkalshi\b[^>]*>[\s\S]*?<\/[^>]+>/gi, '')
    .replace(/\sdata-kalshi="[^"]*"/gi, '');
}

function decodeEntities(text) {
  return String(text || '')
    .replace(/&amp;/g, '&')
    .replace(/&nbsp;/g, ' ')
    .replace(/&#39;/g, "'");
}

function parseAmerican(raw) {
  const text = String(raw || '').trim().replace(/\u2212/g, '-').replace(/,/g, '');
  if (!text || /^n\/?a$/i.test(text) || text === '—' || text === '-') return null;
  if (/^even$/i.test(text)) return 100;
  const n = Number(text);
  if (!Number.isFinite(n) || Math.abs(n) < 100) return null;
  return Math.trunc(n);
}

function teamTokens(name) {
  return decodeEntities(name).toLowerCase().split(/[^a-z0-9]+/).filter((w) => w.length > 2);
}

/** True when a spread cell names this team (short or full). */
function cellNamesTeam(cell, team) {
  const cellText = decodeEntities(cell).toLowerCase();
  if (!cellText || !team) return false;
  const full = decodeEntities(team).toLowerCase();
  if (full && cellText.includes(full)) return true;
  const toks = teamTokens(team);
  return toks.length > 0 && toks.every((t) => cellText.includes(t));
}

/** Contents of each face-books-ml block only (never spill into PredictionLab ML). */
function booksMlBlocks(html) {
  return [...String(html || '').matchAll(/face-books-ml"[^>]*>([\s\S]*?)<\/div>/g)].map((m) => m[1]);
}

function fmtAmerican(n) {
  if (n == null || !Number.isFinite(Number(n))) return null;
  const v = Math.trunc(Number(n));
  return v > 0 ? `+${v}` : String(v);
}

function dogSideFromMls(awayMl, homeMl) {
  if (awayMl == null || homeMl == null) return null;
  const a = Number(awayMl);
  const h = Number(homeMl);
  if (!Number.isFinite(a) || !Number.isFinite(h)) return null;
  if (a > 0 && h <= 0) return 'away';
  if (h > 0 && a <= 0) return 'home';
  if (a !== h) return a > h ? 'away' : 'home';
  return null;
}

/**
 * Rewrite face Market Odds from live betting_lines / price_snapshots (Dogs only).
 * Leaves PredictionLab ML untouched.
 */
function applyLiveBooksToHtml(html, book) {
  if (!book || book.away_ml == null || book.home_ml == null) return String(html || '');
  const awayTxt = fmtAmerican(book.away_ml);
  const homeTxt = fmtAmerican(book.home_ml);
  if (!awayTxt || !homeTxt) return String(html || '');
  const awayCls = book.away_ml > 0 ? 'dog' : 'fav';
  const homeCls = book.home_ml > 0 ? 'dog' : (book.away_ml > 0 ? 'fav' : (book.home_ml < book.away_ml ? 'fav' : 'dog'));
  let i = 0;
  return String(html || '').replace(
    /(<div class="ml-line face-books-ml">[\s\S]*?<span class="ml-num)[^"]*("[^>]*>)([^<]*)(<\/span>)/g,
    (full, pre, mid, _old, close) => {
      const txt = i === 0 ? awayTxt : homeTxt;
      const cls = i === 0 ? awayCls : homeCls;
      i += 1;
      if (i > 2) return full;
      return `${pre} ${cls}${mid}${txt}${close}`;
    },
  );
}

/**
 * Market underdog only — never PredictionLab ML.
 * Prefer live books API; else face Books ML; else books spread.
 */
function parseMarketDogSide(html, liveBook) {
  if (liveBook?.dog_side === 'away' || liveBook?.dog_side === 'home') {
    return liveBook.dog_side;
  }
  const fromLive = dogSideFromMls(liveBook?.away_ml, liveBook?.home_ml);
  if (fromLive) return fromLive;

  const src = String(html || '');
  const away = decodeEntities(/data-away="([^"]+)"/.exec(src)?.[1] || '');
  const home = decodeEntities(/data-home="([^"]+)"/.exec(src)?.[1] || '');
  const blocks = booksMlBlocks(src);

  const bookClasses = blocks.map((b) => /class="ml-num\s+(dog|fav)"/.exec(b)?.[1] || null);
  if (bookClasses.length >= 2 && bookClasses.includes('dog')) {
    if (bookClasses[0] === 'dog' && bookClasses[1] !== 'dog') return 'away';
    if (bookClasses[1] === 'dog' && bookClasses[0] !== 'dog') return 'home';
  }

  const bookNums = blocks.map((b) => {
    const raw = /class="ml-num[^"]*"[^>]*>([^<]*)/.exec(b)?.[1];
    return parseAmerican(raw);
  });
  if (bookNums.length >= 2 && bookNums[0] != null && bookNums[1] != null) {
    return dogSideFromMls(bookNums[0], bookNums[1]);
  }

  const spreadLabel = decodeEntities(
    /data-books-spread="([^"]*)"/.exec(src)?.[1]
    || /market-k">Spread<\/td>\s*<td class="val-books">([^<]*)/.exec(src)?.[1]
    || '',
  ).trim();
  if (spreadLabel && away && home && !/^n\/?a$/i.test(spreadLabel) && spreadLabel !== '—') {
    if (cellNamesTeam(spreadLabel, away) && /[−-]\s*\d/.test(spreadLabel)) return 'home';
    if (cellNamesTeam(spreadLabel, home) && /[−-]\s*\d/.test(spreadLabel)) return 'away';
    if (cellNamesTeam(spreadLabel, away) && /\+\s*\d/.test(spreadLabel)) return 'away';
    if (cellNamesTeam(spreadLabel, home) && /\+\s*\d/.test(spreadLabel)) return 'home';
  }
  return null;
}

/**
 * Keep card when a face chip picks the market ML dog, or PL/XSharp take the dog spread.
 * Red-mark those chips and Spread table cells — never invent picks.
 */
function markFaceDogPicks(html, liveBook) {
  let src = applyLiveBooksToHtml(html, liveBook);
  const dogSide = parseMarketDogSide(src, liveBook);
  if (!dogSide) {
    return { keep: false, html: src, dogSide: null, dogModels: [], spreadDogs: [], liveApplied: Boolean(liveBook) };
  }
  const away = decodeEntities(/data-away="([^"]+)"/.exec(src)?.[1] || '');
  const home = decodeEntities(/data-home="([^"]+)"/.exec(src)?.[1] || '');
  const dogTeam = dogSide === 'away' ? away : home;
  const dogModels = [];
  const spreadDogs = [];

  let next = src.replace(
    /<div class="pc-box([^"]*)">([\s\S]*?)<\/div>\s*(?=<div class="pc-box|<\/div>\s*<\/div>)/g,
    (full, cls, inner) => {
      const side = /pc-side\s+(home|away)/.exec(inner)?.[1];
      const name = /pc-name[^>]*>([^<]+)/.exec(inner)?.[1]?.trim() || '';
      if (side !== dogSide) return full;
      dogModels.push(name);
      if (/\bis-dog-pick\b/.test(cls)) return full;
      return `<div class="pc-box is-dog-pick${cls}">${inner}</div>`;
    },
  );

  next = next.replace(
    /(<td class="market-k">Spread<\/td>\s*<td class="val-books">[\s\S]*?<\/td>\s*)(<td class="val-pl">)([^<]*)(<\/td>\s*)(<td class="val-xs">)([^<]*)(<\/td>)/i,
    (full, pre, plOpen, plText, plClose, xsOpen, xsText, xsClose) => {
      const plDog = cellNamesTeam(plText, dogTeam);
      const xsDog = cellNamesTeam(xsText, dogTeam);
      if (plDog) spreadDogs.push('PredictionLab');
      if (xsDog) spreadDogs.push('XSharp');
      const plCls = plDog ? 'val-pl is-dog-spread' : 'val-pl';
      const xsCls = xsDog ? 'val-xs is-dog-spread' : 'val-xs';
      return `${pre}<td class="${plCls}">${plText}${plClose}<td class="${xsCls}">${xsText}${xsClose}`;
    },
  );

  return {
    keep: dogModels.length > 0 || spreadDogs.length > 0,
    html: next,
    dogSide,
    dogModels,
    spreadDogs,
    liveApplied: Boolean(liveBook && liveBook.away_ml != null && liveBook.home_ml != null),
  };
}

export default function DogsPage() {
  const [sport, setSport] = useState(() => sportFromQuery() || 'NBA');
  const [extraDays, setExtraDays] = useState(0);
  const [mobilePane, setMobilePane] = useState('predictions');
  const [me, setMe] = useState(null);
  const [resultsGo, setResultsGo] = useState(false);
  const [todayIso, setTodayIso] = useState(() => todayET());
  const [liveBooks, setLiveBooks] = useState({});

  const slug = sportSlug(sport);
  const { payload, error, loadingMore, loadMore, ready: cardsReady } = useCardPages(
    slug, true, extraDays, null,
  );
  const cards = payload?.cards || [];

  useEffect(() => {
    let alive = true;
    getJson('/api/web/me', { maxAge: 0 })
      .then((data) => { if (alive) setMe(data); })
      .catch(() => { if (alive) setMe({ loggedIn: false, premium: false }); });
    return () => { alive = false; };
  }, []);

  useEffect(() => {
    const sync = () => {
      const next = sportFromQuery();
      if (next && next !== sport) {
        setSport(next);
        setExtraDays(0);
      }
    };
    window.addEventListener('popstate', sync);
    const timer = window.setInterval(sync, 400);
    return () => {
      window.removeEventListener('popstate', sync);
      window.clearInterval(timer);
    };
  }, [sport]);

  useEffect(() => {
    let alive = true;
    getJson('/dogs/api/sport-counts', { maxAge: 30_000 })
      .then((data) => {
        if (!alive || sportFromQuery()) return;
        const counts = data?.counts || {};
        const first = SPORTS.find((key) => (counts[key] || 0) > 0);
        if (first) setSport(first);
      })
      .catch(() => {});
    return () => { alive = false; };
  }, []);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    params.set('sport', sport);
    params.delete('tab');
    if (extraDays > 0) params.set('days', String(extraDays));
    else params.delete('days');
    const next = `/dogs?${params.toString()}`;
    if (next !== `${window.location.pathname}${window.location.search}`) {
      window.history.replaceState({}, '', next);
    }
  }, [sport, extraDays]);

  useEffect(() => {
    setResultsGo(false);
    const timer = window.setTimeout(() => setResultsGo(true), 1200);
    return () => window.clearTimeout(timer);
  }, [sport]);

  // Latest sportsbook MLs for this sport (corrects stale lock-card face odds on Dogs only).
  useEffect(() => {
    let alive = true;
    getJson(`/dogs/api/live-books?sport=${encodeURIComponent(sport)}`, { maxAge: 60_000 })
      .then((data) => {
        if (!alive) return;
        setLiveBooks(data?.books || {});
      })
      .catch(() => { if (alive) setLiveBooks({}); });
    return () => { alive = false; };
  }, [sport]);

  // Face-chip underdog filter — live books first, then face Books / books-spread.
  const dogCards = useMemo(() => {
    const out = [];
    for (const card of cards) {
      const gid = cardGameId(card);
      const live = liveBooks[gid] || null;
      const marked = markFaceDogPicks(stripKalshi(card.html), live);
      if (!marked.keep) continue;
      out.push({
        ...card,
        html: marked.html,
        _dogSide: marked.dogSide,
        _dogModels: marked.dogModels,
        _spreadDogs: marked.spreadDogs,
        _liveApplied: marked.liveApplied,
        _liveAway: live?.away_ml,
        _liveHome: live?.home_ml,
      });
    }
    return out;
  }, [cards, liveBooks]);

  useEffect(() => { setTodayIso(todayET()); }, [payload, dogCards]);

  const visibleDays = useMemo(() => {
    const byDay = new Map();
    for (const card of dogCards) {
      const day = String(card.date || '').slice(0, 10) || 'upcoming';
      if (!byDay.has(day)) byDay.set(day, []);
      byDay.get(day).push(card);
    }
    return [...byDay.entries()].sort(([a], [b]) => a.localeCompare(b));
  }, [dogCards]);

  const resultsSrc = useMemo(
    () => `/classic/dogs?tab=results&sport=${encodeURIComponent(sport)}&embed=1`,
    [sport],
  );
  // Uncontrolled iframe src: React must not reset form navigations (dates/model/market).
  const resultsFrameRef = useRef(null);
  const resultsEnabled = resultsGo || mobilePane === 'results' || cardsReady;
  useEffect(() => {
    if (!resultsEnabled) return;
    const node = resultsFrameRef.current;
    if (!node) return;
    if (node.getAttribute('data-dogs-sport') === sport && node.getAttribute('src')) return;
    node.setAttribute('data-dogs-sport', sport);
    node.src = resultsSrc;
    // #region agent log
    // #endregion
  }, [sport, resultsSrc, resultsEnabled]);
  const allowed = Boolean(me?.loggedIn && me?.premium);

  // #region agent log
  useEffect(() => {
    const sample = dogCards.slice(0, 8).map((c) => ({
      gameId: cardGameId(c),
      dogSide: c._dogSide,
      dogModels: c._dogModels,
      spreadDogs: c._spreadDogs,
      liveApplied: c._liveApplied,
      liveAway: c._liveAway,
      liveHome: c._liveHome,
    }));
    const rejected = cards.length - dogCards.length;
  }, [allowed, sport, slug, cards.length, dogCards, liveBooks]);
  // #endregion

  if (!allowed) {
    const gate = me == null
      ? <p className="pl-empty">Loading membership…</p>
      : !me.loggedIn ? (
        <div className="pl-login-prompt">
          Log in to open Dogs.{' '}
          <a href={`/login?next=${encodeURIComponent('/dogs')}`}>Log in</a>
          {' '}or <a href="/plans">view plans</a>.
        </div>
      ) : (
        <div className="pl-login-prompt">
          Premium membership is required for Dogs. <a href="/plans">View plans</a>.
        </div>
      );
    return <main className="pl-center">{gate}</main>;
  }

  return (
    <>
      <div className="pl-mobile-switch" role="tablist" aria-label="Show predictions or results">
        {[['predictions', 'Predictions'], ['results', 'Results']].map(([key, label]) => (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={mobilePane === key}
            className={mobilePane === key ? 'active' : ''}
            onClick={() => { setMobilePane(key); window.scrollTo({ top: 0 }); }}
          >
            {label}
          </button>
        ))}
      </div>

      <main className={mobilePane === 'predictions' ? 'pl-center' : 'pl-center pl-mobile-hidden'}>
        <h1 className="pl-title">Dogs · {sport}</h1>
        {error && <p className="pl-empty">Could not load games: {error}</p>}
        {!error && !cardsReady && <p className="pl-empty">Loading games…</p>}
        {!error && cardsReady && dogCards.length === 0 && (
          <p className="pl-empty" data-dogs-empty="1">
            No open underdog picks for {sport} right now.
          </p>
        )}
        {visibleDays.map(([day, list]) => (
          <section key={day || 'upcoming'} className="pl-day">
            <h2 className="pl-day-title">{dayLabel(day, todayIso)}</h2>
            {list.map((card, index) => (
              <div
                className="pl-card-row"
                key={`${day}-${cardGameId(card) || index}`}
                dangerouslySetInnerHTML={{ __html: card.html }}
              />
            ))}
          </section>
        ))}
        {extraDays === 0 && dogCards.length === 0 && cardsReady && (
          <button type="button" className="pl-show-more" onClick={() => setExtraDays(2)}>
            Show the next two days
          </button>
        )}
        {extraDays > 0 && payload?.refreshing && (
          <p className="pl-empty">Loading the next two days…</p>
        )}
        {payload?.hasMore && (
          <button type="button" className="pl-show-more" disabled={loadingMore} onClick={loadMore}>
            {loadingMore ? 'Loading more games…' : 'Load more games'}
          </button>
        )}
      </main>

      <aside className={mobilePane === 'results' ? 'pl-right' : 'pl-right pl-mobile-hidden'}>
        <div className="pl-right-title">Results</div>
        {resultsEnabled ? (
          <iframe
            ref={resultsFrameRef}
            className="pl-results-frame dg-embed-frame"
            title={`${sport} dogs results`}
            onLoad={(event) => {
              trimFrame(event.currentTarget);
              // #region agent log
              try {
                const frame = event.currentTarget;
                const doc = frame.contentDocument;
                const loc = frame.contentWindow?.location;
                const startVal = doc?.getElementById('start')?.value || '';
                const endVal = doc?.getElementById('end')?.value || '';
                const form = doc?.getElementById('dg-res-form');
                if (form && !form.dataset.dogsFilterLog) {
                  form.dataset.dogsFilterLog = '1';
                  form.addEventListener('submit', () => {
                    const fd = new FormData(form);
                  });
                }
              } catch (_) { /* ignore */ }
              // #endregion
            }}
          />
        ) : (
          <p className="pl-empty">Loading results…</p>
        )}
      </aside>
    </>
  );
}
