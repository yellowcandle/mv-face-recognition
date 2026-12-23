import { useEffect, useState } from 'react';
import { Link, NavLink, Outlet } from 'react-router';
import { BookOpen, House, Play, Search, Users } from 'lucide-react';
import { ContestantDossier } from '../components/ContestantDossier';
import { ContestantQuickSearch } from '../components/ContestantQuickSearch';

const DESKTOP_NAV = [
  { to: '/', label: '首頁' },
  { to: '/player', label: '播放' },
  { to: '/cast', label: '名冊' },
  { to: '/analytics', label: '紀錄' },
  { to: '/street', label: '街拍專題' },
];

const MOBILE_TABS = [
  { to: '/', label: '首頁', icon: House },
  { to: '/player', label: '播放', icon: Play },
  { to: '/cast', label: '名冊', icon: Users },
  { to: '/analytics', label: '紀錄', icon: BookOpen },
];

function isEditableTarget(el: Element | null): boolean {
  if (!el) return false;
  const tag = el.tagName;
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
  return el instanceof HTMLElement && el.isContentEditable;
}

export function ViewerLayout() {
  const [searchOpen, setSearchOpen] = useState(false);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setSearchOpen((prev) => !prev);
        return;
      }
      if (
        e.key === '/' &&
        !e.metaKey &&
        !e.ctrlKey &&
        !e.altKey &&
        !isEditableTarget(document.activeElement)
      ) {
        e.preventDefault();
        setSearchOpen((prev) => !prev);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  return (
    <div className="flex h-full flex-col bg-ground">
      <header className="flex h-16 shrink-0 flex-row items-center justify-between gap-3 border-b border-carbon-deep/15 bg-ground px-4 sm:px-14">
        <Link to="/" className="flex min-w-0 flex-row items-center gap-3 whitespace-nowrap">
          <span className="font-serif text-[20px] font-black text-carbon-deep">造星畫報</span>
          <span aria-hidden="true" className="h-4 w-px bg-carbon-deep/20 max-sm:hidden" />
          <span className="font-mono text-[12px] text-ink-muted max-sm:hidden">
            MV FACE INDEX · 全民造星 IV
          </span>
        </Link>

        <nav aria-label="主選單" className="hidden shrink-0 items-center gap-7 sm:flex">
          {DESKTOP_NAV.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === '/'}
              className={({ isActive }) =>
                `relative flex h-16 items-center whitespace-nowrap font-kai text-[14px] ${
                  isActive
                    ? 'font-bold text-carbon-deep'
                    : 'text-carbon-soft hover:text-carbon-deep'
                }`
              }
            >
              {({ isActive }) => (
                <>
                  <span>{item.label}</span>
                  {isActive ? (
                    <span
                      aria-hidden="true"
                      className="absolute inset-x-0 bottom-0 h-[2px] bg-stamp"
                    />
                  ) : null}
                </>
              )}
            </NavLink>
          ))}
        </nav>

        <div className="flex shrink-0 items-center gap-2">
          <button
            type="button"
            onClick={() => setSearchOpen(true)}
            className="hidden h-9 w-[240px] items-center justify-between gap-2 rounded border border-carbon-deep/15 bg-paper-light px-3 text-left font-kai text-[13px] text-ink-muted hover:border-carbon-deep/35 sm:flex"
          >
            <span className="flex min-w-0 items-center gap-2 truncate">
              <Search size={15} aria-hidden="true" className="shrink-0 text-carbon-soft" />
              <span className="truncate">搜尋 96 位參賽者...</span>
            </span>
            <kbd className="shrink-0 rounded border border-carbon-deep/15 bg-ground px-1.5 py-0.5 font-mono text-[12px] leading-none text-ink-muted">
              ⌘K
            </kbd>
          </button>

          <NavLink
            to="/street"
            className={({ isActive }) =>
              `hidden h-8 items-center rounded border px-2.5 font-kai text-[12px] max-sm:flex ${
                isActive
                  ? 'border-stamp bg-stamp font-bold text-paper-light'
                  : 'border-carbon-deep/20 bg-paper-light text-carbon-deep'
              }`
            }
          >
            街拍
          </NavLink>

          <button
            type="button"
            onClick={() => setSearchOpen(true)}
            aria-label="搜尋參賽者"
            className="hidden h-11 w-11 items-center justify-center text-carbon-deep max-sm:flex"
          >
            <Search size={18} aria-hidden="true" />
          </button>
        </div>
      </header>

      <main className="flex min-h-0 flex-1 flex-col overflow-y-auto">
        <Outlet />
      </main>

      <nav
        aria-label="行動版導覽"
        className="flex h-16 shrink-0 flex-row items-center border-t border-carbon-deep/15 bg-ground sm:hidden"
      >
        {MOBILE_TABS.map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.to === '/'}
            className={({ isActive }) =>
              `flex h-full flex-1 flex-col items-center justify-center gap-1 ${
                isActive ? 'font-bold text-stamp' : 'text-carbon-soft'
              }`
            }
          >
            <item.icon size={18} aria-hidden="true" />
            <span className="font-kai text-[12px] leading-none">{item.label}</span>
          </NavLink>
        ))}
      </nav>

      <ContestantQuickSearch open={searchOpen} onClose={() => setSearchOpen(false)} />
      <ContestantDossier />
    </div>
  );
}
