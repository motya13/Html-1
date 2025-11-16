import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import './Profile.css';
import { apiFetch } from '../../apiFetch';
import { TopUpSheet } from '../../components/topbar/TopBar';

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

export default function ProfilePage() {
  const tgUser = window?.Telegram?.WebApp?.initDataUnsafe?.user;
  const userId = useTelegramUserId();

  const displayName = useMemo(() => {
    return [tgUser?.first_name, tgUser?.last_name].filter(Boolean).join(' ') || 'Player';
  }, [tgUser?.first_name, tgUser?.last_name]);

  const avatarUrl = tgUser?.photo_url || null;

  const [balanceTon, setBalanceTon] = useState('0.00');
  const [balanceUsdt, setBalanceUsdt] = useState('0.00');
  const [stats, setStats] = useState({ played: 0, best_mult: 0, net: 0 });
  const [recent, setRecent] = useState([]);
  const [referral, setReferral] = useState({
    balance: '0.00',
    count: 0,
    link: '',
    percent: 0.03,
    min_withdraw: 1,
  });
  const [topUpOpen, setTopUpOpen] = useState(false);
  const [withdrawOpen, setWithdrawOpen] = useState(false);

  const fetchProfile = useCallback(async () => {
    try {
      const resp = await apiFetch(`/api/me?userId=${userId}`);
      if (!resp.ok) return;
      const data = await resp.json();
      setBalanceTon((data?.balances?.ton ?? 0).toFixed(2));
      setBalanceUsdt((data?.balances?.usdt ?? 0).toFixed(2));
      setStats({
        played: data?.stats?.played ?? 0,
        best_mult: data?.stats?.best_mult ?? 0,
        net: data?.stats?.net ?? 0,
      });
      const recentFeed = Array.isArray(data?.recent) && data.recent.length
        ? data.recent
        : buildPlaceholderRecent();
      setRecent(recentFeed.slice(0, 4));
      const ref = data?.referral || {};
      setReferral({
        balance: Number(ref.balance ?? 0).toFixed(2),
        count: ref.count ?? 0,
        link: ref.link || '',
        percent: ref.percent ?? 0.03,
        min_withdraw: ref.min_withdraw ?? 1,
      });
    } catch (e) {
      console.warn('profile load error:', e);
    }
  }, [userId]);

  useEffect(() => {
    fetchProfile();
  }, [fetchProfile]);

  useEffect(() => {
    const handler = () => fetchProfile();
    window?.addEventListener?.('balance:refresh', handler);
    return () => window?.removeEventListener?.('balance:refresh', handler);
  }, [fetchProfile]);

  const netValue = Number(stats.net || 0);
  const referralBalanceValue = parseFloat(referral.balance) || 0;
  const fallbackLink = `https://t.me/GiftsRocketBot?startapp=${userId}`;
  const referralLink = referral.link || fallbackLink;

  const handleCopyReferral = () => {
    if (!referralLink) return;
    if (navigator?.clipboard?.writeText) {
      navigator.clipboard.writeText(referralLink);
      window?.Telegram?.WebApp?.showToast?.('Ссылка скопирована');
    } else {
      alert(`Ссылка: ${referralLink}`);
    }
  };

  const handleReferralWithdraw = async () => {
    if (referralBalanceValue < referral.min_withdraw) {
      window?.Telegram?.WebApp?.showAlert?.(`Минимальный вывод ${referral.min_withdraw} TON`);
      return;
    }
    try {
      const r = await apiFetch('/api/referral/claim', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ userId, amount: referralBalanceValue }),
      });
      const js = await r.json().catch(() => ({}));
      if (!r.ok || js?.ok === false) {
        alert(js?.detail || 'Не удалось вывести реферальный баланс');
        return;
      }
      window?.Telegram?.WebApp?.showAlert?.(`На баланс зачислено ${(js?.amount ?? referralBalanceValue).toFixed(2)} TON`);
      window.dispatchEvent(new CustomEvent('balance:refresh'));
      fetchProfile();
    } catch (e) {
      console.warn('referral withdraw error', e);
      alert('Ошибка соединения. Попробуйте позже.');
    }
  };

  return (
    <>
      <div className="profile-mobile-root">
        <section className="profile-hero-card">
          <div className="profile-hero-info">
            <div className="profile-hero-avatar">
              {avatarUrl
                ? <img src={avatarUrl} alt="" />
                : <span>{displayName.trim()[0]?.toUpperCase() || 'U'}</span>}
            </div>
            <div className="profile-hero-text">
              <p className="hint">Профиль</p>
              <h1>{displayName}</h1>
              <div className="profile-hero-tags">
                <span>Level 1</span>
              </div>
            </div>
          </div>
          <div className="profile-hero-chip">
            <span>Net</span>
            <strong className={netValue >= 0 ? 'good' : 'bad'}>
              {netValue >= 0 ? '+' : ''}{netValue.toFixed(2)} TON
            </strong>
          </div>
        </section>

        <section className="profile-stat-grid">
          <StatCard label="Сыграно" value={stats.played} />
          <StatCard label="Лучший x" value={Number(stats.best_mult || 0).toFixed(2)} />
          <StatCard label="TON" value={balanceTon} />
        </section>

        <section className="profile-wallet-panel">
          <div className="wallet-summary">
            <div>
              <span className="hint">Тонны</span>
              <strong>{balanceTon}</strong>
            </div>
          </div>
          <div className="wallet-buttons">
            <button className="wallet-btn primary" onClick={() => userId && setTopUpOpen(true)}>
              <i className="bi bi-plus-circle" /> Пополнить
            </button>
            <button className="wallet-btn ghost" onClick={() => userId && setWithdrawOpen(true)}>
              <i className="bi bi-arrow-down-up" /> Вывод
            </button>
          </div>
        </section>

        <section className="profile-ref-card">
          <div className="panel-header">
            <h3>Рефералы</h3>
            <span className="panel-counter">{referral.count} друзей</span>
          </div>
          <div className="ref-balance">
            <div>
              <span className="hint">Баланс</span>
              <strong>{referral.balance} TON</strong>
            </div>
            <div>
              <span className="hint">Премия</span>
              <strong>{Math.round((referral.percent ?? 0) * 100)}%</strong>
            </div>
          </div>
          <div className="ref-link">
            <span>{referralLink}</span>
          </div>
          <div className="ref-actions">
            <button className="wallet-btn ghost" onClick={handleCopyReferral}>
              <i className="bi bi-link-45deg" /> Скопировать
            </button>
            <button
              className="wallet-btn primary"
              onClick={handleReferralWithdraw}
              disabled={referralBalanceValue < referral.min_withdraw}
            >
              <i className="bi bi-cash-stack" /> Вывести
            </button>
          </div>
          <p className="ref-note">Вывод от {referral.min_withdraw} TON. Бонус 3% с поражений друзей.</p>
        </section>

        <section className="profile-history-panel">
          <div className="panel-header">
            <h3>Недавние раунды</h3>
            <span className="panel-counter">{recent.length} записи</span>
          </div>
          <div className="history-list">
            {recent.length === 0 ? (
              <span className="history-placeholder">Эта статистика появится после первых игр.</span>
            ) : (
              recent.map((row, idx) => <RecentRow key={idx} data={row} />)
            )}
          </div>
        </section>
      </div>

      <TopUpSheet
        open={topUpOpen}
        onClose={() => setTopUpOpen(false)}
        onPaid={() => { setTopUpOpen(false); fetchProfile(); }}
        userId={userId}
      />
      <WithdrawSheet
        open={withdrawOpen}
        onClose={() => setWithdrawOpen(false)}
        onDone={() => { setWithdrawOpen(false); fetchProfile(); }}
        userId={userId}
      />
    </>
  );
}

function StatCard({ label, value }) {
  return (
    <div className="stat-chip">
      <span className="hint">{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

function RecentRow({ data }) {
  const { label, value, positive } = data;
  return (
    <div className="recent-row">
      <div>
        <span>{label}</span>
        <p>{value}</p>
      </div>
      <i className={`bi ${positive ? 'bi-graph-up-arrow' : 'bi-graph-down-arrow'}`} />
    </div>
  );
}

function WithdrawSheet({ open, onClose, onDone, userId, feePercent = 3 }) {
  const [amount, setAmount] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!open) {
      setAmount('');
      setError('');
      setLoading(false);
    }
  }, [open]);

  const parsedAmount = Number(String(amount).replace(',', '.')) || 0;
  const feeValue = parsedAmount ? +(parsedAmount * feePercent / 100).toFixed(2) : 0;
  const totalValue = parsedAmount ? +(parsedAmount).toFixed(2) : 0;

  async function handleSubmit() {
    if (!parsedAmount || parsedAmount <= 0 || loading) return;
    try {
      setLoading(true);
      const r = await apiFetch('/api/withdraw', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ userId, amount: parsedAmount }),
      });
      const js = await r.json().catch(() => ({}));
      if (!r.ok || js?.ok === false) {
        setError(js?.detail || 'Не удалось создать заявку.');
        return;
      }
      onDone?.(js.withdrawId);
    } catch (e) {
      console.warn('withdraw error', e);
      setError('Ошибка соединения. Попробуй позже.');
    } finally {
      setLoading(false);
    }
  }

  if (!open) return null;

  return createPortal(
    <>
      <div className="sheet-backdrop" onClick={onClose} />
      <div className="sheet solid withdraw-sheet" role="dialog" aria-modal="true">
        <h3 className="sheet-title">Вывод средств</h3>

        <input
          className="amount-input center"
          inputMode="decimal"
          placeholder="Сумма в TON"
          value={amount}
          onChange={(e) => setAmount(e.target.value)}
        />

        <div className="withdraw-breakdown">
          <div>
            <span>К выдаче</span>
            <strong>{totalValue.toFixed(2)} TON</strong>
          </div>
        </div>

        <button
          className="withdraw-submit"
          disabled={loading || !parsedAmount}
          onClick={handleSubmit}
        >
          {loading ? 'Заявка…' : 'Вывести'}
        </button>

        {error && <div className="sheet-error">{error}</div>}
        <div className="sheet-note">
          Заявки на вывод обрабатываются до 10 минут.
        </div>
      </div>
    </>,
    document.body
  );
}

function buildPlaceholderRecent() {
  return [
    { label: 'x1.42 • 3 TON', value: '+1.26 TON', positive: true },
    { label: 'x2.10 • 2 TON', value: '+2.20 TON', positive: true },
    { label: 'x1.05 • 4 TON', value: '-4.00 TON', positive: false },
    { label: 'x3.60 • 1 TON', value: '+2.60 TON', positive: true },
  ];
}
