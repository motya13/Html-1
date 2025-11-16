import React, { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import './BetSheet.css';
import { apiFetch } from '../../apiFetch';

const MIN_BET = 0.1;
const emitBalanceRefresh = () => window.dispatchEvent(new CustomEvent('balance:refresh'));

export default function BetSheet({ userId, open, onClose, onPlaced }) {
  const [amount, setAmount] = useState(localStorage.getItem('bet_amount') || '');
  const [autoEnabled, setAutoEnabled] = useState(localStorage.getItem('bet_auto_on') === '1');
  const [autoX, setAutoX] = useState(localStorage.getItem('bet_auto_x') || '1.50');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!open) return;
    const onEsc = (e) => e.key === 'Escape' && onClose?.();
    document.addEventListener('keydown', onEsc);
    return () => document.removeEventListener('keydown', onEsc);
  }, [open, onClose]);

  useEffect(() => {
    if (!open) {
      setLoading(false);
      setError('');
    }
  }, [open]);

  if (!open) return null;

  function applyPreset(v) {
    const cur = parseFloat(amount || '0') || 0;
    if (v === 'x2') setAmount((cur * 2 || 1).toString());
    else if (v === 'max') setAmount(localStorage.getItem('last_balance') || '100');
    else setAmount(String(v));
  }

  async function handlePlace() {
    const num = Number(String(amount).replace(',', '.'));
    if (!num || num <= 0 || loading) return;
    if (num < MIN_BET) {
      setError(`Минимальная ставка ${MIN_BET} TON`);
      return;
    }
    setError('');

    const tgUser = window?.Telegram?.WebApp?.initDataUnsafe?.user;
    const first_name = tgUser?.first_name || '';
    const last_name  = tgUser?.last_name || '';
    const photo_url  = tgUser?.photo_url || null;

    const auto = autoEnabled ? Math.max(1.01, Number(String(autoX).replace(',', '.')) || 0) : null;

    try {
      setLoading(true);
      const r = await apiFetch('/api/bet', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          userId,
          amount: num,
          first_name,
          last_name,
          photo_url,
          auto_cashout: auto, // новый параметр
        }),
      });
      const js = await r.json().catch(() => ({}));
      if (!r.ok || js?.ok === false) {
        const msg =
          js?.detail ||
          js?.error ||
          (r.status === 409 ? 'У вас уже есть активная ставка' : 'Не удалось поставить ставку');
        setError(msg);
        return;
      }

      localStorage.setItem('bet_amount', String(num));
      localStorage.setItem('bet_auto_on', autoEnabled ? '1' : '0');
      if (auto) localStorage.setItem('bet_auto_x', String(auto.toFixed(2)));

      onPlaced?.(num, !!js?.queued);
      emitBalanceRefresh();
      onClose?.();
    } catch (e) {
      console.warn('bet request failed', e);
      setError('Ошибка соединения. Попробуй ещё раз.');
    } finally {
      setLoading(false);
    }
  }

  return createPortal(
    <>
      <div className="sheet-backdrop" onClick={onClose} />

      <div className="sheet solid bet-sheet" role="dialog" aria-modal="true">
        <h3 className="sheet-title">Сделать ставку</h3>

        <div className="amount-wrap">
          <input
            className="amount-input center"
            inputMode="decimal"
            placeholder="Сумма в TON"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
          />
          <div className="chips">
            <button onClick={() => applyPreset(1)}>1</button>
            <button onClick={() => applyPreset(5)}>5</button>
            <button onClick={() => applyPreset(10)}>10</button>
            <button onClick={() => applyPreset('x2')}>×2</button>
            <button onClick={() => applyPreset('max')}>MAX</button>
          </div>
        </div>

        <div className="auto-row">
          <button
            className={'auto-toggle ' + (autoEnabled ? 'on' : '')}
            onClick={() => setAutoEnabled(v => !v)}
            type="button"
          >
            <span className="knob" />
          </button>
          <span className="auto-label">Автовывод при</span>
          <input
            className="auto-x"
            inputMode="decimal"
            placeholder="1.50"
            value={autoX}
            onChange={(e) => setAutoX(e.target.value)}
            disabled={!autoEnabled}
          />
          <span className="auto-suffix">x</span>
        </div>

        <button
          className="btn-place"
          disabled={loading}
          onClick={handlePlace}
        >
          {loading ? 'Ставка…' : 'Поставить'}
        </button>

        {error && <div className="bet-error">{error}</div>}

        <div className="bet-note">
          Минимальная ставка {MIN_BET} TON. Ставку можно делать в любой момент — если раунд идёт, она поставится в следующий.
        </div>
      </div>
    </>,
    document.body
  );
}
