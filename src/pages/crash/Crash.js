import React, { useEffect, useMemo, useRef, useState } from 'react';
import './Crash.css';
import Starfield from './Starfield';
import BetSheet from '../../components/bet/BetSheet';
import { apiFetch } from '../../apiFetch';
import apiBase from '../../apiBase';
import RocketGraph from './RocketGraph';

function useTelegramUserId() {
  return useMemo(() => {
    const tg = window?.Telegram?.WebApp?.initDataUnsafe?.user?.id;
    if (tg) return tg;
    const ls = localStorage.getItem('userId');
    if (ls) return Number(ls);
    const fake = 10001;
    localStorage.setItem('userId', String(fake));
    return fake;
  }, []);
}

const emitBalanceRefresh = () => window.dispatchEvent(new CustomEvent('balance:refresh'));

function stepConfig(x) {
  if (x < 1.20) return { step: 0.03, every: 95 };
  if (x < 1.50) return { step: 0.04, every: 90 };
  if (x < 2.00) return { step: 0.05, every: 85 };
  if (x < 3.00) return { step: 0.06, every: 80 };
  if (x < 5.00) return { step: 0.07, every: 75 };
  return            { step: 0.08, every: 70 };
}

export default function CrashPage() {
  const userId = useTelegramUserId();
  const tgUser = window?.Telegram?.WebApp?.initDataUnsafe?.user;

  const myName =
    [tgUser?.first_name, tgUser?.last_name].filter(Boolean).join(' ') || 'Player';
  const myAvatar = tgUser?.photo_url || null;

  const [state, setState] = useState({
    phase: 'waiting',
    mult: 1.0,
    crash_at: 1.0,
    time_left: 5,
    history: [],
    online: 0,
    top: [],
    public_round: null,
    current_hash: null,
  });

  const [viewMult, setViewMult] = useState(1.0);
  const dispRef = useRef(1.0);
  const lastTickRef = useRef(performance.now());

  const [betOpen, setBetOpen] = useState(false);
  const [myBet, setMyBet] = useState(null);
  const lastPhase = useRef('waiting');

  const [profiles, setProfiles] = useState({});
  const pendingLookupRef = useRef(new Set());

  useEffect(() => {
    if (!userId) return;
    setProfiles((prev) => ({
      ...prev,
      [userId]: { name: myName, avatar: myAvatar }
    }));
  }, [userId, myName, myAvatar]);

  useEffect(() => {
    const ids = (state.top || [])
      .map(b => b.userId ?? b.id)
      .filter(Boolean);

    const toFetch = [];
    for (const id of ids) {
      if (!profiles[id] && !pendingLookupRef.current.has(id)) {
        pendingLookupRef.current.add(id);
        toFetch.push(id);
      }
    }
    if (toFetch.length === 0) return;

    (async () => {
      try {
        let r = await apiFetch('/api/users/lookup', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ids: toFetch })
        });
        if (!r.ok) {
          r = await apiFetch(`/api/users/lookup?ids=${encodeURIComponent(toFetch.join(','))}`);
        }
        if (r.ok) {
          const arr = await r.json();
          const map = {};
          for (const u of (arr || [])) {
            const id = u.userId ?? u.id;
            if (!id) continue;
            const name =
              [u.first_name, u.last_name].filter(Boolean).join(' ')
              || u.name || `ID ${id}`;
            const avatar = u.photo_url || u.avatar || null;
            map[id] = { name, avatar };
          }
          if (Object.keys(map).length) setProfiles(prev => ({ ...prev, ...map }));
        }
      } catch (e) {
        console.warn('users lookup failed', e);
      } finally {
        toFetch.forEach(id => pendingLookupRef.current.delete(id));
      }
    })();
  }, [state.top, profiles]);

  useEffect(() => {
    let es; let pollId;

    const startPoll = () => {
      pollId = setInterval(async () => {
        try {
          const r = await apiFetch('/api/state');
          if (r.ok) setState(await r.json());
        } catch {}
      }, 180);
    };

    const initParam = encodeURIComponent(window?.Telegram?.WebApp?.initData || '');
    const streamUrl = `${apiBase}/api/crash/stream?init=${initParam}`;
    try {
      es = new EventSource(streamUrl);
      es.onmessage = (e) => setState(JSON.parse(e.data));
      es.onerror   = () => { es?.close(); startPoll(); };
    } catch {
      startPoll();
    }

    return () => { es?.close(); clearInterval(pollId); };
  }, []);

  useEffect(() => {
    if (lastPhase.current !== state.phase) {
      if (state.phase === 'waiting') {
        let resolved = false;
        setMyBet((prev) => {
          if (!prev) return null;
          if (prev.queued) {
            return { ...prev, queued: false, cashed: false, roundId: state.round };
          }
          resolved = true;
          return null;
        });
        if (resolved) emitBalanceRefresh();
      }
      lastPhase.current = state.phase;
    }
  }, [state.phase, state.round]);

  useEffect(() => {
    let raf;
    const loop = (t) => {
      const target = state.mult;
      let d = dispRef.current;

      if (state.phase === 'running') {
        const cfg = stepConfig(d);
        if (t - lastTickRef.current >= cfg.every) {
          const next = +(Math.min(target, d + cfg.step).toFixed(2));
          if (next !== d) {
            d = next;
            dispRef.current = d;
            setViewMult(d);
          }
          lastTickRef.current = t;
        }
      } else {
        const want = state.phase === 'waiting' ? 1.0 : target;
        if (want !== d) {
          d = +(want.toFixed(2));
          dispRef.current = d;
          setViewMult(d);
        }
      }

      raf = requestAnimationFrame(loop);
    };

    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, [state.phase, state.mult]);

  async function cashout() {
    if (!myBet || myBet.queued) return;
    try {
      const r = await apiFetch('/api/cashout', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ userId }),
      });
      if (!r.ok) {
        console.warn('cashout error', r.status);
      } else {
        emitBalanceRefresh();
      }
    } catch (e) {
      console.warn('cashout error', e);
    } finally {
      setMyBet((prev) => (prev ? { ...prev, cashed: true } : prev));
    }
  }

  const canCashout = !!myBet && !myBet?.cashed && !myBet?.queued && state.phase === 'running';

  const bigNode =
    state.phase === 'waiting' ? (
      String(Math.max(0, Math.ceil(state.time_left ?? 0)))
    ) : (
      <>
        <span className="xprefix">x</span>
        <span className="digits">{viewMult.toFixed(2)}</span>
      </>
    );

  const totalBank = (state.top || []).reduce((sum, b) => sum + (b.amount || 0), 0);

  const topBetsView = useMemo(() => {
    let list = (state.top || []).map((b) => {
      const id = b.userId ?? b.id;
      const prof = id ? profiles[id] : null;
      const name = prof?.name || b.name || (id ? `ID ${id}` : 'Player');
      const avatar = prof?.avatar || b.avatar || null;
      const isMe = id === userId;
      return { ...b, name, avatar, _isMe: isMe, queued: !!b.queued };
    });

    const hasMine = list.some(b => (b.userId ?? b.id) === userId);
    if (!hasMine && myBet) {
      list.unshift({
        userId,
        name: myName,
        avatar: myAvatar,
        amount: myBet.amount,
        cashed: !!myBet.cashed,
        queued: !!myBet.queued,
        _isMe: true,
      });
    } else {
      const idx = list.findIndex(b => (b.userId ?? b.id) === userId);
      if (idx > 0) {
        const [mine] = list.splice(idx, 1);
        list.unshift(mine);
      }
    }
    return list;
  }, [state.top, profiles, myBet, userId, myName, myAvatar]);

  return (
    <div className="main-crash-div">
      <div className="rocket-main-div">
        <Starfield
          baseColorTop="#070920ff"
          baseColorBottom="#05071dff"
          layers={3}
          dprCap={10}
          baseSpeed={0.1}
        />

        <RocketGraph phase={state.phase} mult={viewMult} topBets={state.top} />
        <div className="graph-frame" aria-hidden="true"></div>

        <div
          className={
            'multiplier ' +
            (state.phase === 'crashed'
              ? 'crashed'
              : state.phase === 'running'
              ? 'running'
              : 'waiting')
          }
          data-key={state.phase === 'waiting' ? Math.ceil(state.time_left ?? 0) : state.phase}
        >
          {bigNode}
        </div>
      </div>

      <div className="history-row">
        {state.history.map((x, i) => (
          <span key={i} className={`history-badge ${x >= 2 ? 'green' : 'red'}`}>
            {x.toFixed(2)}x
          </span>
        ))}
      </div>

      <div className="top-bets">
        {topBetsView.slice(0, 12).map((b, i) => {
          const name = b.name || `ID ${b.userId ?? b.id ?? ''}`;
          const letter = name.trim()[0]?.toUpperCase() || 'U';
          return (
            <div key={b.userId ?? b.id ?? i} className={`bet-row ${b._isMe ? 'me' : ''}`}>
              <div className="bet-left">
                <div className="bet-avatar">
                  {b.avatar ? <img src={b.avatar} alt="" /> : <span>{letter}</span>}
                </div>
                <div className="bet-user">
                  <div className="name">{name}</div>
                  <div className="meta">
                    <i className="bi bi-gem" /> {(b.amount ?? 0).toFixed(2)} TON
                  </div>
                </div>
              </div>
              <div className={'bet-right ' + (b.cashed ? 'win' : 'wait')}>
                {b.cashed && b.cashout_mult ? (
                  <>
                    <div className="payout">{(b.payout ?? 0).toFixed(2)}</div>
                    <div className="x">x{b.cashout_mult.toFixed(2)}</div>
                  </>
                ) : (
                  <div className="pending">{b.queued ? 'В очереди' : 'x1.00'}</div>
                )}
              </div>
            </div>
          );
        })}
      </div>

      <div className="controls">
        {!canCashout ? (
          <button className="place-bet-btn" onClick={() => userId && setBetOpen(true)} disabled={!userId}>
            {myBet
              ? `${myBet.queued ? 'Ставка (очередь)' : 'Ставка'}: ${myBet.amount} TON`
              : 'Сделать ставку'}
          </button>
        ) : (
          <button className="cashout-btn" onClick={cashout}>Вывести</button>
        )}
        <div className="round-stats">
          <span>Игроков: {state.online}</span>
          <span>Банк: {totalBank.toFixed(2)} TON</span>
        </div>
      </div>

      <BetSheet
        userId={userId}
        open={betOpen}
        onClose={() => setBetOpen(false)}
        onPlaced={(amt, queued) => {
          setBetOpen(false);
          setMyBet({
            amount: amt,
            cashed: false,
            queued: !!queued,
            roundId: queued ? null : state.round,
          });
        }}
      />
    </div>
  );
}
