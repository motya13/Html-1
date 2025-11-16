import './App.css';

import { useEffect, useMemo, useState } from 'react';
import { Routes, Route, useLocation } from 'react-router-dom';
import { AnimatePresence, motion } from 'framer-motion';

import FooterBar from './components/footer/Footer';
import TopBar from './components/topbar/TopBar';

import CrashPage from './pages/crash/Crash';
import CasePage from './pages/case/Case';
import ProfilePage from './pages/profile/Profile';

function App() {
  const location = useLocation();
  const initialReady = useMemo(
    () => Boolean(window?.Telegram?.WebApp?.initDataUnsafe?.user),
    []
  );
  const [telegramReady, setTelegramReady] = useState(initialReady);
  const [tgChecked, setTgChecked] = useState(initialReady);
  const [booting, setBooting] = useState(true);
  const botUsername = window?.Telegram?.WebApp?.bot?.username;

  useEffect(() => {
    const tg = window?.Telegram?.WebApp;
    const tryReady = () => {
      if (tg?.initDataUnsafe?.user) {
        tg.ready?.();
        tg.expand?.();
        setTelegramReady(true);
        setTgChecked(true);
        return true;
      }
      return false;
    };

    if (tryReady()) return;
    let attempts = 0;
    const id = setInterval(() => {
      attempts += 1;
      if (tryReady()) {
        clearInterval(id);
      } else if (attempts > 20) {
        setTgChecked(true);
        clearInterval(id);
      }
    }, 250);
    return () => clearInterval(id);
  }, []);

  useEffect(() => {
    const timer = setTimeout(() => setBooting(false), 900);
    return () => clearTimeout(timer);
  }, []);

  const LoadingScreen = () => (
    <div className="app-loading-screen">
      <div className="loading-logo">GR</div>
      <div className="loading-text">
        Gifts Rocket
        <span>Загружаем космический ангар…</span>
      </div>
      <div className="loading-meter">
        <span />
      </div>
    </div>
  );

  if (!telegramReady) {
    return (
      <div className="tg-locked-screen">
        <div className="tg-locked-card">
          <div className="tg-lock-icon">🚀</div>
          <h2>Открой через Telegram</h2>
          <p>
            Эта игра запускается только внутри мини-приложения Telegram. Открой {botUsername ? `@${botUsername}` : 'нашего бота'} и нажми Play.
          </p>
          {!tgChecked && <div className="tg-lock-spinner" />}
        </div>
      </div>
    );
  }

  if (booting) {
    return <LoadingScreen />;
  }

  return (
    <div className="App">
      <TopBar />

      <AnimatePresence mode="wait">
        <motion.div
          key={location.pathname}
          className="page-wrapper"
          initial={{ opacity: 0, y: 20, scale: 0.98 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          exit={{ opacity: 0, y: -15, scale: 0.98 }}
          transition={{ duration: 0.25, ease: 'easeOut' }}
        >
          <Routes location={location}>
            <Route path="/crash" element={<CrashPage />} />
            <Route path="/case" element={<CasePage />} />
            <Route path="/profile" element={<ProfilePage />} />

            <Route path="/" element={<CrashPage />} />
            <Route path="*" element={<CrashPage />} />
          </Routes>
        </motion.div>
      </AnimatePresence>

      <FooterBar />
    </div>
  );
}

export default App;
