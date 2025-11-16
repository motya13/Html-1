import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import './TopBar.css';
import { apiFetch } from '../../apiFetch';
import TonWalletConnect from '../wallet/TonWalletConnect';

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

export default function TopBar() {
  const userId = useTelegramUserId();
  const [balance, setBalance] = useState('0.00');
  const [online, setOnline] = useState(0);
  const [sheetOpen, setSheetOpen] = useState(false);

  const svg = (
    <svg
      width="22"
      height="22"
      viewBox="0 0 56 56"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
    >
      <path
        d="M28 56C43.464 56 56 43.464 56 28C56 12.536 43.464 0 28 0C12.536 0 0 12.536 0 28C0 43.464 12.536 56 28 56Z"
        fill="#0088CC"
      ></path>
      <path
        fillRule="evenodd"
        clipRule="evenodd"
        d="M20.199 18.4844H35.9034C36.459 18.4844 37.0142 18.566 37.5944 18.8365C38.2899 19.1606 38.6587 19.6717 38.9171 20.0496C38.9372 20.079 38.956 20.1093 38.9734 20.1403C39.2772 20.6811 39.4338 21.265 39.4338 21.8931C39.4338 22.4899 39.2918 23.1401 38.9734 23.7068C38.9704 23.7122 38.9673 23.7176 38.9642 23.723L29.0424 40.7665C28.8236 41.1423 28.4209 41.3729 27.986 41.3714C27.5511 41.3698 27.15 41.1364 26.9339 40.759L17.1943 23.7518C17.1915 23.7473 17.1887 23.7426 17.1859 23.738C16.963 23.3707 16.6183 22.8027 16.558 22.0696C16.5026 21.3956 16.6541 20.7202 16.9928 20.1346C17.3315 19.5489 17.8414 19.0807 18.4547 18.7941C19.1123 18.4868 19.7787 18.4844 20.199 18.4844ZM26.7729 20.9192H20.199C19.7671 20.9192 19.6013 20.9458 19.4854 21C19.3251 21.0748 19.1905 21.1978 19.1005 21.3535C19.0105 21.5092 18.9698 21.6896 18.9846 21.8701C18.9931 21.9737 19.0353 22.0921 19.2842 22.5026C19.2894 22.5112 19.2945 22.5199 19.2995 22.5286L26.7729 35.5785V20.9192ZM29.2077 20.9192V35.643L36.8542 22.5079C36.9405 22.3511 36.999 22.1245 36.999 21.8931C36.999 21.7054 36.9601 21.5424 36.8731 21.3743C36.7818 21.2431 36.7262 21.1736 36.6797 21.126C36.6398 21.0853 36.6091 21.0635 36.5657 21.0433C36.3849 20.959 36.1999 20.9192 35.9034 20.9192H29.2077Z"
        fill="white"
      ></path>
    </svg>
  );

  const fetchBalance = useCallback(async () => {
    if (!userId) return;
    try {
      const r = await apiFetch(`/api/balance/${userId}`);
      const js = await r.json();
      setBalance((js?.ton_balance ?? 0).toFixed(2));
    } catch (e) {
      console.warn('balance error', e);
    }
  }, [userId]);

  const fetchOnline = useCallback(async () => {
    try {
      const r = await apiFetch('/api/online');
      const js = await r.json();
      setOnline(js?.online ?? 0);
    } catch (e) {
      console.warn('online error', e);
    }
  }, []);

  useEffect(() => {
    fetchBalance();
    fetchOnline();
    const id = setInterval(() => {
      fetchBalance();
      fetchOnline();
    }, 5000);
    return () => clearInterval(id);
  }, [fetchBalance, fetchOnline]);

  useEffect(() => {
    const handler = () => fetchBalance();
    window.addEventListener('balance:refresh', handler);
    return () => window.removeEventListener('balance:refresh', handler);
  }, [fetchBalance]);

  useEffect(() => {
    if (!userId) return;
    const searchParam = new URLSearchParams(window.location.search).get('startapp');
    const tgParam = window?.Telegram?.WebApp?.initDataUnsafe?.start_param;
    const referrer = searchParam || tgParam;
    if (!referrer) return;
    if (String(referrer) === String(userId)) return;
    const key = `referral_bound_${userId}`;
    if (localStorage.getItem(key) === referrer) return;
    (async () => {
      try {
        await apiFetch('/api/referral/bind', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ userId, referrerId: Number(referrer) }),
        });
      } catch (e) {
        console.warn('referral bind error', e);
      } finally {
        localStorage.setItem(key, referrer);
      }
    })();
  }, [userId]);

  return (
    <>
      <div className="topbar-wrapper">
        <div className="topbar">
          <div className="left">
            <i className="icon bi bi-person-fill" />
          </div>

          <div className="center">
            <span className="online-dot" />
            <span className="online-text">{online}</span>
          </div>

          <div className="right">
            <button className="topup-btn" onClick={() => setSheetOpen(true)}>
              <div className="ton-balance">
                {svg}
                <span className="balance-txt">{balance}</span>
              </div>
              <i className="plus bi bi-plus-circle-fill" />
            </button>
          </div>
        </div>
      </div>

      <TopUpSheet
        open={sheetOpen}
        onClose={() => setSheetOpen(false)}
        onPaid={() => {
          setSheetOpen(false);
          fetchBalance();
        }}
        userId={userId}
      />
    </>
  );
}
export function TopUpSheet({ open, onClose, onPaid, userId }) {
  const [amount, setAmount] = useState('');
  const [loading, setLoading] = useState(false);
  const [tab, setTab] = useState('wallet');
  const [invoiceId, setInvoiceId] = useState(null);
  const [invoiceStatus, setInvoiceStatus] = useState(null);
  const [invoiceError, setInvoiceError] = useState('');
  const invoicePollRef = useRef(null);

  useEffect(() => {
    function onEsc(e) {
      if (e.key === 'Escape') onClose();
    }
    if (open) document.addEventListener('keydown', onEsc);
    return () => document.removeEventListener('keydown', onEsc);
  }, [open, onClose]);

  useEffect(() => {
    if (!open) {
      setAmount('');
      setLoading(false);
      setTab('wallet');
      setInvoiceId(null);
      setInvoiceStatus(null);
      setInvoiceError('');
      if (invoicePollRef.current) {
        clearInterval(invoicePollRef.current);
        invoicePollRef.current = null;
      }
    }
  }, [open]);

  useEffect(() => {
    if (tab !== 'crypto') {
      setInvoiceId(null);
      setInvoiceStatus(null);
      setInvoiceError('');
      if (invoicePollRef.current) {
        clearInterval(invoicePollRef.current);
        invoicePollRef.current = null;
      }
    }
  }, [tab]);

  const checkInvoice = useCallback(async (id) => {
    if (!id) return;
    try {
      const r = await apiFetch(`/api/invoice/${id}`);
      const js = await r.json();
      if (js?.status) setInvoiceStatus(js.status);
      if (js?.status === 'paid') {
        window.dispatchEvent(new CustomEvent('balance:refresh'));
        setInvoiceId(null);
        setInvoiceError('');
        onPaid?.();
        if (invoicePollRef.current) {
          clearInterval(invoicePollRef.current);
          invoicePollRef.current = null;
        }
      }
    } catch (e) {
      setInvoiceError('Не удалось проверить счёт');
    }
  }, [onPaid]);

  useEffect(() => {
    if (!open || tab !== 'crypto' || !invoiceId) return;
    checkInvoice(invoiceId);
    const interval = setInterval(() => checkInvoice(invoiceId), 4000);
    invoicePollRef.current = interval;
    return () => {
      clearInterval(interval);
      if (invoicePollRef.current === interval) {
        invoicePollRef.current = null;
      }
    };
  }, [invoiceId, tab, open, checkInvoice]);

  async function handlePay(currency) {
    const num = Number(amount);
    if (!num || num <= 0 || loading) return;

    try {
      setLoading(true);
      const r = await apiFetch('/api/invoice', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ userId, amount: num, currency }),
      });
      const js = await r.json();
      if (js?.paymentUrl) {
        window.open(js.paymentUrl, '_blank');
        setInvoiceId(js.invoiceId);
        setInvoiceStatus('pending');
        setInvoiceError('');
      }
    } catch (e) {
      console.error('invoice error', e);
    } finally {
      setLoading(false);
    }
  }

  if (!open) return null;

  return createPortal(
    <>
      <div className="sheet-backdrop" onClick={onClose} />

      <div className="sheet solid" role="dialog" aria-modal="true">
        <h3 className="sheet-title">Пополнение счёта</h3>

        <div className="tabs">
          <button
            className={`tab ${tab === 'wallet' ? 'active' : ''}`}
            onClick={() => setTab('wallet')}
          >
            TON Wallet
          </button>
          <button
            className={`tab ${tab === 'crypto' ? 'active' : ''}`}
            onClick={() => setTab('crypto')}
          >
            Crypto Bot
          </button>
        </div>

        {tab === 'wallet' ? (
          <TonWalletConnect
            userId={userId}
            onPaid={() => {
              onPaid?.();
            }}
          />
        ) : (
          <>
            <input
              className="amount-input center"
              inputMode="decimal"
              placeholder="Сумма"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
              required
            />

            <div className="currency-select three">
              {['TON', 'USDT'].map((cur) => (
                <button
                  key={cur}
                  className="cur-btn big"
                  disabled={loading}
                  onClick={() => handlePay(cur)}
                >
                  {loading ? '...' : cur}
                </button>
              ))}
            </div>
            {invoiceId && (
              <div className="invoice-status">
                <span>
                  {invoiceStatus === 'paid'
                    ? 'Оплата зачислена'
                    : 'Ожидаем подтверждение оплаты...'}
                </span>
                <button type="button" onClick={() => checkInvoice(invoiceId)}>
                  Проверить
                </button>
              </div>
            )}
            {invoiceError && <div className="sheet-error">{invoiceError}</div>}
          </>
        )}
      </div>
    </>,
    document.body
  );
}
