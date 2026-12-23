import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router';
import { Search, X } from 'lucide-react';
import { updateSearchParams, useContestants, useCoverage } from '@mv/shared';
import type { Contestant } from '@mv/shared';
import { portraitSrc } from '@mv/shared/lib/portrait';
import { withCoverage } from '@mv/shared/lib/roster';

interface ContestantQuickSearchProps {
  open: boolean;
  onClose: () => void;
}

/** Command-palette style search modal to jump straight to any contestant's `?dossier=<id>`. */
export function ContestantQuickSearch({ open, onClose }: ContestantQuickSearchProps) {
  const { data: contestants = [], isLoading, error } = useContestants();
  const { data: coverage } = useCoverage();
  const [searchParams, setSearchParams] = useSearchParams();
  const [query, setQuery] = useState('');
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLUListElement>(null);

  const roster = useMemo(
    () => withCoverage(contestants as Contestant[], coverage?.contestants),
    [contestants, coverage],
  );

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return roster;
    const qId = q.replace(/^#/, '');
    return roster.filter(
      (c) =>
        c.name.toLowerCase().includes(q) ||
        c.nickname.toLowerCase().includes(q) ||
        String(c.id).toLowerCase().includes(qId) ||
        String(c.id).padStart(2, '0').toLowerCase().includes(qId),
    );
  }, [roster, query]);

  const selectContestant = useCallback(
    (id: string) => {
      setSearchParams(updateSearchParams(searchParams, { dossier: String(id) }));
      onClose();
    },
    [searchParams, setSearchParams, onClose],
  );

  useEffect(() => {
    if (!open) return;
    setQuery('');
    setActiveIndex(0);
    const id = window.requestAnimationFrame(() => inputRef.current?.focus());
    return () => window.cancelAnimationFrame(id);
  }, [open]);

  useEffect(() => {
    setActiveIndex(0);
  }, [query]);

  useEffect(() => {
    if (!open) return;
    const activeEl = listRef.current?.querySelector<HTMLElement>(`[data-index="${activeIndex}"]`);
    activeEl?.scrollIntoView({ block: 'nearest' });
  }, [activeIndex, open]);

  if (!open) return null;

  const handleKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (e.key === 'Escape') {
      e.preventDefault();
      onClose();
      return;
    }
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (filtered.length === 0) return;
      setActiveIndex((prev) => (prev + 1) % filtered.length);
      return;
    }
    if (e.key === 'ArrowUp') {
      e.preventDefault();
      if (filtered.length === 0) return;
      setActiveIndex((prev) => (prev - 1 + filtered.length) % filtered.length);
      return;
    }
    if (e.key === 'Enter') {
      const target = filtered[activeIndex];
      if (target) {
        e.preventDefault();
        selectContestant(target.id);
      }
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-carbon-deep/45 px-4 pt-16 sm:pt-24"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="搜尋參賽者"
        onKeyDown={handleKeyDown}
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-[min(72vh,540px)] w-full max-w-lg flex-col overflow-hidden rounded-md border border-carbon-deep/20 bg-paper-light shadow-xl"
      >
        <div className="flex h-12 shrink-0 items-center gap-2 border-b border-carbon-deep/15 px-3">
          <Search size={16} aria-hidden="true" className="shrink-0 text-carbon-soft" />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="輸入編號、暱稱或姓名搜尋參賽者…"
            aria-label="輸入編號、暱稱或姓名搜尋參賽者"
            aria-autocomplete="list"
            className="min-w-0 flex-1 bg-transparent font-kai text-[14px] text-carbon-deep placeholder:text-ink-muted focus:outline-none"
          />
          <button
            type="button"
            onClick={onClose}
            aria-label="關閉搜尋"
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded text-carbon-soft hover:bg-tint hover:text-carbon-deep"
          >
            <X size={16} aria-hidden="true" />
          </button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto">
          {isLoading ? (
            <div className="px-4 py-12 text-center font-kai text-[13px] text-ink-muted">
              正在調閱參賽者名冊…
            </div>
          ) : error ? (
            <div className="px-4 py-12 text-center font-kai text-[13px] text-stamp">
              暫時讀不到參賽者名冊，請稍後重試。
            </div>
          ) : filtered.length === 0 ? (
            <div className="px-4 py-12 text-center">
              <div className="font-kai text-[14px] text-carbon-deep">找不到相符的參賽者</div>
              <div className="mt-1 font-kai text-[12px] text-ink-muted">
                試試看其他編號、暱稱或中文姓名。
              </div>
            </div>
          ) : (
            <ul
              ref={listRef}
              role="listbox"
              aria-label="搜尋結果"
              className="divide-y divide-carbon-deep/10"
            >
              {filtered.map((c, idx) => {
                const rawSrc = c.portrait_url ?? null;
                const thumbSrc = rawSrc ? portraitSrc(rawSrc, 64) : null;
                const isActive = idx === activeIndex;
                const paddedId = String(c.id).padStart(2, '0');
                const count = typeof c.detection_count === 'number' ? c.detection_count : null;

                return (
                  <li key={c.id} role="option" aria-selected={isActive} data-index={idx}>
                    <button
                      type="button"
                      onMouseEnter={() => setActiveIndex(idx)}
                      onClick={() => selectContestant(c.id)}
                      className={`flex w-full items-center gap-3 px-3 py-2 text-left transition-colors ${
                        isActive ? 'bg-tint' : 'bg-paper-light hover:bg-tint/60'
                      }`}
                    >
                      <div className="relative flex aspect-[3/4] w-9 shrink-0 items-center justify-center overflow-hidden rounded-sm border border-carbon-deep/15 bg-tint">
                        <span className="font-kai text-[12px] leading-none text-stamp">缺相</span>
                        {thumbSrc && rawSrc ? (
                          <img
                            src={thumbSrc}
                            alt={c.nickname || c.name}
                            loading="lazy"
                            decoding="async"
                            className="absolute inset-0 h-full w-full object-cover object-[50%_22%]"
                            onError={(e) => {
                              if (e.currentTarget.src.includes('/cdn-cgi/image/')) {
                                e.currentTarget.src = rawSrc;
                              } else {
                                e.currentTarget.style.visibility = 'hidden';
                              }
                            }}
                          />
                        ) : null}
                      </div>

                      <div className="min-w-0 flex-1">
                        <div className="flex items-baseline gap-2">
                          <span className="font-mono text-[12px] font-bold tabular-nums text-stamp">
                            #{paddedId}
                          </span>
                          <span className="truncate font-kai text-[14px] font-semibold text-carbon-deep">
                            {c.nickname}
                          </span>
                        </div>
                        <div className="truncate font-kai text-[12px] text-ink-muted">{c.name}</div>
                      </div>

                      <span className="shrink-0 rounded border border-carbon-deep/15 bg-ground px-2 py-0.5 font-mono text-[12px] tabular-nums text-carbon-soft">
                        {count !== null ? `${count} 次` : '—'}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>

        <div className="flex shrink-0 items-center justify-between border-t border-carbon-deep/15 bg-ground px-3 py-2 font-mono text-[12px] text-ink-muted">
          <span>↑↓ 選擇 · Enter 開啟檔案</span>
          <span>ESC 關閉</span>
        </div>
      </div>
    </div>
  );
}
