import { Outlet, NavLink, useLocation } from 'react-router';
import { useState, useEffect, Suspense } from 'react';
import {
  BookOpen,
  Cpu,
  Inbox,
  LayoutDashboard,
  Menu,
  Play,
  ScanFace,
  Tag,
  Users,
  Wrench,
} from 'lucide-react';
import { useFlaggedFaces } from '@mv/shared';
import { isEdgeStatus, useSystemStatus } from '../useIsEdge';

const sections = [
  {
    group: '核對',
    items: [
      { to: '/', label: '儀表', icon: LayoutDashboard },
      { to: '/flagging', label: '待核', icon: Inbox },
      { to: '/labelling', label: '標註', icon: Tag },
    ],
  },
  {
    group: '資料',
    items: [
      { to: '/contestants', label: '參賽者', icon: Users },
      { to: '/player', label: '播放', icon: Play },
      { to: '/analytics', label: '紀錄', icon: BookOpen },
    ],
  },
  {
    group: '生產',
    items: [
      { to: '/processing', label: '處理', icon: Cpu },
      { to: '/embedding-workbench', label: '向量', icon: ScanFace },
      { to: '/admin', label: '管理', icon: Wrench },
    ],
  },
];

type Status = 'online' | 'offline' | 'checking';
type ApiMode = 'local' | 'edge' | null;

export function AdminLayout() {
  const statusQuery = useSystemStatus();
  const status: Status = statusQuery.isPending
    ? 'checking'
    : statusQuery.isError
      ? 'offline'
      : 'online';
  const mode: ApiMode = statusQuery.data
    ? isEdgeStatus(statusQuery.data)
      ? 'edge'
      : 'local'
    : null;
  const { data: flagged = [] } = useFlaggedFaces();
  const pending = flagged.filter((f) => f.status === 'pending').length;
  // Below lg the sidebar collapses into a disclosure under the top bar; a route change closes it.
  const [menuOpen, setMenuOpen] = useState(false);
  const { pathname } = useLocation();
  useEffect(() => setMenuOpen(false), [pathname]);

  const modePill =
    status === 'offline'
      ? {
          dot: 'bg-stamp',
          label: 'API 離線',
          style: 'border-stamp/50 bg-ground text-stamp',
          title: '無法連線至 API，請確認本機服務或網路狀態',
        }
      : status === 'checking'
        ? {
            dot: 'animate-pulse bg-ink-muted',
            label: '檢查連線…',
            style: 'border-carbon-deep/15 bg-ground text-ink-muted',
            title: '正在確認後端執行模式',
          }
        : mode === 'edge'
          ? {
              dot: 'bg-carbon-deep',
              label: '雲端 KV · 唯讀重建',
              style: 'border-carbon-deep/20 bg-ground text-carbon',
              title: `${window.location.host} · 旗標、標註與 HF 工作寫入 KV；本機檔案重建需切換至本機 API`,
            }
          : {
              dot: 'bg-carbon-deep',
              label: '本機 API · 完整讀寫',
              style: 'border-carbon-deep/33 bg-paper-light text-carbon-deep',
              title: '127.0.0.1:8000 · 可讀寫本機輸出與重建向量快取',
            };

  return (
    <div className="flex h-full flex-col bg-ground lg:flex-row">
      <nav
        aria-label="後台選單"
        className="flex shrink-0 flex-col border-b border-carbon-deep/13 bg-tint px-3 py-2 lg:w-60 lg:gap-5 lg:border-b-0 lg:border-r lg:pb-4 lg:pt-6"
      >
        <div className="flex flex-col gap-2 px-2.5">
          <div className="flex flex-row items-center justify-between gap-3 lg:items-start">
            <div className="flex min-w-0 flex-col gap-0.5">
              <span className="truncate font-serif text-[17px] font-black leading-tight text-carbon-deep">
                MV Face Recognition
              </span>
              <span className="font-mono text-[12px] leading-tight text-ink-muted">
                後台 · 存根
              </span>
            </div>
            <button
              type="button"
              aria-expanded={menuOpen}
              aria-controls="admin-menu"
              onClick={() => setMenuOpen((v) => !v)}
              className="flex h-11 shrink-0 flex-row items-center gap-2 rounded-md px-3 font-kai text-[14px] text-carbon hover:bg-ground/60 lg:hidden"
            >
              <Menu size={16} aria-hidden="true" className="text-carbon-soft" />
              選單
              {pending > 0 ? (
                <span className="font-mono text-[12px] tabular-nums text-stamp">{pending}</span>
              ) : null}
            </button>
          </div>
          <div
            title={modePill.title}
            className={`inline-flex w-fit max-w-full flex-row items-center gap-1.5 rounded border px-2 py-1 font-kai text-[12px] font-semibold leading-none ${modePill.style}`}
          >
            <span className={`h-2 w-2 shrink-0 rounded-full ${modePill.dot}`} />
            <span className="truncate">{modePill.label}</span>
          </div>
        </div>

        <div
          id="admin-menu"
          className={`min-h-0 flex-1 flex-col gap-6 overflow-y-auto max-lg:max-h-[70dvh] max-lg:pb-2 max-lg:pt-4 lg:flex ${
            menuOpen ? 'flex' : 'hidden'
          }`}
        >
          {sections.map((section, sectionIndex) => (
            <div
              key={section.group}
              className={`flex flex-col gap-0.5 ${
                sectionIndex > 0 ? 'border-t border-carbon-deep/13 pt-4' : ''
              }`}
            >
              <div className="px-2.5 pb-1.5 font-kai text-[12px] leading-tight text-ink-muted">
                {section.group}
              </div>
              {section.items.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.to === '/'}
                  className={({ isActive }) =>
                    `relative flex h-11 shrink-0 flex-row items-center gap-2.5 rounded-md px-2.5 font-kai text-[14px] lg:h-9 ${
                      isActive
                        ? 'font-semibold text-carbon-deep'
                        : 'text-carbon-soft hover:text-carbon-deep'
                    }`
                  }
                >
                  {({ isActive }) => (
                    <>
                      <item.icon
                        size={16}
                        aria-hidden="true"
                        className={isActive ? 'text-stamp' : 'text-carbon-soft'}
                      />
                      <span className="flex-1">{item.label}</span>
                      {item.to === '/flagging' && pending > 0 ? (
                        <span className="font-mono text-[12px] font-normal tabular-nums text-stamp">
                          {pending}
                        </span>
                      ) : null}
                      {isActive ? (
                        <span
                          aria-hidden="true"
                          className="absolute bottom-1.5 left-0 top-1.5 w-[2px] bg-stamp"
                        />
                      ) : null}
                    </>
                  )}
                </NavLink>
              ))}
            </div>
          ))}
        </div>

        <div
          className={`flex flex-row items-center gap-2 border-t border-carbon-deep/13 px-2.5 pt-3 ${
            menuOpen ? 'max-lg:pb-2' : 'max-lg:hidden'
          }`}
        >
          <span
            className={`h-2 w-2 shrink-0 rounded-full ${
              status === 'online'
                ? 'bg-carbon'
                : status === 'offline'
                  ? 'bg-stamp'
                  : 'animate-pulse bg-ink-muted'
            }`}
          />
          <div className="flex min-w-0 flex-col gap-0.5">
            <span className="font-kai text-[12px] text-carbon">
              {status === 'online'
                ? mode === 'edge'
                  ? '雲端 API 連線中'
                  : '本機 API 連線中'
                : status === 'offline'
                  ? 'API 離線'
                  : '檢查連線中'}
            </span>
            <span className="truncate font-mono text-[12px] text-ink-muted">
              {mode === 'edge' ? window.location.host : mode === 'local' ? '127.0.0.1:8000' : '—'}
            </span>
          </div>
        </div>
      </nav>

      <main className="flex min-w-0 flex-1 flex-col overflow-y-auto">
        <Suspense fallback={<div className="p-6 font-kai text-[13px] text-ink-muted">載入中…</div>}>
          <Outlet />
        </Suspense>
      </main>
    </div>
  );
}
