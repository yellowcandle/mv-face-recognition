import { useCallback, useEffect, useMemo } from 'react';
import { Link, useLocation, useSearchParams } from 'react-router';
import { X } from 'lucide-react';
import {
  DetectionStamp,
  Stamp,
  bandFor,
  formatMmSs,
  segmentsToPercents,
  updateSearchParams,
  useContestantAppearances,
  useContestants,
  useCoverage,
  useVideos,
  viewerPlayerHref,
} from '@mv/shared';
import type { Contestant, Video } from '@mv/shared';
import { QUALITY_WORD } from '@mv/shared/lib/pipeline';
import { portraitSrc } from '@mv/shared/lib/portrait';
import { withCoverage } from '@mv/shared/lib/roster';

/** Global contestant dossier drawer (`?dossier=<id>`, or `?c=<id>` on `/cast`). */
export function ContestantDossier() {
  const [searchParams, setSearchParams] = useSearchParams();
  const location = useLocation();
  const isCastRoute = location.pathname === '/cast';

  const dossierId = searchParams.get('dossier') || (isCastRoute ? searchParams.get('c') : null);

  const close = useCallback(() => {
    setSearchParams(
      updateSearchParams(searchParams, {
        dossier: null,
        ...(isCastRoute ? { c: null } : {}),
      }),
      { replace: true },
    );
  }, [isCastRoute, searchParams, setSearchParams]);

  useEffect(() => {
    if (!dossierId) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        close();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [close, dossierId]);

  const { data: rawContestants = [], isLoading: contestantsLoading } = useContestants();
  const { data: coverage } = useCoverage();
  const { data: videos = [] } = useVideos();
  const {
    data: appearances,
    isLoading: appearancesLoading,
    isError: appearancesError,
    refetch: refetchAppearances,
  } = useContestantAppearances(dossierId);

  const contestants = useMemo(
    () => withCoverage(rawContestants as Contestant[], coverage?.contestants),
    [rawContestants, coverage],
  );

  const contestant = useMemo(
    () =>
      dossierId ? (contestants.find((c) => String(c.id) === String(dossierId)) ?? null) : null,
    [contestants, dossierId],
  );

  const durationById = useMemo(() => {
    const map = new Map<string, number>();
    for (const v of videos) {
      const duration = (v as Video & { duration?: number }).duration;
      if (typeof duration === 'number' && Number.isFinite(duration) && duration > 0) {
        map.set(v.id, duration);
      }
    }
    return map;
  }, [videos]);

  if (!dossierId) return null;

  const paddedId = String(dossierId).padStart(2, '0');
  const displayName = contestant ? contestant.nickname || contestant.name : `#${paddedId}`;
  const fullName =
    contestant && contestant.name && contestant.name !== displayName ? contestant.name : null;
  const portraitUrl = contestant?.portrait_url ?? null;

  const totalAppearances = appearances?.totalAppearances ?? contestant?.detection_count ?? 0;
  const reelsCount = appearances?.reelsCount ?? contestant?.videos_seen_in ?? 0;
  const avgScore =
    appearances?.avgScore ??
    (contestant && contestant.detection_count > 0 ? contestant.avg_match_score : null);
  const maxScore =
    appearances?.maxScore ??
    (contestant && contestant.detection_count > 0 ? contestant.max_match_score : null);

  return (
    <>
      <div aria-hidden="true" onClick={close} className="fixed inset-0 z-40 bg-carbon-deep/40" />
      <aside
        role="dialog"
        aria-modal="true"
        aria-label={`#${paddedId} ${displayName} 參賽者檔案`}
        className="fixed inset-y-0 right-0 z-50 flex w-full max-w-[560px] flex-col overflow-y-auto border-l-2 border-carbon-deep bg-ground"
      >
        <header className="sticky top-0 z-20 flex items-center justify-between border-b border-carbon-deep/15 bg-ground px-5 py-3.5 sm:px-7">
          <span className="font-mono text-[13px] font-bold tracking-wide text-stamp">
            #{paddedId} · 參賽者檔案
          </span>
          <button
            type="button"
            onClick={close}
            aria-label="關閉檔案"
            className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded border border-carbon-deep/20 bg-paper-light px-2.5 font-kai text-[12px] text-carbon-soft transition-colors hover:border-carbon-deep hover:text-carbon-deep"
          >
            <span className="font-mono text-[12px]">Esc</span>
            <X size={14} aria-hidden="true" />
          </button>
        </header>

        <div className="flex flex-col gap-6 px-5 py-6 sm:px-7">
          {/* Profile Hero */}
          <section className="flex flex-row gap-4 sm:gap-6">
            <div className="relative h-[176px] w-[132px] shrink-0 overflow-hidden rounded bg-tint sm:h-[196px] sm:w-[148px]">
              <div className="absolute inset-0 flex items-center justify-center">
                <Stamp>缺相</Stamp>
              </div>
              {portraitUrl ? (
                <img
                  key={`${dossierId}-${portraitUrl}`}
                  src={portraitSrc(portraitUrl, 256)!}
                  alt={fullName ? `${displayName} ${fullName}` : displayName}
                  decoding="async"
                  className="relative h-full w-full object-cover object-[50%_22%]"
                  onError={(e) => {
                    if (e.currentTarget.src.includes('/cdn-cgi/image/')) {
                      e.currentTarget.src = portraitUrl;
                    } else {
                      e.currentTarget.style.visibility = 'hidden';
                    }
                  }}
                />
              ) : null}
            </div>

            <div className="flex min-w-0 flex-1 flex-col justify-between gap-3">
              <div className="flex min-w-0 flex-col gap-0.5">
                <h2 className="truncate font-serif text-[32px] font-black leading-tight text-carbon-deep sm:text-[36px]">
                  {displayName}
                </h2>
                {fullName ? (
                  <p className="truncate font-kai text-[14px] text-carbon-soft">{fullName}</p>
                ) : !contestant && !contestantsLoading ? (
                  <p className="font-kai text-[13px] text-ink-muted">名冊中找不到此編號資料。</p>
                ) : null}
              </div>

              <dl className="flex flex-col border-b border-carbon-deep/15 font-kai text-[13px]">
                <div className="flex items-center justify-between gap-2 border-t border-carbon-deep/15 py-1.5">
                  <dt className="shrink-0 text-carbon-soft">參考照狀態</dt>
                  <dd className="flex items-center gap-1.5 font-medium text-carbon-deep">
                    {contestant ? (
                      <Stamp
                        tone={
                          contestant.quality === 'good'
                            ? 'carbon'
                            : contestant.quality === 'missing'
                              ? 'stamp'
                              : 'muted'
                        }
                      >
                        {QUALITY_WORD[contestant.quality]}
                      </Stamp>
                    ) : (
                      <span className="text-ink-muted">—</span>
                    )}
                  </dd>
                </div>

                <div className="flex items-center justify-between gap-2 border-t border-carbon-deep/15 py-1.5">
                  <dt className="shrink-0 text-carbon-soft">累計辨識</dt>
                  <dd className="font-mono text-[13px] tabular-nums text-carbon-deep">
                    {totalAppearances.toLocaleString('en-US')} 次 · {reelsCount} 卷
                  </dd>
                </div>

                <div className="flex items-center justify-between gap-2 border-t border-carbon-deep/15 py-1.5">
                  <dt className="shrink-0 text-carbon-soft">平均配對餘弦</dt>
                  <dd className="flex items-center gap-1.5 font-mono text-[13px] tabular-nums text-carbon-deep">
                    {avgScore !== null && Number.isFinite(avgScore) ? (
                      <>
                        <span title={`${avgScore.toFixed(4)} 餘弦`}>{avgScore.toFixed(2)}</span>
                        <Stamp band={bandFor(avgScore)} />
                      </>
                    ) : (
                      <span className="text-ink-muted">—</span>
                    )}
                  </dd>
                </div>

                <div className="flex items-center justify-between gap-2 border-t border-carbon-deep/15 py-1.5">
                  <dt className="shrink-0 text-carbon-soft">最高配對餘弦</dt>
                  <dd className="flex items-center gap-1.5 font-mono text-[13px] tabular-nums text-carbon-deep">
                    {maxScore !== null && Number.isFinite(maxScore) ? (
                      <>
                        <span title={`${maxScore.toFixed(4)} 餘弦`}>{maxScore.toFixed(2)}</span>
                        <Stamp band={bandFor(maxScore)} />
                      </>
                    ) : (
                      <span className="text-ink-muted">—</span>
                    )}
                  </dd>
                </div>
              </dl>
            </div>
          </section>

          {/* Cross-reel appearances */}
          <section className="flex flex-col gap-3 border-t-2 border-carbon-deep pt-4">
            <div className="flex items-baseline justify-between gap-2">
              <h3 className="font-serif text-[20px] font-bold text-carbon-deep">跨卷出場時段</h3>
              {appearances && appearances.reelsCount > 0 ? (
                <span className="font-mono text-[12px] tabular-nums text-carbon-soft">
                  {appearances.reelsCount} 卷 · {appearances.totalAppearances} 次
                </span>
              ) : null}
            </div>

            {appearancesLoading ? (
              <div className="rounded border border-carbon-deep/15 bg-paper-light px-4 py-10 text-center font-kai text-[13px] text-ink-muted">
                正在調閱跨卷出場紀錄…
              </div>
            ) : appearancesError ? (
              <div className="flex flex-col items-center gap-3 rounded border border-stamp/40 bg-paper-light px-4 py-8 text-center">
                <p className="font-kai text-[13px] text-stamp">
                  暫時讀不到跨卷出場紀錄，請稍後重試。
                </p>
                <button
                  type="button"
                  onClick={refetchAppearances}
                  className="cursor-pointer rounded border border-stamp/40 px-3 py-1 font-kai text-[12px] text-stamp transition-colors hover:bg-stamp hover:text-paper-light"
                >
                  重試
                </button>
              </div>
            ) : !appearances || appearances.reels.length === 0 ? (
              <div className="rounded border border-carbon-deep/15 bg-paper-light px-4 py-10 text-center font-kai text-[13px] text-ink-muted">
                尚未在已發佈 MV 中辨識到此參賽者。
              </div>
            ) : (
              <div className="flex flex-col gap-3.5">
                {appearances.reels.map((reel) => {
                  const bars = segmentsToPercents(reel.segments, durationById.get(reel.videoId));
                  return (
                    <article
                      key={reel.videoId}
                      className="flex flex-col gap-3 rounded border border-carbon-deep/15 bg-paper-light p-4"
                    >
                      <div className="flex flex-col gap-1">
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <div className="font-serif text-[17px] font-bold leading-snug text-carbon-deep">
                              {reel.shortName}
                            </div>
                            <div className="truncate font-kai text-[12px] text-ink-muted">
                              {reel.heading}
                            </div>
                          </div>
                          <DetectionStamp
                            detection={{
                              match_source: reel.decided ? 'flag' : null,
                              match_score: reel.maxScore,
                            }}
                          />
                        </div>
                        <div className="font-mono text-[12px] tabular-nums text-carbon-soft">
                          {reel.totalAppearances} 次 · {formatMmSs(reel.firstTimestamp)} 至{' '}
                          {formatMmSs(reel.lastTimestamp)}
                        </div>
                      </div>

                      <div
                        aria-hidden="true"
                        className="relative h-2.5 w-full overflow-hidden rounded-xs bg-tint"
                      >
                        {bars.map((bar, idx) => (
                          <div
                            key={`${reel.videoId}-${bar.start}-${idx}`}
                            className="absolute inset-y-0 rounded-xs bg-stamp"
                            style={{ left: `${bar.left}%`, width: `${bar.width}%` }}
                          />
                        ))}
                      </div>

                      {reel.segments.length > 0 ? (
                        <div className="flex flex-wrap gap-1.5">
                          {reel.segments.slice(0, 8).map((seg, idx) => (
                            <Link
                              key={`${reel.videoId}-seg-${seg.start}-${idx}`}
                              to={viewerPlayerHref({
                                videoId: reel.videoId,
                                timestamp: seg.start,
                                pinContestantId: dossierId,
                              })}
                              className="inline-flex h-7 items-center rounded border border-carbon-deep/20 bg-ground px-2 font-mono text-[12px] tabular-nums text-carbon-deep transition-colors hover:border-stamp hover:text-stamp"
                            >
                              {formatMmSs(seg.start)}
                            </Link>
                          ))}
                        </div>
                      ) : null}

                      <Link
                        to={viewerPlayerHref({
                          videoId: reel.videoId,
                          timestamp: reel.firstTimestamp,
                          pinContestantId: dossierId,
                        })}
                        className="flex h-10 w-full items-center justify-center rounded bg-stamp font-kai text-[13px] font-bold text-paper-light transition-opacity hover:opacity-90"
                      >
                        在放映室釘選播放 →
                      </Link>
                    </article>
                  );
                })}
              </div>
            )}
          </section>
        </div>
      </aside>
    </>
  );
}
