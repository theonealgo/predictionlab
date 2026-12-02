import { useEffect, useState } from 'react';
import { getJson } from '../api.js';

// Same sport order / link chrome as SportsList — Dogs only filters the slate.
const SPORTS = [
  'NBA', 'NFL', 'NHL', 'MLB', 'NCAAB', 'NCAAF', 'NCAAW',
  'WNBA', 'CFL', 'SOCCER', 'TENNIS', 'UFC', 'GOLF',
];

const NAMES = {
  SOCCER: 'Soccer', TENNIS: 'Tennis', UFC: 'UFC', GOLF: 'Golf',
};

function activeSport(address) {
  try {
    const url = new URL(address, window.location.origin);
    const raw = (url.searchParams.get('sport') || '').toUpperCase();
    return SPORTS.includes(raw) ? raw : '';
  } catch (_) {
    return '';
  }
}

export default function DogsNav({ address }) {
  const [counts, setCounts] = useState({});
  const [inSeason, setInSeason] = useState({});
  const sport = activeSport(address);

  useEffect(() => {
    let alive = true;
    getJson('/dogs/api/sport-counts', { maxAge: 30_000 })
      .then((data) => {
        if (!alive) return;
        setCounts(data?.counts || {});
        setInSeason(data?.in_season || {});
      })
      .catch(() => {});
    return () => { alive = false; };
  }, [address]);

  const featured = SPORTS.filter((key) => (counts[key] || 0) > 0);
  const other = SPORTS.filter((key) => (counts[key] || 0) === 0 && inSeason[key] !== false);
  const offseason = SPORTS.filter((key) => (counts[key] || 0) === 0 && inSeason[key] === false);

  return (
    <aside className="pl-left is-dogs-nav" aria-label="Dogs sports">
      <div className="pl-sports-panel">
        <nav className="pl-sport-nav">
          <div className="pl-left-title">Featured</div>
          {featured.length === 0 && (
            <span className="pl-nav-status pl-nav-empty">No dogs today</span>
          )}
          {featured.map((key) => (
            <a
              key={key}
              href={`/dogs?sport=${encodeURIComponent(key)}`}
              className={`pl-sport-link${sport === key ? ' is-active' : ''}`}
            >
              <span>{NAMES[key] || key}</span>
              <span className="pl-sport-status today">Today · {counts[key] || 0}</span>
            </a>
          ))}
          {other.length > 0 && (
            <>
              <div className="pl-left-title pl-left-title-sub">Other sports</div>
              {other.map((key) => (
                <a
                  key={key}
                  href={`/dogs?sport=${encodeURIComponent(key)}`}
                  className={`pl-sport-link${sport === key ? ' is-active' : ''}`}
                >
                  <span>{NAMES[key] || key}</span>
                  <span className="pl-sport-status">Today · 0</span>
                </a>
              ))}
            </>
          )}
          {offseason.length > 0 && (
            <>
              <div className="pl-left-title pl-left-title-sub">Off season</div>
              {offseason.map((key) => (
                <a
                  key={key}
                  href={`/dogs?sport=${encodeURIComponent(key)}`}
                  className={`pl-sport-link${sport === key ? ' is-active' : ''}`}
                >
                  <span>{NAMES[key] || key}</span>
                  <span className="pl-sport-status">Off season</span>
                </a>
              ))}
            </>
          )}
        </nav>
      </div>
    </aside>
  );
}
