import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { TonConnectUI } from "@tonconnect/ui";
import { apiFetch } from "../../apiFetch";

export default function TonWalletConnect({ userId, onPaid }) {
  const uiRef = useRef(null);
  const [connected, setConnected] = useState(false);
  const [account, setAccount] = useState(null);
  const [amount, setAmount] = useState("");
  const [loading, setLoading] = useState(false);
  const [walletInfo, setWalletInfo] = useState(null);
  const [balanceTon, setBalanceTon] = useState("0.00");
  const minAmount = 0.5;
  const manifestUrl = useMemo(
    () => `${window.location.origin}/tonconnect-manifest.json`,
    []
  );

  const refreshProfile = useCallback(async () => {
    if (!userId) return;
    try {
      const resp = await apiFetch(`/api/me?userId=${userId}`);
      if (!resp.ok) return;
      const data = await resp.json();
      const ton = (data?.balances?.ton ?? 0).toFixed(2);
      setBalanceTon(ton);
      if (data?.wallet?.address) {
        setWalletInfo({
          address: data.wallet.address,
          app: data.wallet.app,
        });
      }
    } catch (e) {
      console.warn("wallet prefetch error", e);
    }
  }, [userId]);

  useEffect(() => {
    refreshProfile();
  }, [refreshProfile]);

  useEffect(() => {
    const handler = () => refreshProfile();
    window.addEventListener("balance:refresh", handler);
    return () => window.removeEventListener("balance:refresh", handler);
  }, [refreshProfile]);

  useEffect(() => {
    if (!manifestUrl) return;
    const ui = new TonConnectUI({
      manifestUrl,
    });
    uiRef.current = ui;

    const unsubscribe = ui.onStatusChange(async (wallet) => {
      if (wallet?.account) {
        setConnected(true);
        setAccount(wallet.account);
        setWalletInfo((prev) => ({
          address: wallet.account.address,
          app: wallet.device?.appName || wallet.device?.platform,
        }));
        refreshProfile();
        try {
          await apiFetch("/api/tonconnect/bind", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              userId,
              address: wallet.account.address,
              walletName: wallet.device?.appName || wallet.device?.platform,
            }),
          });
        } catch (e) {
          console.warn("ton wallet bind failed", e);
        }
      } else {
        setConnected(false);
        setAccount(null);
      }
    });

    return () => {
      unsubscribe?.();
      uiRef.current = null;
    };
  }, [userId, refreshProfile, manifestUrl]);

  async function handleDeposit(e) {
    e?.preventDefault?.();
    const parsed = Number(amount);
    if (!connected || !account) {
      window?.Telegram?.WebApp?.showAlert?.("Сначала привяжи кошелёк");
      return;
    }
    if (!parsed || parsed < minAmount) {
      window?.Telegram?.WebApp?.showAlert?.(`Минимум ${minAmount} TON`);
      return;
    }
    if (!uiRef.current) {
      alert("TON Connect недоступен");
      return;
    }
    try {
      setLoading(true);
      const resp = await apiFetch("/api/tonconnect/deposit", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ userId, amount: parsed }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        throw new Error(data?.detail || "Не удалось создать депозит");
      }
      await uiRef.current.sendTransaction({
        validUntil: data.validUntil,
        messages: [
          {
            address: data.address,
            amount: String(data.amountNano),
          },
        ],
      });
      window?.Telegram?.WebApp?.showAlert?.(
        "Запрос отправлен в кошелёк. Баланс пополнится после подтверждения сети."
      );
      setAmount("");
      onPaid?.();
      refreshProfile();
    } catch (err) {
      console.warn("ton deposit error", err);
      alert(err.message || "Ошибка при отправке транзакции");
    } finally {
      setLoading(false);
    }
  }

  const handleConnectClick = () => {
    uiRef.current?.openModal();
  };

  const handleDisconnect = async () => {
    try {
      await uiRef.current?.disconnect();
    } catch (err) {
      console.warn("disconnect error", err);
    } finally {
      setConnected(false);
      setAccount(null);
      setWalletInfo(null);
    }
  };

  return (
    <div className="tonwallet-connect">
      <div className="wallet-connect-actions">
        {!connected ? (
          <button className="cur-btn outline" onClick={handleConnectClick}>
            Подключить кошелёк
          </button>
        ) : (
          <button className="cur-btn outline ghost" onClick={handleDisconnect}>
            Отвязать
          </button>
        )}
      </div>

      {walletInfo?.address && (
        <div className="wallet-summary">
          <div className="wallet-summary-row">
            <p>
              Привязан:{" "}
              <strong>
                {walletInfo.address.slice(0, 10)}...
                {walletInfo.address.slice(-6)}
              </strong>
            </p>
            <span className="wallet-balance-chip">{balanceTon} TON</span>
          </div>
          {walletInfo?.app && <span className="wallet-app">{walletInfo.app}</span>}
        </div>
      )}

      {connected && (
        <form className="wallet-form" onSubmit={handleDeposit}>
          <input
            className="amount-input center"
            inputMode="decimal"
            placeholder="Сумма TON"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
          />
          <button
            type="submit"
            className="cur-btn big"
            disabled={loading}
          >
            {loading ? "Отправка..." : "Пополнить"}
          </button>
          <p className="sheet-note">
            Минимум {minAmount} TON. Средства зачислятся после подтверждения
            сети.
          </p>
        </form>
      )}

      {!connected && (
        <p className="wallet-hint">
          Нажми кнопку выше, чтобы подключить Tonkeeper, Wallet или любой другой
          TON-кошелёк.
        </p>
      )}
    </div>
  );
}
