import { Link, NavLink, Outlet } from 'react-router';
import { BookOpen, Camera, House, Music, Play, Users } from 'lucide-react';

const NAV = [
  { to: '/', label: '首頁', icon: House },
  { to: '/player', label: '播放', icon: Play },
  { to: '/mvs', label: 'MV', icon: Music },
  { to: '/analytics', label: '紀錄', icon: BookOpen },
  { to: '/cast', label: '名冊', icon: Users },
  { to: '/street', label: '街拍', icon: Camera },
];

export function ViewerLayout() {
  return (
    <div className="flex h-full flex-col bg-ground">
      <header className="flex h-14 shrink-0 flex-row items-center justify-between gap-3 border-b border-carbon-deep/13 bg-ground px-4 sm:px-14">
        <Link to="/" className="flex min-w-0 flex-row items-center gap-3 whitespace-nowrap">
          <span className="truncate font-serif text-[17px] font-bold text-carbon-deep">
            <span className="sm:hidden">MV</span>
            <span className="max-sm:hidden">MV Face Recognition</span>
          </span>
          <span className="font-kai text-[12px] text-ink-muted max-sm:hidden">全民造星 IV</span>
        </Link>
        {/* Text nav on desktop; six labels do not fit a 320px phone, so phones show icons. */}
        <nav aria-label="主選單" className="flex shrink-0 flex-row items-center gap-1 sm:gap-5">
          {NAV.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === '/'}
              aria-label={item.label}
              title={item.label}
              className={({ isActive }) =>
                `relative flex h-14 flex-row items-center gap-2 whitespace-nowrap px-2 font-kai text-[13px] sm:px-1 ${
                  isActive
                    ? 'font-semibold text-carbon-deep'
                    : 'text-carbon-soft hover:text-carbon-deep'
                }`
              }
            >
              {({ isActive }) => (
                <>
                  <item.icon
                    size={18}
                    aria-hidden="true"
                    className={`hidden max-sm:block ${isActive ? 'text-stamp' : 'text-carbon-soft'}`}
                  />
                  <span className="max-sm:hidden">{item.label}</span>
                  {isActive ? (
                    <span
                      aria-hidden="true"
                      className="absolute inset-x-2 bottom-0 h-[2px] bg-stamp"
                    />
                  ) : null}
                </>
              )}
            </NavLink>
          ))}
        </nav>
      </header>

      <main className="flex min-h-0 flex-1 flex-col overflow-y-auto">
        <Outlet />
      </main>
    </div>
  );
}
