import { useMemo } from 'react';
import { Link, useSearchParams } from 'react-router';
import {
  Masthead,
  buildAppearanceSegments,
  buttonClasses,
  formatMmSs,
  segmentsToPercents,
  updateSearchParams,
  useContestants,
  useVideos,
  useViewerMetadata,
  viewerPlayerHref,
} from '@mv/shared';
import { portraitSrc } from '@mv/shared/lib/portrait';
import type { Contestant, Video } from '@mv/shared';

/** The two reels this page is for; both are already in the published video list. */
const FEATURED = [
  {
    id: '6-失眠時',
    short: '失眠時',
    artist: 'Sinnie Ng 吳倩怡',
    song: '失眠時我會呆望窗外等待你的來電',
  },
  { id: '7-三分甜', short: '三分甜', artist: 'Lolly Talk', song: '三分甜' },
];

/**
 * 番外 — the two MVs that are not part of the 《前傳》 series. Same matcher, same
 * threshold as the main reels; this page just puts their casts side by side.
 */
export function OtherMvs() {
  const [searchParams, setSearchParams] = useSearchParams();
  const { data: videos = [] } = useVideos();
  const { data } = useContestants();
  const contestants = (data ?? []) as Contestant[];
  const byId = useMemo(
    () => new Map<string, Contestant>(contestants.map((c) => [c.id, c] as const)),
    [contestants],
  );

  const openDossier = (contestantId: string) => {
    setSearchParams(updateSearchParams(searchParams, { dossier: contestantId }));
  };

  return (
    <div className="flex min-h-full flex-1 flex-col gap-6 px-4 pb-5 pt-6 sm:px-14 sm:pt-8">
      <Masthead title="其他 MV" hint="番外 · 兩首唔係《前傳》系列嘅作品" />

      <p className="max-w-[68ch] font-kai text-[14px] leading-relaxed text-carbon">
        呢兩首唔係《前傳》三部曲，不過入面一樣有造星 IV
        嘅參賽者。用返同一套參考向量同一個門檻跑一次，睇下認到邊個。
      </p>

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
        {FEATURED.map((item) => (
          <MvSection
            key={item.id}
            {...item}
            video={videos.find((v) => v.id === item.id)}
            contestants={byId}
            onOpenContestant={openDossier}
          />
        ))}
      </div>

      <p className="font-kai text-[12px] text-ink-muted">MV 版權屬歌手及製作單位。</p>
    </div>
  );
}

function MvSection({
  id,
  short,
  artist,
  song,
  video,
  contestants,
  onOpenContestant,
}: {
  id: string;
  short: string;
  artist: string;
  song: string;
  video?: Video;
  contestants: Map<string, Contestant>;
  onOpenContestant: (contestantId: string) => void;
}) {
  const meta = useViewerMetadata('', id);
  const metadata = meta.metadata;

  const duration = metadata?.video_info.duration ?? 0;
  const recognitions = metadata?.processing_summary.total_recognitions ?? 0;
  const unique = metadata?.processing_summary.unique_contestants ?? 0;

  const rows = useMemo(() => {
    if (!metadata) return [];
    return Object.entries(metadata.contestant_timeline)
      .map(([cid, entry]) => {
        const segments = buildAppearanceSegments(entry.appearances, 1.0);
        return {
          cid,
          entry,
          portrait: contestants.get(cid)?.portrait_url,
          ticks: segmentsToPercents(segments, duration, 1.0),
        };
      })
      .sort((a, b) => b.entry.total_appearances - a.entry.total_appearances);
  }, [metadata, contestants, duration]);

  return (
    <section className="flex min-w-0 flex-col gap-4 border-t-2 border-carbon-deep pt-5">
      <div className="flex flex-row items-start justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-1">
          <span className="font-kai text-[12px] text-carbon-soft">{artist}</span>
          <h2 className="font-serif text-[26px] font-semibold leading-tight text-carbon-deep">
            {short}
          </h2>
          <span className="font-kai text-[13px] text-ink-muted">《{song}》</span>
        </div>
        {video ? (
          <Link
            to={viewerPlayerHref({ videoId: id })}
            className={buttonClasses({ variant: 'secondary', size: 'sm', className: 'shrink-0' })}
          >
            進入播放
          </Link>
        ) : (
          <span className="shrink-0 font-kai text-[13px] text-ink-muted">未發佈</span>
        )}
      </div>

      {metadata ? (
        <>
          <div className="flex flex-row gap-8 border-y border-carbon-deep/13 py-3">
            <Figure label="時長" value={formatMmSs(duration)} />
            <Figure label="辨識" value={recognitions.toLocaleString('en-US')} />
            <Figure label="參賽者" value={String(unique)} />
          </div>

          <ul className="flex flex-col">
            {rows.map(({ cid, entry, portrait, ticks }) => (
              <li
                key={cid}
                className="flex flex-col gap-2 border-b border-carbon-deep/13 py-2.5 last:border-b-0 sm:flex-row sm:items-center sm:gap-3"
              >
                <div className="flex min-w-0 flex-1 flex-row items-center gap-3">
                  <button
                    type="button"
                    onClick={() => onOpenContestant(cid)}
                    className="group flex min-w-0 flex-1 flex-row items-center gap-3 text-left"
                  >
                    {portrait ? (
                      <img
                        src={portraitSrc(portrait, 72)!}
                        alt=""
                        loading="lazy"
                        decoding="async"
                        className="h-11 w-9 shrink-0 rounded bg-tint object-cover object-[50%_22%]"
                        onError={(e) => {
                          // A failed resize falls back to the original before hiding the portrait.
                          if (e.currentTarget.src.includes('/cdn-cgi/image/'))
                            e.currentTarget.src = portrait;
                          else e.currentTarget.style.visibility = 'hidden';
                        }}
                      />
                    ) : (
                      <span className="flex h-11 w-9 shrink-0 items-center justify-center rounded bg-tint font-mono text-[12px] text-carbon-soft">
                        {cid}
                      </span>
                    )}
                    <span className="flex min-w-0 flex-col">
                      <span className="truncate font-serif text-[16px] font-bold leading-tight text-carbon-deep group-hover:text-stamp">
                        {entry.contestant_info.nickname}
                      </span>
                      <span className="truncate font-kai text-[12px] text-ink-muted">
                        {entry.contestant_info.name}
                      </span>
                    </span>
                  </button>
                  <span className="shrink-0 font-mono text-[13px] font-bold tabular-nums text-carbon">
                    {entry.total_appearances}
                  </span>
                </div>

                <div className="flex shrink-0 flex-row items-center justify-between gap-3 sm:justify-end">
                  <span className="relative block h-2 flex-1 overflow-hidden rounded-xs bg-tint sm:w-[120px] sm:flex-none">
                    {ticks.map((tick, idx) => (
                      <span
                        key={`${tick.start}-${idx}`}
                        className="absolute top-0 h-full bg-carbon-deep"
                        style={{ left: `${tick.left}%`, width: `${tick.width}%` }}
                      />
                    ))}
                  </span>
                  <Link
                    to={viewerPlayerHref({
                      videoId: id,
                      timestamp: entry.first_appearance,
                      pinContestantId: cid,
                    })}
                    className="shrink-0 whitespace-nowrap font-mono text-[12px] font-bold tabular-nums text-stamp hover:underline"
                  >
                    {formatMmSs(entry.first_appearance)} 放映 →
                  </Link>
                </div>
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p className="font-kai text-[13px] text-ink-muted">
          {meta.error ? '暫時讀不到這首 MV 的辨識紀錄。' : '讀取緊…'}
        </p>
      )}
    </section>
  );
}

function Figure({ label, value }: { label: string; value: string }) {
  return (
    <span className="flex flex-col gap-0.5">
      <span className="font-kai text-[12px] text-ink-muted">{label}</span>
      <span className="font-mono text-[15px] tabular-nums text-carbon-deep">{value}</span>
    </span>
  );
}
