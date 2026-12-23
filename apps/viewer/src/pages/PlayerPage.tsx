import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router';
import { ChevronDown, ChevronLeft, ChevronRight, ChevronUp, Pause, Play, X } from 'lucide-react';
import {
  DetectionStamp,
  FaceCrop,
  FrameFace,
  Stamp,
  VideoCanvas,
  buildAppearanceSegments,
  buildQueueEntries,
  formatMmSs,
  getVideoRenderRect,
  isFlagDecision,
  reelHeading,
  renditionLabel,
  segmentsToPercents,
  updateSearchParams,
  useContestants,
  useVideos,
  useViewerMetadata,
  videoShortName,
} from '@mv/shared';
import type { Contestant, FaceDetection, QueueEntry, Video, VideoCanvasHandle } from '@mv/shared';
import { ContestantTimeline } from '@mv/shared/components/Player/ContestantTimeline';
import { portraitSrc } from '@mv/shared/lib/portrait';

/** The list route also sends this; `Video` doesn't declare it. */
type FiledVideo = Video & { height?: number };

function nameOf(face: FaceDetection): string {
  return face.contestant_nickname || face.contestant_name || '—';
}

function PortraitImg({
  url,
  alt,
  displayWidth = 128,
  className = 'h-full w-full object-cover object-[50%_22%]',
  onFail,
}: {
  url: string;
  alt: string;
  displayWidth?: number;
  className?: string;
  onFail?: () => void;
}) {
  const sized = portraitSrc(url, displayWidth) ?? url;
  return (
    <img
      src={sized}
      alt={alt}
      loading="lazy"
      decoding="async"
      className={className}
      onError={(e) => {
        if (e.currentTarget.src.includes('/cdn-cgi/image/')) {
          e.currentTarget.src = url;
        } else if (onFail) {
          onFail();
        } else {
          e.currentTarget.style.visibility = 'hidden';
        }
      }}
    />
  );
}

function InFrameCard({
  face,
  contestant,
  isPinned,
  videoEl,
  playing,
  onTogglePin,
  onOpenDossier,
}: {
  face: FaceDetection;
  contestant: Contestant | null;
  isPinned: boolean;
  videoEl: HTMLVideoElement | null;
  playing: boolean;
  onTogglePin: (id: string) => void;
  onOpenDossier: (id: string) => void;
}) {
  const cid = String(face.contestant_id);
  const label = nameOf(face);
  const [portraitFailed, setPortraitFailed] = useState(false);
  const portraitUrl = !portraitFailed ? (contestant?.portrait_url ?? null) : null;

  useEffect(() => {
    setPortraitFailed(false);
  }, [contestant?.portrait_url]);

  return (
    <div
      className={`flex items-start gap-3 rounded border p-2.5 transition-colors ${
        isPinned ? 'border-stamp bg-stamp/10' : 'border-white/10 bg-white/[0.03]'
      }`}
    >
      <div className="relative flex h-14 w-[44px] shrink-0 items-center justify-center overflow-hidden rounded bg-white/10">
        {portraitUrl ? (
          <PortraitImg
            url={portraitUrl}
            alt={label}
            displayWidth={128}
            onFail={() => setPortraitFailed(true)}
          />
        ) : !playing ? (
          <FrameFace video={videoEl} bbox={face.bbox} size={56} alt={label} />
        ) : (
          <span className="font-mono text-[12px] text-stage-muted">#{cid}</span>
        )}
      </div>

      <div className="flex min-w-0 flex-1 flex-col gap-1.5">
        <div className="flex items-baseline gap-1.5">
          <span className="shrink-0 font-mono text-[12px] tabular-nums text-stage-muted">
            #{cid}
          </span>
          <span className="truncate font-kai text-[14px] font-bold leading-tight text-stage-ink">
            {label}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {!isFlagDecision(face) && (
            <span className="font-mono text-[12px] tabular-nums text-stage-ink">
              {face.match_score == null ? '—' : face.match_score.toFixed(2)}
            </span>
          )}
          <span className="inline-flex rounded-xs bg-ground/95">
            <DetectionStamp detection={face} />
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
          <button
            type="button"
            onClick={() => onTogglePin(cid)}
            aria-pressed={isPinned}
            className={`cursor-pointer rounded-xs border px-2 py-0.5 font-kai text-[12px] leading-tight transition-colors ${
              isPinned
                ? 'border-stamp bg-stamp font-bold text-paper-light'
                : 'border-white/25 text-stage-ink hover:border-paper-light hover:bg-white/10'
            }`}
          >
            {isPinned ? '已釘選' : '釘選'}
          </button>
          <button
            type="button"
            onClick={() => onOpenDossier(cid)}
            className="cursor-pointer rounded-xs border border-white/20 px-2 py-0.5 font-kai text-[12px] leading-tight text-stage-muted transition-colors hover:border-white/50 hover:text-stage-ink"
          >
            檔案 ↗
          </button>
        </div>
      </div>
    </div>
  );
}

function UpcomingRow({
  entry,
  contestant,
  video,
  onSeek,
}: {
  entry: QueueEntry;
  contestant: Contestant | null;
  video: FiledVideo | null;
  onSeek: (at: number) => void;
}) {
  const [portraitFailed, setPortraitFailed] = useState(false);
  const portraitUrl = !portraitFailed ? (contestant?.portrait_url ?? null) : null;

  useEffect(() => {
    setPortraitFailed(false);
  }, [contestant?.portrait_url]);

  return (
    <button
      type="button"
      onClick={() => onSeek(entry.at)}
      className="flex w-full cursor-pointer items-center gap-2.5 rounded border border-white/10 bg-white/[0.02] p-2 text-left transition-colors hover:border-white/30 hover:bg-white/[0.06]"
    >
      <div className="relative h-11 w-9 shrink-0 overflow-hidden rounded bg-white/10">
        {portraitUrl ? (
          <PortraitImg
            url={portraitUrl}
            alt={entry.name}
            displayWidth={128}
            onFail={() => setPortraitFailed(true)}
          />
        ) : (
          <FaceCrop
            videoId={video?.id ?? ''}
            frameNumber={entry.frameNumber}
            detectionIndex={entry.detectionIndex}
            timestamp={entry.at}
            bbox={entry.bbox}
            streamUrl={video?.stream_url}
            width={64}
            alt={entry.name}
            className="h-full w-full! overflow-hidden rounded bg-white/10 [&>div]:h-full! [&>div]:w-full! [&_img]:h-full [&_img]:w-full [&_img]:object-cover"
          />
        )}
      </div>

      <span className="shrink-0 rounded-xs bg-white/12 px-1.5 py-0.5 font-mono text-[12px] tabular-nums text-stage-ink">
        {formatMmSs(entry.at)}
      </span>

      <span className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="truncate font-kai text-[13px] font-bold leading-tight text-stage-ink">
          {entry.name}
        </span>
        <span className="truncate font-kai text-[12px] tabular-nums text-stage-muted">
          #{entry.contestantId} · {entry.word}
        </span>
      </span>
    </button>
  );
}

export function PlayerPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const { data: videos = [], isLoading: videosLoading, error: videosError } = useVideos();
  const { data: contestants = [] } = useContestants();

  const requested = searchParams.get('video');
  const video = useMemo<FiledVideo | null>(
    () => videos.find((v) => v.id === requested) ?? videos[0] ?? null,
    [videos, requested],
  );

  const tParam = searchParams.get('t');
  const parsedT = tParam !== null && tParam.trim() !== '' ? Number(tParam) : NaN;
  const hasValidT = Number.isFinite(parsedT) && parsedT >= 0;
  const seekKey = video && hasValidT ? `${video.id}:${tParam}` : null;

  const pin = searchParams.get('pin');

  const meta = useViewerMetadata('', video?.id ?? null);
  const [time, setTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [showBoxes, setShowBoxes] = useState(true);
  const [drawerTab, setDrawerTab] = useState<'frame' | 'queue'>('frame');
  const [timelineOpen, setTimelineOpen] = useState(false);

  const canvasRef = useRef<VideoCanvasHandle>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const appliedSeekKeyRef = useRef<string | null>(null);
  const prevVideoIdRef = useRef<string | null>(null);
  const [, forceLayout] = useState(0);

  const contestantById = useMemo(() => {
    const map = new Map<string, Contestant>();
    for (const c of contestants) {
      map.set(String(c.id), c);
    }
    return map;
  }, [contestants]);

  const togglePin = useCallback(
    (id: string) => {
      setSearchParams(
        (prev) => updateSearchParams(prev, { pin: prev.get('pin') === id ? null : id }),
        { replace: true },
      );
    },
    [setSearchParams],
  );

  const openDossier = useCallback(
    (id: string) => {
      setSearchParams((prev) => updateSearchParams(prev, { dossier: id }), { replace: false });
    },
    [setSearchParams],
  );

  const selectVideo = useCallback(
    (videoId: string) => {
      setSearchParams((prev) => updateSearchParams(prev, { video: videoId, t: null }), {
        replace: false,
      });
    },
    [setSearchParams],
  );

  // Reset local playback clock when switching reels without an explicit deep-link timestamp.
  useEffect(() => {
    const nextId = video?.id ?? null;
    if (prevVideoIdRef.current !== null && prevVideoIdRef.current !== nextId) {
      setPlaying(false);
      setDuration(0);
      if (!hasValidT) setTime(0);
    }
    prevVideoIdRef.current = nextId;
  }, [video?.id, hasValidT]);

  const applyDeepLinkSeek = useCallback(
    (knownDuration?: number) => {
      if (!seekKey || !hasValidT) return;
      if (appliedSeekKeyRef.current === seekKey) return;
      const el = canvasRef.current?.video;
      if (!el || el.readyState < 1) return;
      const dur = knownDuration ?? el.duration;
      const target = Number.isFinite(dur) && dur > 0 ? Math.min(parsedT, dur) : parsedT;
      el.currentTime = target;
      setTime(target);
      appliedSeekKeyRef.current = seekKey;
    },
    [seekKey, hasValidT, parsedT],
  );

  // Immediately seek when video element already has metadata (e.g. `?t=` updated on same reel).
  useEffect(() => {
    applyDeepLinkSeek();
  }, [applyDeepLinkSeek]);

  const handleLoadedMetadata = useCallback(
    (dur: number) => {
      setDuration(dur);
      applyDeepLinkSeek(dur);
    },
    [applyDeepLinkSeek],
  );

  const faces = useMemo(() => (meta.metadata ? meta.getFacesAtTime(time) : []), [meta, time]);
  const matched = useMemo(() => faces.filter((f) => f.matched && f.contestant_id != null), [faces]);

  /** Entrances after at least a brief absence — the queue reads from this. */
  const entries = useMemo(() => buildQueueEntries(meta.metadata?.frame_data), [meta.metadata]);

  const queue = useMemo(
    () => entries.filter((e) => e.at > time + 0.4).slice(0, 8),
    [entries, time],
  );

  const coverage = useMemo(() => {
    const seen = new Set<number>();
    for (const frame of meta.metadata?.frame_data ?? []) {
      for (const d of frame.detections ?? []) {
        if (d.contestant_id != null) seen.add(Number(d.contestant_id));
      }
    }
    return seen.size;
  }, [meta.metadata]);

  const timelineMap = meta.metadata?.contestant_timeline;

  const pinnedTimelineEntry = useMemo(() => {
    if (!pin || !timelineMap) return null;
    if (timelineMap[pin]) return timelineMap[pin];
    for (const entry of Object.values(timelineMap)) {
      if (String(entry.contestant_info.id) === pin) return entry;
    }
    return null;
  }, [pin, timelineMap]);

  const pinnedSegments = useMemo(
    () => buildAppearanceSegments(pinnedTimelineEntry?.appearances, 1.0),
    [pinnedTimelineEntry],
  );

  const pinnedPercents = useMemo(
    () => segmentsToPercents(pinnedSegments, duration),
    [pinnedSegments, duration],
  );

  const pinnedContestant = pin ? (contestantById.get(pin) ?? null) : null;
  const pinnedName = pin
    ? pinnedContestant?.nickname ||
      pinnedContestant?.name ||
      pinnedTimelineEntry?.contestant_info.nickname ||
      pinnedTimelineEntry?.contestant_info.name ||
      `#${pin}`
    : '';
  const pinnedCount =
    pinnedTimelineEntry?.total_appearances ?? pinnedTimelineEntry?.appearances.length ?? 0;

  const topQuickPin = useMemo(() => {
    if (!timelineMap) return [];
    return Object.entries(timelineMap)
      .map(([key, entry]) => ({
        id: String(entry.contestant_info.id || key),
        nickname: entry.contestant_info.nickname || entry.contestant_info.name || `#${key}`,
        count: entry.total_appearances ?? entry.appearances.length,
      }))
      .sort((a, b) => b.count - a.count || a.id.localeCompare(b.id, 'en', { numeric: true }))
      .slice(0, 6);
  }, [timelineMap]);

  const togglePlay = useCallback(() => {
    const el = canvasRef.current?.video;
    if (!el) return;
    if (el.paused) void el.play();
    else el.pause();
  }, []);

  const seek = useCallback((t: number) => {
    const el = canvasRef.current?.video;
    if (el) {
      el.currentTime = t;
      setTime(t);
    }
  }, []);

  const jumpPrevSegment = useCallback(() => {
    if (pinnedSegments.length === 0) return;
    const prev =
      [...pinnedSegments].reverse().find((seg) => seg.start < time - 0.5) ??
      pinnedSegments[pinnedSegments.length - 1];
    seek(prev.start);
  }, [pinnedSegments, time, seek]);

  const jumpNextSegment = useCallback(() => {
    if (pinnedSegments.length === 0) return;
    const next = pinnedSegments.find((seg) => seg.start > time + 0.5) ?? pinnedSegments[0];
    seek(next.start);
  }, [pinnedSegments, time, seek]);

  const handlePinnedTrackClick = useCallback(
    (e: React.MouseEvent<HTMLDivElement>) => {
      if (duration <= 0) return;
      const rect = e.currentTarget.getBoundingClientRect();
      if (rect.width <= 0) return;
      const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
      seek(ratio * duration);
    },
    [duration, seek],
  );

  const videoEl = canvasRef.current?.video ?? null;
  const rect = getVideoRenderRect(videoEl, containerRef.current);

  // Boxes are frame fractions; project them against the rendered video rect.
  const place = (bbox: [number, number, number, number]) => ({
    left: `${rect.offsetX + bbox[0] * rect.renderW}px`,
    top: `${rect.offsetY + bbox[1] * rect.renderH}px`,
    width: `${(bbox[2] - bbox[0]) * rect.renderW}px`,
    height: `${(bbox[3] - bbox[1]) * rect.renderH}px`,
  });

  const hasVideo = Boolean(video);
  // Re-attach ResizeObserver whenever the player container mounts after error/empty states.
  useEffect(() => {
    const onResize = () => forceLayout((n) => n + 1);
    const container = containerRef.current;
    const observer =
      typeof ResizeObserver !== 'undefined' && container ? new ResizeObserver(onResize) : null;
    if (observer && container) observer.observe(container);
    window.addEventListener('resize', onResize);
    return () => {
      observer?.disconnect();
      window.removeEventListener('resize', onResize);
    };
  }, [videosError, videosLoading, hasVideo]);

  const total = Math.max(96, contestants.length);
  const summary = meta.metadata?.processing_summary;
  const played = duration > 0 ? Math.max(0, Math.min(100, (time / duration) * 100)) : 0;
  const rendition = renditionLabel(video?.height);

  return (
    <div className="flex min-h-full flex-1 flex-col bg-ground">
      {/* Top Inline Reel Switcher Strip */}
      {videos.length > 0 && (
        <div
          role="navigation"
          aria-label="影片切換"
          className="flex items-center gap-2 overflow-x-auto border-b border-carbon-deep/15 bg-ground px-4 py-2.5 sm:px-14"
        >
          {videos.map((v, idx) => {
            const isCurrent = video?.id === v.id;
            return (
              <button
                key={v.id}
                type="button"
                aria-pressed={isCurrent}
                onClick={() => selectVideo(v.id)}
                className={`shrink-0 cursor-pointer whitespace-nowrap rounded border px-3 py-1 font-kai text-[13px] transition-colors ${
                  isCurrent
                    ? 'border-carbon-deep bg-carbon-deep font-bold text-paper-light'
                    : 'border-carbon-deep/20 bg-paper-light text-carbon-soft hover:border-carbon-deep/50 hover:text-carbon-deep'
                }`}
              >
                <span className="mr-1.5 font-mono text-[12px] tabular-nums">
                  {String(idx + 1).padStart(2, '0')}
                </span>
                {videoShortName(v.name)}
              </button>
            );
          })}
        </div>
      )}

      {/* Dark Theater Band */}
      <section className="bg-stage text-stage-ink">
        <div className="flex flex-col gap-5 px-4 py-5 sm:px-10 lg:flex-row lg:px-14">
          {/* Left Video Stage */}
          <div className="flex min-w-0 flex-1 flex-col gap-3.5">
            {videosError ? (
              <div
                role="alert"
                className="rounded border border-stamp/60 bg-stamp/10 px-4 py-12 text-center font-kai text-[13px] text-paper-light"
              >
                暫時讀不到影片清單，請稍後重試。
              </div>
            ) : !videosLoading && !video ? (
              <div className="rounded border border-white/15 bg-stage-panel px-4 py-14 text-center">
                <div className="font-kai text-[15px] text-stage-ink">尚未有已處理影片</div>
                <div className="mt-1 font-kai text-[13px] text-stage-muted">
                  處理完成的影片會顯示在這裡。
                </div>
              </div>
            ) : (
              <div
                ref={containerRef}
                className="relative aspect-[12/5] min-h-[180px] max-h-[max(220px,calc(100dvh-310px))] w-full overflow-hidden rounded bg-black"
              >
                {video && (
                  <VideoCanvas
                    ref={canvasRef}
                    videoSrc={`${video.stream_url}`}
                    faces={faces}
                    showAnnotations={false}
                    containerRef={containerRef}
                    onTimeUpdate={setTime}
                    onLoadedMetadata={handleLoadedMetadata}
                    onPlay={() => setPlaying(true)}
                    onPause={() => setPlaying(false)}
                    onEnded={() => setPlaying(false)}
                  />
                )}

                {showBoxes &&
                  matched.map((face, i) => {
                    const cid = String(face.contestant_id);
                    const isPinned = Boolean(pin && cid === pin);
                    const score =
                      !isFlagDecision(face) && face.match_score != null
                        ? face.match_score.toFixed(2)
                        : null;
                    const tagText = isPinned
                      ? `#${cid} ${nameOf(face)}${score ? ` · ${score}` : ''}`
                      : `${nameOf(face)}${score ? ` · ${score}` : ''}`;

                    return (
                      <div
                        key={`${cid}-${i}`}
                        className={`pointer-events-none absolute ${
                          isPinned
                            ? 'z-20 border-2 border-stamp'
                            : 'z-10 border-[1.5px] border-paper-light/85'
                        }`}
                        style={place(face.bbox)}
                      >
                        <button
                          type="button"
                          onClick={() => togglePin(cid)}
                          aria-pressed={isPinned}
                          className={`pointer-events-auto absolute -left-[1.5px] -top-7 flex h-6 cursor-pointer items-center whitespace-nowrap rounded-xs px-1.5 font-kai text-[12px] leading-none transition-colors ${
                            isPinned
                              ? 'bg-stamp font-bold text-paper-light'
                              : 'border border-white/30 bg-stage/90 text-stage-ink hover:border-paper-light hover:bg-stage'
                          }`}
                        >
                          {tagText}
                        </button>
                      </div>
                    );
                  })}
              </div>
            )}

            {video && meta.error ? (
              <div
                role="alert"
                className="rounded border border-stamp/70 bg-stamp/15 px-3 py-2 font-kai text-[13px] text-paper-light"
              >
                暫時讀不到這卷影片的辨識紀錄，請稍後重試。
              </div>
            ) : null}

            {/* Transport bar */}
            <div className="flex flex-wrap items-center gap-3 sm:flex-nowrap sm:gap-4">
              <button
                type="button"
                onClick={togglePlay}
                disabled={!video}
                aria-label={playing ? '暫停' : '播放'}
                className="flex h-10 w-10 shrink-0 cursor-pointer items-center justify-center rounded-md bg-stamp text-paper-light transition-colors hover:bg-stamp/90 disabled:cursor-not-allowed disabled:opacity-45"
              >
                {playing ? (
                  <Pause size={16} aria-hidden="true" />
                ) : (
                  <Play size={16} aria-hidden="true" />
                )}
              </button>

              <span className="shrink-0 whitespace-nowrap font-mono text-[13px] tabular-nums text-stage-ink">
                {formatMmSs(time)}{' '}
                <span className="text-stage-muted">/ {formatMmSs(duration)}</span>
              </span>

              <input
                type="range"
                min={0}
                max={duration || 0}
                step={0.1}
                value={time}
                onChange={(e) => seek(parseFloat(e.target.value))}
                style={{
                  background: `linear-gradient(to right, var(--color-stamp) ${played}%, rgba(255,255,255,0.2) ${played}%)`,
                }}
                className="h-1.5 min-w-[120px] flex-1 cursor-pointer appearance-none rounded-full [&::-moz-range-thumb]:h-3 [&::-moz-range-thumb]:w-3 [&::-moz-range-thumb]:rounded-full [&::-moz-range-thumb]:border-0 [&::-moz-range-thumb]:bg-stamp [&::-webkit-slider-thumb]:h-3 [&::-webkit-slider-thumb]:w-3 [&::-webkit-slider-thumb]:appearance-none [&::-webkit-slider-thumb]:rounded-full [&::-webkit-slider-thumb]:bg-stamp"
                aria-label="播放位置"
                aria-valuetext={formatMmSs(time)}
              />

              <button
                type="button"
                onClick={() => setShowBoxes((v) => !v)}
                aria-pressed={showBoxes}
                className={`shrink-0 cursor-pointer whitespace-nowrap rounded border px-2.5 py-1 font-kai text-[12px] transition-colors ${
                  showBoxes
                    ? 'border-white/40 bg-white/12 text-stage-ink'
                    : 'border-white/15 bg-transparent text-stage-muted hover:text-stage-ink'
                }`}
              >
                顯示臉框：{showBoxes ? '開' : '關'}
              </button>

              <span className="shrink-0 whitespace-nowrap font-mono text-[12px] tabular-nums text-stage-muted">
                {faces.length} 偵測 · {matched.length} 配對
              </span>
            </div>

            {/* Pinned Contestant Appearance Scrubber Panel */}
            {pin && (
              <div className="flex flex-col gap-2.5 rounded border border-white/15 bg-stage-panel p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => togglePin(pin)}
                      className="inline-flex cursor-pointer items-center gap-1.5 rounded border border-stamp bg-stamp px-2.5 py-1 font-kai text-[12px] font-bold text-paper-light transition-colors hover:bg-stamp/90"
                    >
                      <span className="font-mono tabular-nums">#{pin}</span>
                      <span>{pinnedName}</span>
                      <span className="font-mono tabular-nums opacity-90">({pinnedCount} 次)</span>
                      <X size={13} aria-hidden="true" />
                    </button>

                    <button
                      type="button"
                      onClick={() => openDossier(pin)}
                      className="cursor-pointer rounded border border-white/25 px-2.5 py-1 font-kai text-[12px] text-stage-ink transition-colors hover:border-paper-light hover:bg-white/10"
                    >
                      檔案 ↗
                    </button>
                  </div>

                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={jumpPrevSegment}
                      disabled={pinnedSegments.length === 0}
                      className="inline-flex cursor-pointer items-center gap-0.5 rounded border border-white/20 px-2 py-1 font-kai text-[12px] text-stage-ink transition-colors hover:border-white/50 hover:bg-white/10 disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      <ChevronLeft size={14} aria-hidden="true" />
                      上一段
                    </button>
                    <button
                      type="button"
                      onClick={jumpNextSegment}
                      disabled={pinnedSegments.length === 0}
                      className="inline-flex cursor-pointer items-center gap-0.5 rounded border border-white/20 px-2 py-1 font-kai text-[12px] text-stage-ink transition-colors hover:border-white/50 hover:bg-white/10 disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      下一段
                      <ChevronRight size={14} aria-hidden="true" />
                    </button>
                  </div>
                </div>

                {meta.loading ? (
                  <div className="font-kai text-[12px] text-stage-muted">正在調閱出場紀錄…</div>
                ) : pinnedSegments.length === 0 ? (
                  <div className="font-kai text-[12px] text-stage-muted">此參賽者未在本卷出現</div>
                ) : (
                  <div
                    role="slider"
                    tabIndex={duration > 0 ? 0 : -1}
                    aria-label={`${pinnedName} 出場時段`}
                    aria-valuemin={0}
                    aria-valuemax={Math.round(duration)}
                    aria-valuenow={Math.round(time)}
                    aria-valuetext={formatMmSs(time)}
                    onClick={handlePinnedTrackClick}
                    onKeyDown={(e) => {
                      if (e.key === 'ArrowLeft') {
                        e.preventDefault();
                        jumpPrevSegment();
                      } else if (e.key === 'ArrowRight') {
                        e.preventDefault();
                        jumpNextSegment();
                      }
                    }}
                    className="relative h-2.5 w-full cursor-pointer overflow-hidden rounded-xs bg-white/15"
                  >
                    {pinnedPercents.map((bar, idx) => (
                      <div
                        key={idx}
                        className="absolute top-0 h-full bg-stamp"
                        style={{ left: `${bar.left}%`, width: `${bar.width}%` }}
                      />
                    ))}
                    <div
                      className="pointer-events-none absolute top-0 z-10 h-full w-0.5 bg-paper-light"
                      style={{ left: `${played}%` }}
                    />
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Right Context Drawer */}
          <aside className="flex shrink-0 flex-col overflow-hidden rounded border border-white/15 bg-stage-panel lg:max-h-[max(360px,calc(100dvh-180px))] lg:w-[380px]">
            <div className="grid shrink-0 grid-cols-2 border-b border-white/15">
              <button
                type="button"
                onClick={() => setDrawerTab('frame')}
                aria-pressed={drawerTab === 'frame'}
                className={`relative cursor-pointer px-3 py-2.5 font-kai text-[13px] transition-colors ${
                  drawerTab === 'frame'
                    ? 'font-bold text-stage-ink'
                    : 'text-stage-muted hover:text-stage-ink'
                }`}
              >
                畫面中{' '}
                <span className="ml-1 font-mono text-[12px] tabular-nums">{matched.length}</span>
                {drawerTab === 'frame' && (
                  <span className="absolute inset-x-0 bottom-0 h-0.5 bg-stamp" />
                )}
              </button>
              <button
                type="button"
                onClick={() => setDrawerTab('queue')}
                aria-pressed={drawerTab === 'queue'}
                className={`relative cursor-pointer px-3 py-2.5 font-kai text-[13px] transition-colors ${
                  drawerTab === 'queue'
                    ? 'font-bold text-stage-ink'
                    : 'text-stage-muted hover:text-stage-ink'
                }`}
              >
                待播登場{' '}
                <span className="ml-1 font-mono text-[12px] tabular-nums">{queue.length}</span>
                {drawerTab === 'queue' && (
                  <span className="absolute inset-x-0 bottom-0 h-0.5 bg-stamp" />
                )}
              </button>
            </div>

            <div className="flex flex-1 flex-col gap-2.5 overflow-y-auto p-3">
              {drawerTab === 'frame' ? (
                <>
                  {matched.length > 0 ? (
                    matched.map((face, i) => {
                      const cid = String(face.contestant_id);
                      return (
                        <InFrameCard
                          key={`${cid}-${i}`}
                          face={face}
                          contestant={contestantById.get(cid) ?? null}
                          isPinned={Boolean(pin && cid === pin)}
                          videoEl={videoEl}
                          playing={playing}
                          onTogglePin={togglePin}
                          onOpenDossier={openDossier}
                        />
                      );
                    })
                  ) : (
                    <div className="py-6 text-center font-kai text-[13px] text-stage-muted">
                      {videosLoading || meta.loading
                        ? '正在調閱辨識紀錄…'
                        : videosError || meta.error
                          ? '暫時讀不到辨識紀錄。'
                          : '這一格沒有辨識到參賽者'}
                    </div>
                  )}

                  {matched.length <= 3 && queue.length > 0 && (
                    <div className="mt-1 flex flex-col gap-2 border-t border-white/12 pt-3">
                      <div className="flex items-center justify-between">
                        <span className="font-kai text-[12px] text-stage-muted">待播登場</span>
                        <button
                          type="button"
                          onClick={() => setDrawerTab('queue')}
                          className="cursor-pointer font-kai text-[12px] text-stage-muted hover:text-stage-ink"
                        >
                          查看全部 →
                        </button>
                      </div>
                      {queue.slice(0, 3).map((entry) => (
                        <UpcomingRow
                          key={`sub-${entry.contestantId}-${entry.at}`}
                          entry={entry}
                          contestant={contestantById.get(String(entry.contestantId)) ?? null}
                          video={video}
                          onSeek={seek}
                        />
                      ))}
                    </div>
                  )}
                </>
              ) : queue.length > 0 ? (
                queue.map((entry) => (
                  <UpcomingRow
                    key={`${entry.contestantId}-${entry.at}`}
                    entry={entry}
                    contestant={contestantById.get(String(entry.contestantId)) ?? null}
                    video={video}
                    onSeek={seek}
                  />
                ))
              ) : (
                <div className="py-6 text-center font-kai text-[13px] text-stage-muted">
                  {videosLoading || meta.loading
                    ? '正在調閱出場紀錄…'
                    : videosError || meta.error
                      ? '暫時讀不到出場紀錄。'
                      : '本片再無新的出場紀錄。'}
                </div>
              )}
            </div>
          </aside>
        </div>
      </section>

      {/* Light Paper Reel Footer */}
      <footer className="flex flex-col gap-4 border-t border-carbon-deep/15 bg-ground px-4 py-5 sm:px-14">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex min-w-0 flex-col gap-1">
            <h1 className="font-serif text-[22px] font-bold leading-snug text-carbon-deep">
              {video ? reelHeading(video.name) : '放映室'}
            </h1>
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[12px] tabular-nums text-carbon-soft">
              <span>
                影格 {summary?.frames_processed.toLocaleString('en-US') ?? '—'} · 偵測{' '}
                {summary?.total_faces_detected.toLocaleString('en-US') ?? '—'} · 辨識{' '}
                {summary?.total_recognitions.toLocaleString('en-US') ?? '—'} · 本卷出場 {coverage} /{' '}
                {total} 位
              </span>
              {rendition ? <Stamp tone="muted">{rendition}</Stamp> : null}
            </div>
          </div>

          <button
            type="button"
            aria-expanded={timelineOpen}
            onClick={() => setTimelineOpen((v) => !v)}
            className="inline-flex shrink-0 cursor-pointer items-center gap-1.5 rounded border border-carbon-deep/25 bg-paper-light px-3 py-1.5 font-kai text-[13px] text-carbon-deep transition-colors hover:border-carbon-deep"
          >
            {timelineOpen ? '收合全體時間軸' : '展開全體時間軸'}
            {timelineOpen ? (
              <ChevronUp size={15} aria-hidden="true" />
            ) : (
              <ChevronDown size={15} aria-hidden="true" />
            )}
          </button>
        </div>

        {/* Quick-pin contestant chips */}
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            aria-pressed={!pin}
            onClick={() => {
              if (pin) togglePin(pin);
            }}
            className={`cursor-pointer rounded-full border px-3 py-1 font-kai text-[12px] transition-colors ${
              !pin
                ? 'border-carbon-deep bg-carbon-deep font-bold text-paper-light'
                : 'border-carbon-deep/20 bg-paper-light text-carbon-soft hover:border-carbon-deep/50 hover:text-carbon-deep'
            }`}
          >
            全部 {coverage} 人
          </button>

          {topQuickPin.map((item) => {
            const isPinned = pin === item.id;
            return (
              <button
                key={item.id}
                type="button"
                aria-pressed={isPinned}
                onClick={() => togglePin(item.id)}
                className={`cursor-pointer rounded-full border px-3 py-1 font-kai text-[12px] transition-colors ${
                  isPinned
                    ? 'border-stamp bg-stamp font-bold text-paper-light'
                    : 'border-carbon-deep/20 bg-paper-light text-carbon-deep hover:border-stamp hover:text-stamp'
                }`}
              >
                {item.nickname}{' '}
                <span
                  className={`font-mono text-[12px] tabular-nums ${
                    isPinned ? 'text-paper-light/90' : 'text-ink-muted'
                  }`}
                >
                  {item.count}
                </span>
              </button>
            );
          })}
        </div>

        {timelineOpen && timelineMap && (
          <div className="border-t border-carbon-deep/15 pt-4">
            <ContestantTimeline
              contestantTimeline={timelineMap}
              duration={duration}
              currentTime={time}
              activeContestantId={pin}
              onSelectContestant={togglePin}
              onSeek={seek}
            />
          </div>
        )}
      </footer>
    </div>
  );
}
