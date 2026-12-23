import { Link, useSearchParams } from 'react-router';
import {
  BAND_CUTOFFS,
  Stamp,
  bandFor,
  contestantsSeen,
  formatMmSs,
  mostSeen,
  reelRange,
  reelSubtitle,
  renditionLabel,
  updateSearchParams,
  useCoverage,
  useVideos,
  videoShortName,
  viewerPlayerHref,
} from '@mv/shared';
import { portraitSrc } from '@mv/shared/lib/portrait';
import type { Video } from '@mv/shared';

/** The list route also sends these; `Video` doesn't declare them. */
type FiledVideo = Video & { duration?: number; height?: number };

const SIDE_REEL_META = [
  { id: '6-失眠時', index: '06', title: '失眠時', artist: 'Sinnie Ng 吳倩怡' },
  { id: '7-三分甜', index: '07', title: '三分甜', artist: 'Lolly Talk' },
] as const;

const SIDE_REEL_IDS = new Set<string>(SIDE_REEL_META.map((r) => r.id));

/**
 * 造星畫報 — Issue Cover. The two-act reel index, colophon tally, special-report
 * callouts, and the four most-seen faces opening straight into their dossiers.
 */
export function Home() {
  const [searchParams, setSearchParams] = useSearchParams();
  const { data, isLoading, error: videosError } = useVideos();
  const { data: coverage } = useCoverage();

  const videos: FiledVideo[] = data ?? [];
  const mainReels = videos.filter((v) => !SIDE_REEL_IDS.has(v.id));
  const sideReels = new Map(videos.filter((v) => SIDE_REEL_IDS.has(v.id)).map((v) => [v.id, v]));

  const summary = coverage?.summary;
  const contestants = coverage?.contestants ?? [];
  const regulars = mostSeen(contestants, 4);

  const openDossier = (contestantId: string) => {
    setSearchParams(updateSearchParams(searchParams, { dossier: contestantId }));
  };

  const tally = [
    ['出場參賽者', coverage ? `${contestantsSeen(contestants)} 位` : '—'],
    ['平均配對分數', summary ? summary.avg_match_score.toFixed(2) : '—'],
    ['辨識率', summary ? `${(summary.recognition_rate * 100).toFixed(1)}%` : '—'],
  ];

  return (
    <div className="flex min-h-full flex-1 flex-col gap-10 px-4 pb-8 pt-6 sm:px-14 sm:pt-8">
      <header className="flex flex-col gap-8 border-t-2 border-carbon-deep pt-5 lg:flex-row lg:items-start lg:gap-12">
        <div className="flex min-w-0 flex-1 flex-col gap-3">
          <span className="font-mono text-[12px] font-bold tracking-wide text-stamp">
            ISSUE 01-07 · KING MAKER IV ARCHIVE
          </span>
          <h1 className="font-serif text-[36px] font-black leading-[1.12] text-carbon-deep sm:text-[44px]">
            全民造星 IV 逐格人臉索引
          </h1>
          <p className="max-w-[54ch] font-kai text-[15px] leading-relaxed text-carbon-soft">
            逐格比對 96 位參賽者的參考向量，收錄《前傳》五部曲、兩首番外 MV
            及銅鑼灣街拍實測紀錄，直接跳轉原片核對每次出場。
          </p>
        </div>

        <aside className="flex shrink-0 flex-col gap-3.5 rounded border border-carbon-deep/15 bg-paper-light p-5 lg:w-[390px]">
          <div className="flex flex-row items-baseline justify-between gap-2">
            <span className="font-kai text-[13px] text-carbon-soft">全站累計辨識</span>
            <span className="font-mono text-[12px] tabular-nums text-ink-muted">
              門檻 {BAND_CUTOFFS.medium.toFixed(3)}
            </span>
          </div>
          <span className="font-mono text-[32px] font-bold leading-tight tabular-nums text-carbon-deep">
            {summary ? summary.total_faces_recognized.toLocaleString('en-US') : '—'}
          </span>
          <div className="grid grid-cols-3 gap-3 border-t border-carbon-deep/13 pt-3">
            {tally.map(([label, value]) => (
              <div key={label} className="flex min-w-0 flex-col gap-0.5">
                <span className="truncate font-kai text-[12px] text-carbon-soft">{label}</span>
                <span className="font-mono text-[14px] font-bold tabular-nums text-carbon-deep">
                  {value}
                </span>
              </div>
            ))}
          </div>
          <Link
            to="/player"
            className="flex h-10 items-center justify-center rounded border border-stamp bg-stamp font-kai text-[15px] font-bold text-paper-light transition-colors hover:bg-stamp/90"
          >
            進入放映室 →
          </Link>
        </aside>
      </header>

      <div className="flex flex-col gap-10 lg:flex-row lg:gap-12">
        <section className="flex min-w-0 flex-1 flex-col border-t-2 border-carbon-deep pt-3">
          <div className="flex flex-row items-end justify-between border-b border-carbon-deep/20 pb-3">
            <h2 className="font-serif text-[20px] font-bold text-carbon-deep">
              本篇 ·《前傳》五部曲
            </h2>
            <span className="font-kai text-[13px] tabular-nums text-carbon-soft">
              {isLoading || videosError ? '—' : reelRange(mainReels.length)}
            </span>
          </div>

          {isLoading ? (
            <div className="py-16 text-center font-kai text-[13px] text-ink-muted">正在調閱…</div>
          ) : videosError ? (
            <div className="border-b border-stamp/40 px-4 py-10 text-center font-kai text-[13px] text-stamp">
              暫時讀不到影片清單，請稍後重試。
            </div>
          ) : mainReels.length === 0 ? (
            <div className="border-b border-carbon-deep/13 px-4 py-14 text-center">
              <div className="font-kai text-[15px] text-carbon-deep">尚未有已處理影片</div>
              <div className="mt-1 font-kai text-[13px] text-ink-muted">
                處理完成的影片會存進這裡。
              </div>
            </div>
          ) : (
            mainReels.map((video, index) => {
              const subtitle = reelSubtitle(video.name);
              const rendition = renditionLabel(video.height);
              return (
                <Link
                  key={video.id}
                  to={viewerPlayerHref({ videoId: video.id })}
                  className="flex min-h-[68px] flex-row items-center gap-4 border-b border-carbon-deep/13 py-3 transition-colors hover:bg-tint"
                >
                  <span className="w-8 shrink-0 font-mono text-[22px] font-bold leading-none tabular-nums text-carbon-soft">
                    {String(index + 1).padStart(2, '0')}
                  </span>
                  <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                    <span className="truncate font-serif text-[20px] font-bold leading-tight text-carbon-deep">
                      {videoShortName(video.name)}
                    </span>
                    {subtitle ? (
                      <span className="truncate font-kai text-[13px] text-ink-muted">
                        {subtitle}
                      </span>
                    ) : null}
                  </span>
                  {video.duration ? (
                    <span className="shrink-0 font-mono text-[13px] tabular-nums text-carbon-soft max-sm:hidden">
                      {formatMmSs(video.duration)}
                    </span>
                  ) : null}
                  {rendition ? (
                    <span className="shrink-0 rounded-xs bg-tint px-1.5 py-0.5 font-mono text-[12px] tabular-nums text-carbon-soft max-sm:hidden">
                      {rendition}
                    </span>
                  ) : null}
                  <span className="shrink-0 font-kai text-[13px] font-bold text-stamp">放映 →</span>
                </Link>
              );
            })
          )}
        </section>

        <aside className="flex shrink-0 flex-col gap-3 border-t-2 border-carbon-deep pt-3 lg:w-[400px]">
          <div className="flex flex-row items-end justify-between pb-1">
            <h2 className="font-serif text-[20px] font-bold text-carbon-deep">
              番外特輯 & 專題判讀
            </h2>
            <Link
              to="/mvs"
              className="shrink-0 font-kai text-[12px] text-carbon-soft underline decoration-carbon-deep/25 underline-offset-2 hover:text-carbon-deep"
            >
              陣容對照 ↗
            </Link>
          </div>

          {SIDE_REEL_META.map((reel) => {
            const available = sideReels.get(reel.id);
            return (
              <div
                key={reel.id}
                className="flex flex-col gap-2 rounded border border-carbon-deep/15 bg-paper-light p-4"
              >
                <div className="flex flex-row items-center justify-between gap-2">
                  <span className="font-mono text-[12px] font-bold tabular-nums text-stamp">
                    {reel.index} · 番外 MV
                  </span>
                  {available?.duration ? (
                    <span className="font-mono text-[12px] tabular-nums text-ink-muted">
                      {formatMmSs(available.duration)}
                    </span>
                  ) : null}
                </div>
                <div className="flex flex-row items-end justify-between gap-3">
                  <div className="flex min-w-0 flex-col gap-0.5">
                    <span className="truncate font-serif text-[20px] font-bold leading-tight text-carbon-deep">
                      {reel.title}
                    </span>
                    <span className="truncate font-kai text-[13px] text-carbon-soft">
                      {reel.artist}
                    </span>
                  </div>
                  <div className="flex shrink-0 flex-row items-center gap-3">
                    <Link
                      to="/mvs"
                      className="font-kai text-[12px] text-carbon-soft hover:text-carbon-deep"
                    >
                      陣容對照 ↗
                    </Link>
                    {available ? (
                      <Link
                        to={viewerPlayerHref({ videoId: reel.id })}
                        className="font-kai text-[13px] font-bold text-stamp hover:underline"
                      >
                        放映 →
                      </Link>
                    ) : (
                      <span className="font-kai text-[12px] text-ink-muted">未發佈</span>
                    )}
                  </div>
                </div>
              </div>
            );
          })}

          <Link
            to="/street"
            className="flex flex-col gap-2 rounded border border-carbon-deep bg-tint p-4 transition-colors hover:bg-paper"
          >
            <span className="font-mono text-[12px] font-bold text-stamp">街拍專題 · 實測報告</span>
            <span className="font-serif text-[20px] font-bold leading-snug text-carbon-deep">
              銅鑼灣街頭群像與 {BAND_CUTOFFS.medium.toFixed(3)} 門檻的代價
            </span>
            <span className="font-kai text-[13px] font-bold text-carbon-deep">閱讀判讀 ↗</span>
          </Link>
        </aside>
      </div>

      {regulars.length > 0 && (
        <section className="flex flex-col gap-4 border-t-2 border-carbon-deep pt-4">
          <div className="flex flex-row items-end justify-between gap-4">
            <h2 className="font-serif text-[24px] font-bold text-carbon-deep">常駐面孔</h2>
            <Link
              to="/cast"
              className="shrink-0 font-kai text-[13px] text-carbon-soft underline decoration-carbon-deep/25 underline-offset-2 hover:text-carbon-deep"
            >
              查看完整 96 人名冊 ↗
            </Link>
          </div>
          <div className="grid grid-cols-2 gap-5 xl:grid-cols-4">
            {regulars.map((c) => (
              <button
                key={c.id}
                type="button"
                onClick={() => openDossier(c.id)}
                className="group flex min-w-0 flex-col gap-2.5 text-left"
              >
                <div className="relative aspect-[3/4] w-full overflow-hidden rounded bg-tint">
                  {/* The stamp sits underneath; a loaded portrait covers it, a missing one shows it. */}
                  <div className="absolute inset-0 flex items-center justify-center">
                    <Stamp>缺相</Stamp>
                  </div>
                  {c.portrait_url ? (
                    <img
                      src={portraitSrc(c.portrait_url, 320)!}
                      alt={c.nickname && c.nickname !== c.name ? `${c.nickname} ${c.name}` : c.name}
                      decoding="async"
                      className="relative h-full w-full object-cover object-[50%_22%] transition-transform duration-200 group-hover:scale-[1.02]"
                      onError={(e) => {
                        // A failed resize falls back to the original before the 缺相 stamp shows.
                        if (e.currentTarget.src.includes('/cdn-cgi/image/'))
                          e.currentTarget.src = c.portrait_url!;
                        else e.currentTarget.style.visibility = 'hidden';
                      }}
                    />
                  ) : null}
                  <span className="absolute left-2 top-2 rounded-xs bg-carbon-deep/80 px-1.5 py-0.5 font-mono text-[12px] font-bold tabular-nums text-paper-light">
                    #{c.id}
                  </span>
                </div>
                <div className="flex min-w-0 flex-col gap-1">
                  <div className="flex flex-row items-center justify-between gap-2">
                    <span className="font-mono text-[12px] tabular-nums text-ink-muted">
                      {c.detection_count} 次 · {c.videos_seen_in} 卷
                    </span>
                    <span className="font-mono text-[12px] text-carbon-soft group-hover:text-stamp">
                      ↗
                    </span>
                  </div>
                  <span className="truncate font-serif text-[22px] font-bold leading-tight text-carbon-deep group-hover:text-stamp">
                    {c.nickname || c.name}
                  </span>
                  <div className="flex flex-row flex-wrap items-center justify-between gap-2">
                    <span className="truncate font-kai text-[13px] text-carbon-soft">{c.name}</span>
                    <span className="flex shrink-0 flex-row items-center gap-1.5">
                      <span className="font-mono text-[12px] tabular-nums text-carbon-deep">
                        {c.avg_match_score.toFixed(2)}
                      </span>
                      <Stamp band={bandFor(c.avg_match_score)} />
                    </span>
                  </div>
                </div>
              </button>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
