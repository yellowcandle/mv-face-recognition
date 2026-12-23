import { useId, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router';
import { Search } from 'lucide-react';
import {
  Masthead,
  Stamp,
  bandFor,
  updateSearchParams,
  useContestants,
  useCoverage,
} from '@mv/shared';
import type { Contestant } from '@mv/shared';
import { QUALITY_WORD } from '@mv/shared/lib/pipeline';
import { portraitSrc } from '@mv/shared/lib/portrait';
import { withCoverage } from '@mv/shared/lib/roster';

type FilterKey = 'all' | 'seen' | 'regular' | 'thin';
type SortKey = 'appearances' | 'score' | 'id';

function compareIdAsc(a: Contestant, b: Contestant): number {
  return String(a.id).localeCompare(String(b.id), 'en', { numeric: true });
}

/**
 * 名冊 — editorial 3:4 portrait directory. Clicking any frame opens the global
 * Contestant Dossier drawer (`?dossier=<id>`).
 */
export function Cast() {
  const { data: rawContestants = [], isLoading, error } = useContestants();
  const { data: coverage } = useCoverage();
  const [searchParams, setSearchParams] = useSearchParams();

  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState<FilterKey>('all');
  const [sort, setSort] = useState<SortKey>('appearances');
  const searchId = useId();
  const sortId = useId();

  const all = useMemo(
    () => withCoverage(rawContestants as Contestant[], coverage?.contestants),
    [rawContestants, coverage],
  );

  // Count portraits, not reference sets: historical thumbnails can fill in for missing IG photos.
  const withPhoto = useMemo(
    () => all.filter((c) => c.portrait_url || c.reference_count > 0).length,
    [all],
  );
  const withAppearances = useMemo(() => all.filter((c) => c.detection_count > 0).length, [all]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase().replace(/^#/, '');

    const list = all.filter((c) => {
      if (filter === 'seen' && c.detection_count <= 0) return false;
      if (filter === 'regular' && c.detection_count < 100) return false;
      if (filter === 'thin' && c.quality === 'good' && c.portrait_url) return false;

      if (!q) return true;
      return (
        c.name.toLowerCase().includes(q) ||
        c.nickname.toLowerCase().includes(q) ||
        String(c.id).includes(q) ||
        String(c.id).padStart(2, '0').includes(q)
      );
    });

    return list.slice().sort((a, b) => {
      if (sort === 'id') return compareIdAsc(a, b);
      if (sort === 'score') {
        const scoreA = a.detection_count > 0 ? a.avg_match_score : -1;
        const scoreB = b.detection_count > 0 ? b.avg_match_score : -1;
        if (scoreB !== scoreA) return scoreB - scoreA;
        if (b.detection_count !== a.detection_count) return b.detection_count - a.detection_count;
        return compareIdAsc(a, b);
      }
      if (b.detection_count !== a.detection_count) return b.detection_count - a.detection_count;
      return compareIdAsc(a, b);
    });
  }, [all, filter, query, sort]);

  const filterOptions: Array<{ key: FilterKey; label: string }> = [
    { key: 'all', label: `全部 ${all.length}` },
    { key: 'seen', label: `有出場 ${withAppearances}` },
    { key: 'regular', label: '常駐 ≥100 次' },
    { key: 'thin', label: '參考偏弱 / 缺相' },
  ];

  const openDossier = (id: string) => {
    setSearchParams(updateSearchParams(searchParams, { dossier: String(id) }));
  };

  return (
    <div className="flex min-h-full flex-1 flex-col gap-5 px-4 pb-8 pt-6 sm:px-14 sm:pt-8">
      <Masthead
        rule
        overline="CAST INDEX · 96 CONTESTANTS"
        title="名冊"
        hint={`${all.length} 位參賽者 · ${withPhoto} 有參考照 · ${withAppearances} 有出場紀錄`}
      />

      {/* Filter & sort toolbar */}
      <div className="flex flex-col gap-3 border-b border-carbon-deep/15 pb-4">
        <div className="flex flex-wrap items-center gap-3">
          <div className="relative w-full sm:w-[320px]">
            <Search
              size={16}
              aria-hidden="true"
              className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-carbon-soft"
            />
            <input
              id={searchId}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="#編號、姓名或暱稱"
              aria-label="搜尋參賽者（編號、姓名或暱稱）"
              className="h-10 w-full rounded border border-carbon-deep/20 bg-paper-light pl-9 pr-3 font-kai text-[14px] text-carbon-deep placeholder:text-ink-muted"
            />
          </div>

          <div className="flex flex-wrap items-center gap-2" role="group" aria-label="名冊篩選">
            {filterOptions.map((opt) => {
              const active = filter === opt.key;
              return (
                <button
                  key={opt.key}
                  type="button"
                  aria-pressed={active}
                  onClick={() => setFilter(opt.key)}
                  className={`inline-flex h-8 cursor-pointer items-center rounded border px-3 font-kai text-[12px] transition-colors ${
                    active
                      ? 'border-carbon-deep bg-carbon-deep font-bold text-paper-light'
                      : 'border-carbon-deep/20 bg-paper-light text-carbon-soft hover:border-carbon-deep/50 hover:text-carbon-deep'
                  }`}
                >
                  {opt.label}
                </button>
              );
            })}
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3">
          <span className="font-mono text-[12px] tabular-nums text-carbon-soft">
            顯示 {filtered.length} / {all.length} 位
          </span>

          <div className="flex items-center gap-2">
            <label htmlFor={sortId} className="font-kai text-[12px] text-ink-muted">
              排序
            </label>
            <select
              id={sortId}
              value={sort}
              onChange={(e) => setSort(e.target.value as SortKey)}
              className="field field-select bg-paper-light"
            >
              <option value="appearances">按出場次數</option>
              <option value="score">按平均配對分</option>
              <option value="id">按編號 #01-#96</option>
            </select>
          </div>
        </div>
      </div>

      {isLoading ? (
        <div className="py-16 text-center font-kai text-[13px] text-ink-muted">正在調閱名冊…</div>
      ) : error ? (
        <div className="border-y border-stamp/40 px-4 py-10 text-center font-kai text-[13px] text-stamp">
          暫時讀不到名冊，請稍後重試。
        </div>
      ) : filtered.length === 0 ? (
        <div className="border-y border-carbon-deep/15 px-4 py-14 text-center">
          <div className="font-kai text-[15px] text-carbon-deep">名冊裡沒有這個人</div>
          <div className="mt-1 font-kai text-[13px] text-ink-muted">
            換個編號、名字或篩選條件試試。
          </div>
        </div>
      ) : (
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 sm:gap-5 md:grid-cols-4 xl:grid-cols-6">
          {filtered.map((c) => {
            const src = c.portrait_url ?? null;
            const quality = c.quality;
            const paddedId = String(c.id).padStart(2, '0');
            return (
              <button
                key={c.id}
                type="button"
                onClick={() => openDossier(c.id)}
                className="group flex min-w-0 cursor-pointer flex-col gap-2 text-left"
              >
                <div className="relative aspect-[3/4] w-full overflow-hidden rounded bg-tint">
                  <div className="absolute inset-0 flex items-center justify-center">
                    <Stamp>缺相</Stamp>
                  </div>

                  {src ? (
                    <img
                      src={portraitSrc(src, 256)!}
                      alt={c.nickname && c.nickname !== c.name ? `${c.nickname} ${c.name}` : c.name}
                      loading="lazy"
                      decoding="async"
                      className="relative h-full w-full object-cover object-[50%_22%] transition-transform duration-200 group-hover:scale-[1.02]"
                      onError={(e) => {
                        if (e.currentTarget.src.includes('/cdn-cgi/image/')) {
                          e.currentTarget.src = src;
                        } else {
                          e.currentTarget.style.visibility = 'hidden';
                        }
                      }}
                    />
                  ) : null}

                  <span className="absolute left-1.5 top-1.5 z-10 rounded-xs bg-carbon-deep/80 px-1.5 py-0.5 font-mono text-[12px] font-bold leading-tight tabular-nums text-paper-light">
                    #{paddedId}
                  </span>

                  {quality !== 'good' && c.reference_count > 0 ? (
                    <Stamp
                      tone={quality === 'missing' ? 'stamp' : 'muted'}
                      className="absolute right-1.5 top-1.5 z-10 bg-ground/93"
                    >
                      {QUALITY_WORD[quality]}
                    </Stamp>
                  ) : null}
                </div>

                <div className="flex min-w-0 flex-col gap-1">
                  <div className="flex min-w-0 items-baseline gap-1.5">
                    <span className="truncate font-serif text-[18px] font-bold leading-snug text-carbon-deep group-hover:text-stamp">
                      {c.nickname || c.name}
                    </span>
                    {c.name && c.name !== c.nickname ? (
                      <span className="shrink-0 truncate font-kai text-[12px] text-ink-muted">
                        {c.name}
                      </span>
                    ) : null}
                  </div>

                  {c.detection_count > 0 ? (
                    <div className="flex flex-col gap-1">
                      <span className="font-mono text-[12px] tabular-nums text-carbon-soft">
                        {c.detection_count} 次 · {c.videos_seen_in} 卷
                      </span>
                      <span className="flex items-center gap-1.5 font-mono text-[12px] tabular-nums text-carbon-deep">
                        <span title={`${c.avg_match_score.toFixed(4)} 餘弦`}>
                          {c.avg_match_score.toFixed(2)}
                        </span>
                        <Stamp band={bandFor(c.avg_match_score)} />
                      </span>
                    </div>
                  ) : (
                    <span className="font-kai text-[12px] text-ink-muted">未有出場紀錄</span>
                  )}
                </div>
              </button>
            );
          })}
        </div>
      )}

      <div className="mt-auto font-kai text-[12px] text-ink-muted">
        相片取自參賽者公開照片，僅作辨識對照。
      </div>
    </div>
  );
}
