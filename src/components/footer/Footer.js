import './Footer.css';
import { NavLink, useLocation } from 'react-router-dom';

const TABS = [
  { path: '/case', icon: 'bi bi-gift-fill', label: 'Кейсы', disabled: true },
  { path: '/crash', icon: 'bi bi-rocket-takeoff-fill', label: 'Краш' },
  { path: '/profile', icon: 'bi bi-person-circle', label: 'Профиль' },
];

function FooterBar() {
  const location = useLocation();

  let activeIndex = TABS.findIndex(tab =>
    location.pathname === '/'
      ? tab.path === '/crash'
      : location.pathname.startsWith(tab.path)
  );
  if (activeIndex === -1) activeIndex = 1;

  return (
    <div className="footer-main-div">
      <nav className="footer-pre-main-div">
        <div
          className="footer-nav-highlight"
          style={{ transform: `translateX(${activeIndex * 100}%)` }}
        />

        {TABS.map((tab, index) => {
          const isActive = index === activeIndex;

          if (tab.disabled) {
            return (
              <div
                key={tab.path}
                className={
                  'footer-nav-item disabled' + (isActive ? ' active' : '')
                }
                aria-disabled="true"
              >
                <i className={tab.icon} />
                <span className="footer-nav-label">{tab.label}</span>
              </div>
            );
          }

          // Обычные рабочие табы
          return (
            <NavLink
              key={tab.path}
              to={tab.path}
              className={({ isActive: linkActive }) =>
                'footer-nav-item' +
                ((linkActive || isActive) ? ' active' : '')
              }
            >
              <i className={tab.icon} />
              <span className="footer-nav-label">{tab.label}</span>
            </NavLink>
          );
        })}
      </nav>
    </div>
  );
}

export default FooterBar;
