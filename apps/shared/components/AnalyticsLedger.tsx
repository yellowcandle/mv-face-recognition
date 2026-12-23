import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { AdminErrorNotice } from './AdminErrorNotice';
import { Masthead } from './Masthead';
import { DetectionStamp, Stamp } from './Stamp';
import { ledgerRows, pickFaceSrc, type LedgerRow, type LedgerSort } from './ledgerRows';
import { useContestants } from '../hooks/useContestants';
import { useVideos } from '../hooks/useVideos';
import { BAND_CUTOFFS, bandFor } from '../lib/bands';
import { portraitSrc } from '../lib/portrait';
import { formatMmSs, videoShortName } from '../lib/format';
import { segmentsToPercents, type AppearanceSegment } from '../lib/segments';
import type { VideoMetadata } from '../types';

type Variant = 'admin' | 'viewer';

export interface AnalyticsLedgerProps {
  variant: Variant;
  videoIdParam?: string | null;
  onVideoChange?: (videoId: string) => void;
  onOpenContestant?: (contestantId: string) => void;
  onPlayAppearance?: (args: { videoId: string; timestamp: number; contestantId: string }) => void;
}

const ADMIN_SORTS: Array<[LedgerSort, string]> = [
  ['appearances', '出場次數'],
  ['avgMatchScore', '平均分'],
];

const VIEWER_SORTS: Array<[LedgerSort, string]> = [
  ['appearances', '按出場次數'],
  ['avgMatchScore', '按平均配對分'],
];

function Score({
  value,
  label,
  className,
  decided,
}: {
  value: number | null;
  label: string;
  className: string;
  decided: boolean;
}) {
  if (value == null) {
    if (decided) {
      return (
        <span className="flex justify-end">
          <DetectionStamp detection={{ match_source: 'flag', match_score: null }} />
        </span>
      );
    }
    return (
      <span className={`block text-right font-mono text-[13px] tabular-nums ${className}`}>—</span>
    );
  }
  return (
    <span className="flex items-center justify-end gap-2" title={`${label} ${value.toFixed(3)}`}>
      <span className={`font-mono text-[13px] tabular-nums ${className}`}>{value.toFixed(2)}</span>
      <Stamp band={bandFor(value)} />
    </span>
  );
}

function SegmentBar({
  segments,
  duration,
  className,
  barClassName = 'bg-carbon-deep',
}: {
  segments: readonly AppearanceSegment[];
  duration: number | undefined;
  className: string;
  barClassName?: string;
}) {
  const ticks = useMemo(() => segmentsToPercents(segments, duration, 0.8), [segments, duration]);
  return (
    <span className={`relative block overflow-hidden rounded-xs bg-tint ${className}`}>
      {ticks.map((tick, idx) => (
        <span
          key={`${tick.start}-${idx}`}
          className={`absolute top-0 h-full ${barClassName}`}
          style={{ left: `${tick.left}%`, width: `${tick.width}%` }}
        />
      ))}
    </span>
  );
}

function LedgerError({
  variant,
  error,
  label,
  onRetry,
}: {
  variant: Variant;
  error: unknown;
  label: string;
  onRetry: () => void;
}) {
  return variant === 'admin' ? (
    <AdminErrorNotice error={error} label={label} onRetry={onRetry} />
  ) : (
    <div className="py-16 text-center font-kai text-[14px] text-stamp">{label}。</div>
  );
}

/** Admin leads with this reel's own crop of the face; the public copy with the cast portrait. */
function Face({
  videoId,
  row,
  portrait,
  variant,
  frameClassName,
  resizeWidth,
}: {
  videoId: string;
  row: LedgerRow;
  portrait: string | null;
  variant: Variant;
  frameClassName: string;
  resizeWidth: number;
}) {
  const crop =
    variant === 'admin' && row.crop
      ? `/api/faces/crop?video_id=${encodeURIComponent(videoId)}&frame_number=${row.crop.frameNumber}&detection_index=${row.crop.detectionIndex}&width=64`
      : null;
  const [failed, setFailed] = useState<ReadonlySet<string>>(() => new Set());
  const src = pickFaceSrc(crop, portrait, failed);
  const sized = src && src === portrait ? portraitSrc(src, resizeWidth) : src;
  return src ? (
    <img
      src={sized!}
      alt=""
      loading="lazy"
      decoding="async"
      className={`shrink-0 rounded object-cover object-[50%_22%] ${frameClassName}`}
      onError={(e) => {
        // A failed resize retries the original once before the face is given up on.
        if (sized !== src && e.currentTarget.src.includes('/cdn-cgi/image/')) {
          e.currentTarget.src = src;
        } else {
          setFailed((prev) => (prev.has(src) ? prev : new Set(prev).add(src)));
        }
      }}
    />
  ) : (
    <div className={`shrink-0 rounded bg-tint ${frameClassName}`} />
  );
}

/**
 * 紀錄 — the ledger of who was filed, per reel. Same data, read as a filing record.
 * Shared by the back office and the viewer; `variant` picks which design it wears.
 */
export function AnalyticsLedger({
  variant,
  videoIdParam,
  onVideoChange,
  onOpenContestant,
  onPlayAppearance,
}: AnalyticsLedgerProps) {
  const {
    data: videos = [],
    isLoading: videosLoading,
    isError: videosError,
    error: videosFailure,
    refetch: refetchVideos,
  } = useVideos();
  const { data: contestants = [] } = useContestants();
  const [internalVideoId, setInternalVideoId] = useState<string>('');
  const [sortBy, setSortBy] = useState<LedgerSort>('appearances');

  const requestedVideoId = videoIdParam || internalVideoId;
  const videoId =
    requestedVideoId && (videos.length === 0 || videos.some((v) => v.id === requestedVideoId))
      ? requestedVideoId
      : videos[0]?.id || '';

  const selectVideo = (nextId: string) => {
    setInternalVideoId(nextId);
    onVideoChange?.(nextId);
  };

  const {
    data: metadata,
    isLoading,
    isError,
    error: metadataFailure,
    refetch: refetchMetadata,
  } = useQuery<VideoMetadata>({
    queryKey: ['dense-metadata', videoId],
    queryFn: async ({ signal }) => {
      const res = await fetch(`/api/videos/metadata/dense/${encodeURIComponent(videoId)}`, {
        signal,
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      return res.json();
    },
    enabled: !!videoId,
    staleTime: 5 * 60 * 1000,
  });

  const rows = useMemo(
    () => ledgerRows(metadata?.contestant_timeline, sortBy, metadata?.frame_data),
    [metadata, sortBy],
  );

  const portraits = useMemo(
    () =>
      new Map(
        (contestants as Array<{ id: string; portrait_url?: string | null }>).map((c) => [
          String(c.id),
          c.portrait_url ?? null,
        ]),
      ),
    [contestants],
  );

  const summary = metadata?.processing_summary;
  const duration = metadata?.video_info?.duration;
  const dash = variant === 'admin' ? '–' : ' — ';

  const legend = (
    [
      ['high', `≥ ${BAND_CUTOFFS.high}`],
      ['medium', `${BAND_CUTOFFS.medium}${dash}${BAND_CUTOFFS.high}`],
      ['low', `< ${BAND_CUTOFFS.medium}`],
    ] as const
  ).map(([band, range]) => (
    <span key={band} className="flex items-center gap-1.5">
      <Stamp band={band} />
      <span className="font-mono text-[12px] tabular-nums text-ink-muted">{range}</span>
    </span>
  ));

  if (variant === 'admin') {
    return (
      <div className="flex h-full min-h-0 flex-1 flex-col gap-4 px-4 pb-5 pt-8 max-sm:h-auto sm:px-8">
        <Masthead fill title="紀錄" hint="逐卷出場次數與配對分數">
          <select
            aria-label="影片"
            className="field field-select w-[260px] max-w-full max-sm:h-11 max-sm:w-full"
            value={videoId}
            onChange={(e) => selectVideo(e.target.value)}
          >
            {videos.map((v) => (
              <option key={v.id} value={v.id}>
                {videoShortName(v.name)}
              </option>
            ))}
          </select>
        </Masthead>

        {summary && (
          <div className="grid grid-cols-4 border-b border-carbon-deep/13 pb-4 max-sm:grid-cols-2 max-sm:gap-y-3">
            {[
              { label: '影格', value: summary.frames_processed.toLocaleString() },
              { label: '偵測', value: summary.total_faces_detected.toLocaleString() },
              { label: '辨識', value: summary.total_recognitions.toLocaleString() },
              { label: '出場', value: summary.unique_contestants.toLocaleString() },
            ].map((s) => (
              <div key={s.label} className="flex flex-col gap-1">
                <span className="font-kai text-[13px] text-carbon-soft">{s.label}</span>
                <span className="font-mono text-[28px] leading-tight tabular-nums text-carbon-deep">
                  {s.value}
                </span>
              </div>
            ))}
          </div>
        )}

        <div className="flex items-center gap-2">
          <span className="font-kai text-[12px] text-ink-muted">排序</span>
          {ADMIN_SORTS.map(([key, label]) => (
            <button
              key={key}
              type="button"
              aria-pressed={sortBy === key}
              onClick={() => setSortBy(key)}
              className={`h-11 rounded-md border px-3 font-kai text-[13px] transition-colors sm:h-8 ${
                sortBy === key
                  ? 'border-carbon-deep/33 bg-tint font-bold text-carbon-deep'
                  : 'border-carbon-deep/13 text-carbon-soft hover:bg-tint'
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        {videosLoading || isLoading ? (
          <div className="py-16 text-center font-kai text-[14px] text-carbon-soft">
            正在調閱紀錄…
          </div>
        ) : videosError ? (
          <LedgerError
            variant="admin"
            error={videosFailure}
            label="讀不到影片清單"
            onRetry={() => void refetchVideos()}
          />
        ) : isError ? (
          <LedgerError
            variant="admin"
            error={metadataFailure}
            label="讀不到這卷影片的紀錄"
            onRetry={() => void refetchMetadata()}
          />
        ) : rows.length === 0 ? (
          <div className="py-16 text-center font-kai text-[14px] text-carbon-soft">
            這卷影片沒有可核對的紀錄。
          </div>
        ) : (
          <div className="sm:min-h-0 sm:flex-1 sm:overflow-y-auto">
            <table className="w-full table-fixed border-separate border-spacing-0">
              <thead className="sticky top-0 z-10 bg-ground">
                <tr className="h-7">
                  {(['編號', '參賽者', '出場次數', '平均分', '最高分', '出場時段'] as const).map(
                    (label, i) => {
                      const widths = [
                        'w-8 sm:w-11',
                        '',
                        'w-12 sm:w-[88px]',
                        'w-23 sm:w-28',
                        'max-sm:hidden sm:w-28',
                        'max-sm:hidden sm:w-61',
                      ];
                      return (
                        <th
                          key={label}
                          scope="col"
                          className={`border-b border-carbon-deep/33 font-kai text-[12px] font-normal text-ink-muted ${widths[i]} ${
                            i < 2 ? 'text-left' : 'text-right'
                          }`}
                        >
                          {label}
                        </th>
                      );
                    },
                  )}
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => {
                  const cell = 'border-b border-carbon-deep/13';
                  return (
                    <tr key={r.id} className="h-10 hover:bg-tint">
                      <td className={`${cell} font-mono text-[13px] tabular-nums text-carbon-soft`}>
                        {r.id.padStart(2, '0')}
                      </td>
                      <td className={cell}>
                        <span className="flex min-w-0 items-center gap-2">
                          <Face
                            videoId={videoId}
                            row={r}
                            portrait={portraits.get(r.id) ?? null}
                            variant="admin"
                            frameClassName="size-7"
                            resizeWidth={28}
                          />
                          <span className="truncate font-kai text-[15px] text-carbon-deep">
                            {r.nickname}
                          </span>
                          <span className="truncate font-kai text-[12px] text-ink-muted">
                            {r.name}
                          </span>
                        </span>
                      </td>
                      <td
                        className={`${cell} text-right font-mono text-[14px] tabular-nums text-carbon-deep`}
                      >
                        {r.appearances}
                      </td>
                      <td className={cell}>
                        <Score
                          value={r.avgMatchScore}
                          label="平均"
                          className="text-carbon"
                          decided={r.decided}
                        />
                      </td>
                      <td className={`${cell} max-sm:hidden`}>
                        <Score
                          value={r.maxMatchScore}
                          label="最高"
                          className="text-carbon"
                          decided={r.decided}
                        />
                      </td>
                      <td className={`${cell} max-sm:hidden`}>
                        <span className="flex items-center justify-end gap-2">
                          <SegmentBar
                            segments={r.segments}
                            duration={duration}
                            className="h-2 w-[120px] shrink-0"
                            barClassName="bg-carbon-soft"
                          />
                          <span className="font-mono text-[12px] tabular-nums text-carbon-soft">
                            {formatMmSs(r.firstSeen)}
                            {dash}
                            {formatMmSs(r.lastSeen)}
                          </span>
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 font-kai text-[12px] text-ink-muted">
          <span>分級</span>
          {legend}
          <span>分級為暫定值，依實測誤配率調整</span>
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-full flex-1 flex-col gap-5 px-4 pb-8 pt-6 sm:px-14 sm:pt-8">
      <Masthead
        rule
        overline="APPEARANCE LEDGER · 辨識紀錄"
        title="紀錄"
        hint="逐卷出場次數、配對餘弦與出現時段分佈"
      >
        <span className="font-mono text-[12px] tabular-nums text-ink-muted">
          {rows.length} 位出場
        </span>
      </Masthead>

      {/* Desktop inline reel switcher pills + mobile full-width select */}
      <div className="flex flex-col gap-3">
        <div className="hidden flex-wrap gap-2 sm:flex">
          {videos.map((v) => {
            const active = v.id === videoId;
            return (
              <button
                key={v.id}
                type="button"
                aria-pressed={active}
                onClick={() => selectVideo(v.id)}
                className={`h-9 rounded border px-3 font-kai text-[13px] transition-colors ${
                  active
                    ? 'border-carbon-deep bg-carbon-deep font-bold text-paper-light'
                    : 'border-carbon-deep/15 bg-paper-light text-carbon-soft hover:border-carbon-deep/40 hover:text-carbon-deep'
                }`}
              >
                {videoShortName(v.name)}
              </button>
            );
          })}
        </div>

        <select
          aria-label="影片"
          className="field field-select h-11 w-full text-[14px] text-carbon-deep sm:hidden"
          value={videoId}
          onChange={(e) => selectVideo(e.target.value)}
        >
          {videos.map((v) => (
            <option key={v.id} value={v.id}>
              {videoShortName(v.name)}
            </option>
          ))}
        </select>
      </div>

      {summary && (
        <div className="grid grid-cols-2 gap-4 rounded border border-carbon-deep/15 bg-paper-light p-4 sm:grid-cols-4">
          {[
            { label: '影格', value: summary.frames_processed.toLocaleString() },
            { label: '偵測', value: summary.total_faces_detected.toLocaleString() },
            { label: '辨識', value: summary.total_recognitions.toLocaleString() },
            { label: '出場', value: summary.unique_contestants.toLocaleString() },
          ].map((s) => (
            <div key={s.label} className="flex flex-col gap-0.5">
              <span className="font-kai text-[12px] text-carbon-soft">{s.label}</span>
              <span className="font-mono text-[26px] font-bold leading-tight tabular-nums text-carbon-deep">
                {s.value}
              </span>
            </div>
          ))}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <span className="mr-1 font-kai text-[13px] text-carbon-soft">排序</span>
        {VIEWER_SORTS.map(([key, label]) => (
          <button
            key={key}
            type="button"
            aria-pressed={sortBy === key}
            onClick={() => setSortBy(key)}
            className={`inline-flex h-9 items-center rounded border px-3 font-kai text-[13px] transition-colors max-sm:h-10 ${
              sortBy === key
                ? 'border-stamp bg-stamp font-bold text-paper-light'
                : 'border-carbon-deep/15 bg-paper-light text-carbon-soft hover:text-carbon-deep'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {videosLoading || isLoading ? (
        <div className="py-16 text-center font-kai text-[14px] text-carbon-soft">正在調閱紀錄…</div>
      ) : videosError ? (
        <LedgerError
          variant="viewer"
          error={videosFailure}
          label="讀不到影片清單"
          onRetry={() => void refetchVideos()}
        />
      ) : isError ? (
        <LedgerError
          variant="viewer"
          error={metadataFailure}
          label="讀不到這卷影片的紀錄"
          onRetry={() => void refetchMetadata()}
        />
      ) : rows.length === 0 ? (
        <div className="py-16 text-center font-kai text-[14px] text-carbon-soft">
          這卷影片沒有可核對的紀錄。
        </div>
      ) : (
        <>
          {/* Desktop ledger table */}
          <div className="hidden border-t-2 border-carbon-deep sm:block">
            <table className="w-full table-fixed border-separate border-spacing-0">
              <thead className="sticky top-0 z-10 bg-ground">
                <tr className="h-9">
                  <th
                    scope="col"
                    className="w-14 border-b border-carbon-deep/25 text-left font-kai text-[12px] font-normal text-ink-muted"
                  >
                    編號
                  </th>
                  <th
                    scope="col"
                    className="border-b border-carbon-deep/25 text-left font-kai text-[12px] font-normal text-ink-muted"
                  >
                    參賽者
                  </th>
                  <th
                    scope="col"
                    className="w-20 border-b border-carbon-deep/25 text-right font-kai text-[12px] font-normal text-ink-muted"
                  >
                    出場
                  </th>
                  <th
                    scope="col"
                    className="w-32 border-b border-carbon-deep/25 text-right font-kai text-[12px] font-normal text-ink-muted"
                  >
                    平均餘弦
                  </th>
                  <th
                    scope="col"
                    className="w-32 border-b border-carbon-deep/25 text-right font-kai text-[12px] font-normal text-ink-muted"
                  >
                    最高餘弦
                  </th>
                  <th
                    scope="col"
                    className="w-[260px] border-b border-carbon-deep/25 text-right font-kai text-[12px] font-normal text-ink-muted"
                  >
                    出現時段
                  </th>
                  <th
                    scope="col"
                    className="w-28 border-b border-carbon-deep/25 text-right font-kai text-[12px] font-normal text-ink-muted"
                  >
                    首現跳轉
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => {
                  const cell = 'border-b border-carbon-deep/13 py-2';
                  return (
                    <tr key={r.id} className="transition-colors hover:bg-tint">
                      <td className={`${cell} font-mono text-[13px] tabular-nums text-carbon-soft`}>
                        #{r.id.padStart(2, '0')}
                      </td>
                      <td className={cell}>
                        <div className="flex min-w-0 items-center gap-3">
                          <Face
                            videoId={videoId}
                            row={r}
                            portrait={portraits.get(r.id) ?? null}
                            variant="viewer"
                            frameClassName="h-11 w-9"
                            resizeWidth={72}
                          />
                          {onOpenContestant ? (
                            <button
                              type="button"
                              onClick={() => onOpenContestant(r.id)}
                              className="flex min-w-0 flex-col items-start text-left hover:text-stamp"
                            >
                              <span className="truncate font-serif text-[16px] font-bold leading-tight text-carbon-deep hover:text-stamp">
                                {r.nickname}
                              </span>
                              <span className="truncate font-kai text-[12px] text-ink-muted">
                                {r.name}
                              </span>
                            </button>
                          ) : (
                            <span className="flex min-w-0 flex-col">
                              <span className="truncate font-serif text-[16px] font-bold leading-tight text-carbon-deep">
                                {r.nickname}
                              </span>
                              <span className="truncate font-kai text-[12px] text-ink-muted">
                                {r.name}
                              </span>
                            </span>
                          )}
                        </div>
                      </td>
                      <td
                        className={`${cell} text-right font-mono text-[13px] font-bold tabular-nums text-carbon-deep`}
                      >
                        {r.appearances}
                      </td>
                      <td className={cell}>
                        <Score
                          value={r.avgMatchScore}
                          label="平均"
                          className="text-carbon-soft"
                          decided={r.decided}
                        />
                      </td>
                      <td className={cell}>
                        <Score
                          value={r.maxMatchScore}
                          label="最高"
                          className="text-carbon-soft"
                          decided={r.decided}
                        />
                      </td>
                      <td className={cell}>
                        <div className="flex items-center justify-end">
                          <SegmentBar
                            segments={r.segments}
                            duration={duration}
                            className="h-2.5 w-[240px] shrink-0"
                            barClassName="bg-carbon-deep"
                          />
                        </div>
                      </td>
                      <td className={`${cell} text-right`}>
                        {onPlayAppearance ? (
                          <button
                            type="button"
                            onClick={() =>
                              onPlayAppearance({
                                videoId,
                                timestamp: r.firstSeen,
                                contestantId: r.id,
                              })
                            }
                            className="inline-flex items-center justify-end whitespace-nowrap font-mono text-[12px] font-bold tabular-nums text-stamp hover:underline"
                          >
                            {formatMmSs(r.firstSeen)} 放映 →
                          </button>
                        ) : (
                          <span className="font-mono text-[12px] tabular-nums text-carbon-soft">
                            {formatMmSs(r.firstSeen)}
                          </span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {/* Mobile two-line list keeping timing visible */}
          <div className="flex flex-col border-t-2 border-carbon-deep sm:hidden">
            {rows.map((r) => (
              <div key={r.id} className="flex flex-col gap-2 border-b border-carbon-deep/13 py-2.5">
                <div className="flex min-w-0 flex-row items-center gap-2.5">
                  <Face
                    videoId={videoId}
                    row={r}
                    portrait={portraits.get(r.id) ?? null}
                    variant="viewer"
                    frameClassName="h-9 w-7"
                    resizeWidth={56}
                  />
                  {onOpenContestant ? (
                    <button
                      type="button"
                      onClick={() => onOpenContestant(r.id)}
                      className="min-w-0 flex-1 truncate text-left font-serif text-[15px] font-bold text-carbon-deep"
                    >
                      <span className="mr-1 font-mono text-[12px] font-normal tabular-nums text-carbon-soft">
                        #{r.id.padStart(2, '0')}
                      </span>
                      {r.nickname}
                    </button>
                  ) : (
                    <span className="min-w-0 flex-1 truncate font-serif text-[15px] font-bold text-carbon-deep">
                      <span className="mr-1 font-mono text-[12px] font-normal tabular-nums text-carbon-soft">
                        #{r.id.padStart(2, '0')}
                      </span>
                      {r.nickname}
                    </span>
                  )}
                  <span className="shrink-0 font-mono text-[12px] tabular-nums text-carbon-deep">
                    {r.appearances} 次
                  </span>
                  <span className="shrink-0">
                    {r.avgMatchScore == null ? (
                      r.decided ? (
                        <DetectionStamp detection={{ match_source: 'flag', match_score: null }} />
                      ) : (
                        <span className="font-mono text-[12px] text-carbon-soft">—</span>
                      )
                    ) : (
                      <span className="flex items-center gap-1">
                        <span className="font-mono text-[12px] tabular-nums text-carbon-soft">
                          {r.avgMatchScore.toFixed(2)}
                        </span>
                        <Stamp band={bandFor(r.avgMatchScore)} />
                      </span>
                    )}
                  </span>
                  {onPlayAppearance ? (
                    <button
                      type="button"
                      onClick={() =>
                        onPlayAppearance({
                          videoId,
                          timestamp: r.firstSeen,
                          contestantId: r.id,
                        })
                      }
                      className="shrink-0 font-mono text-[12px] font-bold tabular-nums text-stamp"
                    >
                      {formatMmSs(r.firstSeen)} →
                    </button>
                  ) : null}
                </div>
                <SegmentBar
                  segments={r.segments}
                  duration={duration}
                  className="h-1.5 w-full"
                  barClassName="bg-carbon-deep"
                />
              </div>
            ))}
          </div>
        </>
      )}

      <div className="flex flex-wrap items-center gap-x-6 gap-y-1">
        <span className="font-kai text-[12px] text-ink-muted">分級</span>
        {legend}
      </div>
      <div className="font-kai text-[12px] text-ink-muted">分級為暫定值，依實測誤配率調整</div>
    </div>
  );
}
