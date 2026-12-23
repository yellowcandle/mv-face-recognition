import { useState, useMemo, useCallback, useEffect, useRef } from 'react';
import { Link } from 'react-router';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Search } from 'lucide-react';
import {
  BAND_CUTOFFS,
  AdminErrorNotice,
  BAND_STAMP,
  Button,
  Masthead,
  Stamp,
  adminFetch,
  adminPlayerHref,
  assertOk,
  bandFor,
  flagScore,
  formatMmSs,
  rulerPercent,
  isSessionExpired,
  useContestants,
  useFlaggedFaces,
  useVideos,
  videoShortName,
} from '@mv/shared';
import type { Band, FlaggedFace, Contestant, FrameData, VideoMetadata } from '@mv/shared';

/** The pipeline's acceptance threshold: a score below it is not called a match. */
const ACCEPTANCE_THRESHOLD = BAND_CUTOFFS.medium;

/**
 * DET and the context strip for one flag. The flag record (`GET /api/faces/flagged`) carries
 * neither a det_score nor a frame number — only video_id, timestamp and bbox — so both are
 * recovered from the video's dense metadata (`GET /api/videos/metadata/dense/{id}`):
 * - the floor frame is the last processed frame at or before the flag's timestamp (the same
 *   floor rule `/api/faces/detect` and the player use, which is where the flagged bbox came from);
 * - DET is the det_score of the floor frame's detection whose bbox equals the flag's bbox.
 *   No exact match (or metadata from before detections were stored) → null, never estimated;
 * - the strip is the two processed frames either side of the floor frame. A slot past either end
 *   of the video is null.
 */
function flagContext(meta: VideoMetadata | undefined, face: FlaggedFace) {
  const frames = [...(meta?.frame_data ?? [])].sort((a, b) => a.timestamp - b.timestamp);
  let i = -1;
  while (i + 1 < frames.length && frames[i + 1].timestamp <= face.timestamp) i++;
  const bbox = face.bbox;
  const sameBox = (b: number[] | undefined) =>
    !!bbox && !!b && b.length === 4 && b.every((v, j) => Math.abs(v - bbox[j]) < 1e-6);
  const det =
    i >= 0 ? (frames[i].detections?.find((d) => sameBox(d.bbox))?.det_score ?? null) : null;
  const strip: (FrameData | null)[] = [-2, -1, 0, 1, 2].map((o) =>
    i >= 0 ? (frames[i + o] ?? null) : null,
  );
  return { det, strip };
}

const STATUS_WORD: Record<FlaggedFace['status'], string> = {
  pending: '待核',
  accepted: '已核對',
  rejected: '作廢',
};

const STATUS_TABS: FlaggedFace['status'][] = ['pending', 'accepted', 'rejected'];
const TRAY_PAGE_SIZE = 200;

/**
 * 待核 — the flag queue beside the sheet being decided: what the system saw against who it was
 * filed as, then a stamp.
 */
export function Flagging() {
  const queryClient = useQueryClient();
  const { data: flaggedFaces = [], isLoading, error, refetch } = useFlaggedFaces();
  const { data: contestants = [] } = useContestants();

  const [statusFilter, setStatusFilter] = useState<'all' | FlaggedFace['status']>('pending');
  const [videoFilter, setVideoFilter] = useState('');
  const [bandFilter, setBandFilter] = useState<'all' | Band>('all');
  const [visibleCount, setVisibleCount] = useState(TRAY_PAGE_SIZE);
  const [selected, setSelected] = useState<Set<string>>(new Set());

  useEffect(() => {
    setVisibleCount(TRAY_PAGE_SIZE);
  }, [statusFilter, videoFilter, bandFilter]);
  const [focusedId, setFocusedId] = useState<string | null>(null);
  const [reassignQuery, setReassignQuery] = useState('');
  const [reassignActiveIndex, setReassignActiveIndex] = useState(0);
  const [reassignOpen, setReassignOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  // The last failed write (ApiError with the server's detail, or an expired session) and the last
  // successful stamp word. Both render above the tray so they survive the slip being filtered out.
  const [writeError, setWriteError] = useState<unknown>(null);
  const [notice, setNotice] = useState('');
  // The most recent single decision, the only one 復原 can target. Cleared by any other write
  // (bulk, 改派, undo itself) so the affordance never reverts an older slip by surprise.
  const [lastDecision, setLastDecision] = useState<{
    id: string;
    status: 'accepted' | 'rejected';
  } | null>(null);

  const uniqueVideos = useMemo(
    () => [...new Set(flaggedFaces.map((f) => f.video_id))],
    [flaggedFaces],
  );

  const filtered = useMemo(
    () =>
      flaggedFaces.filter((f) => {
        if (statusFilter !== 'all' && f.status !== statusFilter) return false;
        if (videoFilter && f.video_id !== videoFilter) return false;
        if (bandFilter !== 'all') {
          // A flag with no score has no band, so only 全部 shows it.
          const score = flagScore(f.confidence);
          if (score == null || bandFor(score) !== bandFilter) return false;
        }
        return true;
      }),
    [flaggedFaces, statusFilter, videoFilter, bandFilter],
  );

  const focused = useMemo(
    () => filtered.find((f) => f.id === focusedId) ?? filtered[0] ?? null,
    [filtered, focusedId],
  );

  // Reset the reassign picker whenever the focused slip (or its filing) changes.
  const focusedKey = focused ? `${focused.id}:${focused.contestant_id}` : '';
  useEffect(() => {
    setReassignQuery('');
    setReassignActiveIndex(0);
    setReassignOpen(false);
  }, [focusedKey]);

  const { data: videos = [] } = useVideos('', { includeTests: true });
  // Same key and endpoint as Labelling, so the two pages share one cached copy.
  const { data: denseMetadata } = useQuery<VideoMetadata>({
    queryKey: ['dense-metadata', focused?.video_id],
    enabled: !!focused,
    queryFn: async () => {
      const res = await fetch(
        `/api/videos/metadata/dense/${encodeURIComponent(focused?.video_id ?? '')}`,
      );
      if (!res.ok) throw new Error(`Failed to load metadata: HTTP ${res.status}`);
      return (await res.json()) as VideoMetadata;
    },
    staleTime: 5 * 60 * 1000,
  });
  const context = useMemo(
    () => (focused ? flagContext(denseMetadata, focused) : { det: null, strip: [] }),
    [denseMetadata, focused],
  );
  const streamUrl = videos.find((v) => v.id === focused?.video_id)?.stream_url;

  const reassignInputRef = useRef<HTMLInputElement>(null);
  const trayRef = useRef<HTMLDivElement>(null);

  const reassignHits = useMemo(() => {
    const list = (contestants as Contestant[]).filter(
      (c) => !focused || Number(c.id) !== focused.contestant_id,
    );
    const needle = reassignQuery.trim().toLowerCase();
    if (!needle) return list;
    return list.filter(
      (c) =>
        String(c.id).startsWith(needle) ||
        (c.nickname ?? '').toLowerCase().includes(needle) ||
        (c.name ?? '').toLowerCase().includes(needle),
    );
  }, [contestants, focused, reassignQuery]);

  useEffect(() => {
    setReassignActiveIndex(0);
  }, [reassignQuery, reassignOpen]);

  function focusSlip(nextId: string) {
    const nextIndex = filtered.findIndex((f) => f.id === nextId);
    if (nextIndex >= visibleCount) setVisibleCount(nextIndex + 1);
    setFocusedId(nextId);
  }

  function goNext() {
    if (!focused) return;
    const next = filtered[filtered.findIndex((f) => f.id === focused.id) + 1];
    if (next) focusSlip(next.id);
  }

  function openReassign() {
    setReassignQuery('');
    setReassignActiveIndex(0);
    setReassignOpen(true);
    reassignInputRef.current?.focus();
  }

  // The picker mounts on open, so a first open has to focus it after the render.
  useEffect(() => {
    if (reassignOpen) reassignInputRef.current?.focus();
  }, [reassignOpen]);
  /**
   * 作廢 is destructive and only the latest single decision can be undone, so it always asks
   * first and says how many slips the press will void. Bulk has no undo — the prompt says so.
   */
  function confirmReject(count: number, bulk = false): boolean {
    if (count === 0) return false;
    return window.confirm(
      bulk
        ? `確定作廢 ${count} 張待核紀錄？批量作廢沒有復原。`
        : `確定作廢 ${count} 張待核紀錄？作廢後可從上方提示復原。`,
    );
  }

  /** Tray/sheet 作廢: confirm, then drive the same single-decision primitive. */
  function rejectOne(faceId: string) {
    if (!confirmReject(1)) return;
    void applyStatus(faceId, 'rejected');
  }

  function nextPendingAfter(currentId: string): FlaggedFace | undefined {
    const i = filtered.findIndex((f) => f.id === currentId);
    if (i < 0) return filtered.find((f) => f.status === 'pending');
    return (
      filtered.slice(i + 1).find((f) => f.status === 'pending') ??
      (i > 0 ? filtered.slice(0, i).find((f) => f.status === 'pending') : undefined)
    );
  }

  async function decideFocused(status: 'accepted' | 'rejected') {
    if (!focused || focused.status !== 'pending') return;
    if (status === 'rejected' && !confirmReject(1)) return;
    const next = nextPendingAfter(focused.id);
    // A rejected write keeps the slip under the stamps, so 1/2 retries it instead of skipping it.
    if (!(await applyStatus(focused.id, status))) return;
    if (next) focusSlip(next.id);
  }

  // Keyboard: 1 蓋印 / 2 作廢 / 3 改派 / ↓ 下一張. Silent while typing in a field or while any
  // modal is open (FlagDialog renders role="dialog" aria-modal="true"). Re-bound each render so
  // the handler always sees the current slip; removed on unmount.
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.metaKey || e.ctrlKey || e.altKey || e.repeat) return;
      const target = e.target as HTMLElement | null;
      if (
        target?.closest?.(
          'input, textarea, select, [contenteditable]:not([contenteditable="false"])',
        )
      )
        return;
      if (document.querySelector('[role="dialog"], [aria-modal="true"], dialog[open]')) return;
      if (!focused) return;
      if (e.key === '1' || e.key === '2') {
        e.preventDefault();
        void decideFocused(e.key === '1' ? 'accepted' : 'rejected');
      } else if (e.key === '3') {
        e.preventDefault();
        openReassign();
      } else if (e.key === 'ArrowDown') {
        e.preventDefault();
        goNext();
      }
    }
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  // Keep the focused slip in view as the keyboard walks the tray.
  useEffect(() => {
    if (!focused) return;
    trayRef.current
      ?.querySelector(`[data-slip="${CSS.escape(focused.id)}"]`)
      ?.scrollIntoView({ block: 'nearest' });
  }, [focused?.id]);

  const contestantOf = useCallback(
    (id: number): Contestant | undefined =>
      (contestants as Contestant[]).find((c) => Number(c.id) === id),
    [contestants],
  );

  /** One PATCH. A non-2xx throws — ApiError with the server's `.detail`, or SessionExpiredError. */
  async function updateFaceStatus(
    faceId: string,
    status: 'pending' | 'accepted' | 'rejected',
  ): Promise<void> {
    const res = await adminFetch(`/admin/api/faces/flagged/${faceId}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ status }),
    });
    await assertOk(res);
  }

  /** A decision changes what the detection reads serve, so their cached copies go too. */
  function refreshAfterDecision() {
    for (const queryKey of [
      ['flaggedFaces'],
      ['dense-metadata'],
      ['video-metadata'],
      ['recognition-results'],
    ]) {
      void queryClient.invalidateQueries({ queryKey });
    }
  }

  /**
   * A single decision with its feedback: true only when the write landed, so the caller can hold
   * the slip where it is on failure. The write itself never refreshes — this path refreshes once,
   * and bulk drives the same primitive and refreshes once for the whole run.
   */
  async function applyStatus(faceId: string, status: 'accepted' | 'rejected'): Promise<boolean> {
    setWriteError(null);
    setNotice('');
    setLastDecision(null);
    try {
      await updateFaceStatus(faceId, status);
    } catch (e) {
      setWriteError(e);
      return false;
    }
    const word = status === 'accepted' ? '已核對' : '已作廢';
    setNotice(word);
    setLastDecision({ id: faceId, status });
    refreshAfterDecision();
    return true;
  }

  /** 復原 the latest single decision: the same PATCH back to 待核. */
  async function undoLastDecision() {
    if (!lastDecision) return;
    const { id } = lastDecision;
    setWriteError(null);
    setNotice('');
    try {
      await updateFaceStatus(id, 'pending');
    } catch (e) {
      setWriteError(e);
      return;
    }
    setLastDecision(null);
    setNotice('已復原 · 待核');
    // Keep the slip under the sheet so it can be decided again.
    setFocusedId(id);
    refreshAfterDecision();
  }

  /**
   * The same primitive once per selected slip, so a failure is counted, not swallowed: the failed
   * ids stay selected, an expired session stops the run and keeps the untouched ids too, and the
   * queue is invalidated once instead of once per row.
   */
  async function bulkUpdateStatus(status: 'accepted' | 'rejected') {
    if (selected.size === 0) return;
    setBusy(true);
    setWriteError(null);
    setNotice('');
    setLastDecision(null);
    const ids = [...selected];
    const failed = new Set<string>();
    let done = 0;
    let failure: unknown = null;
    try {
      for (let i = 0; i < ids.length; i++) {
        try {
          await updateFaceStatus(ids[i], status);
          done++;
        } catch (e) {
          failed.add(ids[i]);
          failure = e;
          if (isSessionExpired(e)) {
            for (const rest of ids.slice(i + 1)) failed.add(rest);
            break;
          }
        }
      }
    } finally {
      setBusy(false);
      refreshAfterDecision();
    }
    setSelected(failed);
    setWriteError(failure);
    const word = status === 'accepted' ? '已核對' : '已作廢';
    setNotice(failed.size > 0 ? `${word} ${done} 張 · ${failed.size} 失敗` : `${word} ${done} 張`);
  }

  async function reassignFace(targetContestantId: string, andAccept = false) {
    if (!focused || !targetContestantId) return;
    if (targetContestantId === String(focused.contestant_id) && !andAccept) return;
    const nextPending = nextPendingAfter(focused.id);
    setBusy(true);
    setWriteError(null);
    setNotice('');
    setLastDecision(null);
    try {
      if (targetContestantId !== String(focused.contestant_id)) {
        const res = await adminFetch('/admin/api/faces/flag/update', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            face_id: focused.id,
            contestant_id: Number(targetContestantId),
          }),
        });
        await assertOk(res);
      }
      if (andAccept) {
        await updateFaceStatus(focused.id, 'accepted');
      }
    } catch (e) {
      setWriteError(e);
      return;
    } finally {
      setBusy(false);
    }
    setReassignOpen(false);
    setReassignQuery('');
    setNotice(
      andAccept
        ? `已改派並蓋印 · #${targetContestantId}`
        : `已改派回待核 · SLIP ${String(focused.id).slice(-4).toUpperCase()}`,
    );
    refreshAfterDecision();
    if (andAccept && nextPending) focusSlip(nextPending.id);
  }

  function toggleSelection(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  const counts: Record<'all' | FlaggedFace['status'], number> = {
    pending: flaggedFaces.filter((f) => f.status === 'pending').length,
    accepted: flaggedFaces.filter((f) => f.status === 'accepted').length,
    rejected: flaggedFaces.filter((f) => f.status === 'rejected').length,
    all: flaggedFaces.length,
  };

  const focusedContestant = focused ? contestantOf(focused.contestant_id) : undefined;
  const lowEnd = rulerPercent(BAND_CUTOFFS.medium);
  const midWidth = rulerPercent(BAND_CUTOFFS.high) - lowEnd;

  return (
    <div className="flex h-full min-h-0 flex-1 flex-row max-lg:h-auto max-lg:flex-none max-lg:flex-col">
      {/* Tray */}
      <div className="flex w-[392px] shrink-0 flex-col border-r border-carbon-deep/13 max-lg:w-full max-lg:border-r-0 max-lg:border-b">
        <div className="flex flex-col gap-4 px-4 pt-8 sm:px-5">
          <Masthead title="待核" hint="核對系統標記的人臉" align="center">
            <Button
              className="max-sm:h-11"
              size="sm"
              onClick={() => void queryClient.invalidateQueries({ queryKey: ['flaggedFaces'] })}
            >
              重新調閱
            </Button>
          </Masthead>

          <div className="flex flex-row gap-5 border-b border-carbon-deep/13">
            {[...STATUS_TABS, 'all' as const].map((tab) => {
              const active = statusFilter === tab;
              return (
                <button
                  key={tab}
                  type="button"
                  aria-pressed={active}
                  onClick={() => setStatusFilter(tab)}
                  className={`-mb-px flex flex-row items-end gap-1 border-b-2 pb-2 font-kai text-[14px] ${
                    active
                      ? 'border-stamp font-bold text-carbon-deep'
                      : 'border-transparent text-carbon-soft hover:text-carbon-deep'
                  }`}
                >
                  {tab === 'all' ? '全部' : STATUS_WORD[tab]}
                  <span
                    className={`font-mono text-[12px] font-normal tabular-nums ${
                      active ? 'text-stamp' : 'text-ink-muted'
                    }`}
                  >
                    {counts[tab]}
                  </span>
                </button>
              );
            })}
          </div>

          <div className="flex flex-row gap-2">
            <Filter
              label="分級"
              value={bandFilter}
              onChange={(v) => setBandFilter(v as typeof bandFilter)}
              options={[
                ['all', '全部分級'],
                ['high', BAND_STAMP.high.word],
                ['medium', BAND_STAMP.medium.word],
                ['low', BAND_STAMP.low.word],
              ]}
            />
            <Filter
              label="影片"
              value={videoFilter}
              onChange={setVideoFilter}
              options={[
                ['', '全部影片'],
                ...uniqueVideos.map((v) => [v, videoShortName(v)] as [string, string]),
              ]}
            />
          </div>

          {selected.size > 0 && (
            <div className="flex flex-row flex-wrap items-center gap-2">
              <span className="flex-1 font-kai text-[13px] text-carbon-soft">
                已選 <span className="font-mono tabular-nums">{selected.size}</span>
              </span>
              <Button
                className="max-sm:h-11"
                size="sm"
                variant="primary"
                disabled={busy}
                onClick={() => bulkUpdateStatus('accepted')}
              >
                全部蓋印
              </Button>
              <Button
                className="max-sm:h-11"
                size="sm"
                disabled={busy}
                onClick={() => {
                  if (confirmReject(selected.size, true)) void bulkUpdateStatus('rejected');
                }}
              >
                全部作廢
              </Button>
              <Button
                className="max-sm:h-11"
                size="sm"
                variant="ghost"
                onClick={() => setSelected(new Set())}
              >
                取消
              </Button>
            </div>
          )}
        </div>

        {isLoading ? (
          <div className="py-16 text-center font-kai text-[13px] text-carbon-soft">正在調閱…</div>
        ) : error ? (
          <div className="mx-4 mt-4 sm:mx-5">
            <AdminErrorNotice error={error} label="讀不到待核紀錄" onRetry={() => void refetch()} />
          </div>
        ) : filtered.length === 0 ? (
          <div className="px-4 py-14 text-center sm:px-5">
            <div className="font-serif text-[20px] text-carbon-deep">這一疊是空的</div>
            <div className="mt-1 font-kai text-[13px] text-ink-muted">
              {statusFilter === 'pending' && flaggedFaces.length > 0
                ? '沒有待核紀錄。其他狀態仍有紀錄可以查看。'
                : '沒有符合目前條件的待核紀錄。'}
            </div>
            <div className="mt-5 flex flex-row flex-wrap justify-center gap-2">
              {statusFilter !== 'all' && flaggedFaces.length > 0 ? (
                <button
                  type="button"
                  onClick={() => {
                    setStatusFilter('all');
                    setVideoFilter('');
                    setBandFilter('all');
                  }}
                  className="h-9 rounded-md border border-stamp px-3 font-kai text-[13px] text-stamp hover:bg-stamp/5 max-sm:h-11"
                >
                  看全部 {flaggedFaces.length} 張
                </button>
              ) : null}
              {videoFilter !== '' || bandFilter !== 'all' ? (
                <button
                  type="button"
                  onClick={() => {
                    setVideoFilter('');
                    setBandFilter('all');
                  }}
                  className="h-9 rounded-md border border-carbon-deep/33 px-3 font-kai text-[13px] text-carbon-soft hover:bg-tint max-sm:h-11"
                >
                  清除篩選
                </button>
              ) : null}
            </div>
          </div>
        ) : (
          <div
            ref={trayRef}
            className="flex min-h-0 flex-1 flex-col gap-0.5 overflow-y-auto p-3 max-lg:max-h-[50vh]"
          >
            {filtered.slice(0, visibleCount).map((face) => {
              const isFocused = focused?.id === face.id;
              const c = contestantOf(face.contestant_id);
              const isPending = face.status === 'pending';
              return (
                <div
                  key={face.id}
                  data-slip={face.id}
                  onClick={() => setFocusedId(face.id)}
                  role="button"
                  tabIndex={isFocused ? 0 : -1}
                  aria-current={isFocused ? 'true' : undefined}
                  onKeyDown={(e) => {
                    // Only the row itself: Enter/Space inside the checkbox or a stamp stays theirs.
                    if (e.target !== e.currentTarget) return;
                    if (e.key === 'Enter' || e.key === ' ' || e.key === 'Spacebar') {
                      e.preventDefault();
                      setFocusedId(face.id);
                      return;
                    }
                    // Arrow keys walk the tray and carry focus with the roving tab stop; the
                    // window-level ↓ 下一張 handler is kept for focus outside the tray.
                    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
                      const rows = [
                        ...(trayRef.current?.querySelectorAll<HTMLElement>('[data-slip]') ?? []),
                      ];
                      const at = rows.indexOf(e.currentTarget);
                      const next = rows[at + (e.key === 'ArrowDown' ? 1 : -1)];
                      if (next) {
                        e.preventDefault();
                        e.stopPropagation();
                        setFocusedId(next.dataset.slip ?? null);
                        next.focus();
                      }
                    }
                  }}
                  className={`group relative flex h-16 shrink-0 cursor-pointer flex-row items-center gap-2.5 rounded-md px-2 ${
                    isFocused ? 'bg-tint' : 'hover:bg-tint/50'
                  }`}
                >
                  {isFocused ? (
                    <span
                      aria-hidden="true"
                      className="absolute bottom-2 left-0 top-2 w-[2px] bg-stamp"
                    />
                  ) : null}
                  <input
                    type="checkbox"
                    checked={selected.has(face.id)}
                    onChange={() => toggleSelection(face.id)}
                    onClick={(e) => e.stopPropagation()}
                    className="h-4 w-4 shrink-0 cursor-pointer accent-stamp max-sm:h-5 max-sm:w-5"
                    aria-label={`選取 ${c?.nickname ?? `#${face.contestant_id}`} ${formatMmSs(face.timestamp)}`}
                  />
                  <div className="h-12 w-12 shrink-0 overflow-hidden rounded bg-tint">
                    {face.thumbnail && (
                      <img src={face.thumbnail} alt="" className="h-full w-full object-cover" />
                    )}
                  </div>
                  <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                    <div className="flex flex-row items-baseline gap-1.5">
                      <span
                        className={`truncate font-kai text-[15px] text-carbon-deep ${
                          isFocused ? 'font-bold' : ''
                        }`}
                      >
                        {c?.nickname ?? `#${face.contestant_id}`}
                      </span>
                      <span className="shrink-0 font-mono text-[12px] text-ink-muted">
                        #{face.contestant_id}
                      </span>
                    </div>
                    <span className="truncate font-mono text-[12px] text-ink-muted">
                      {formatMmSs(face.timestamp)} · {videoShortName(face.video_id)}
                    </span>
                  </div>
                  {!isPending && <Stamp tilt>{STATUS_WORD[face.status]}</Stamp>}
                  {/* Score and actions share one grid cell, so swapping them never reflows the row. */}
                  <div className="grid shrink-0 items-center justify-items-end">
                    <div
                      className={`col-start-1 row-start-1 flex flex-col items-end gap-1 ${
                        !isPending
                          ? ''
                          : isFocused
                            ? 'opacity-0'
                            : 'group-focus-within:opacity-0 group-hover:opacity-0'
                      }`}
                    >
                      {flagScore(face.confidence) != null && (
                        <>
                          <span
                            title="被標記偵測的配對分數（標記本身不帶分數）"
                            className="font-mono text-[14px] tabular-nums text-carbon-deep"
                          >
                            {flagScore(face.confidence)?.toFixed(2)}
                          </span>
                          <Stamp band={bandFor(flagScore(face.confidence) ?? 0)} />
                        </>
                      )}
                    </div>
                    {isPending && (
                      // Opacity, not display:none, keeps these in the tab order. Hidden ones ignore
                      // pointers, so a touch tap can't hit an invisible 蓋印.
                      <div
                        className={`col-start-1 row-start-1 flex flex-row gap-1 ${
                          isFocused
                            ? ''
                            : 'pointer-events-none opacity-0 group-focus-within:pointer-events-auto group-focus-within:opacity-100 group-hover:pointer-events-auto group-hover:opacity-100'
                        }`}
                      >
                        <RowAction
                          label="蓋印"
                          onClick={() => void applyStatus(face.id, 'accepted')}
                        />
                        <RowAction label="作廢" onClick={() => rejectOne(face.id)} />
                      </div>
                    )}
                  </div>
                </div>
              );
            })}
            {visibleCount < filtered.length && (
              <div className="flex justify-center py-2">
                <Button
                  variant="secondary"
                  size="sm"
                  className="max-sm:h-11"
                  onClick={() => setVisibleCount((n) => n + TRAY_PAGE_SIZE)}
                >
                  再顯示 {Math.min(TRAY_PAGE_SIZE, filtered.length - visibleCount)} 張（尚餘{' '}
                  {filtered.length - visibleCount}）
                </Button>
              </div>
            )}
          </div>
        )}

        {/* Every write reports here: the server's reason on failure, the stamp word on success.
            The line stays mounted so `aria-live` announces each change, and sits under the tray so
            it survives the slip being filtered out without pushing the rows. */}
        <div className="mt-auto flex shrink-0 flex-col gap-1 px-4 pb-3 pt-1 sm:px-5">
          {writeError ? <AdminErrorNotice error={writeError} label="寫入失敗" /> : null}
          <p aria-live="polite" className="min-h-[18px] font-kai text-[13px] text-carbon-soft">
            {notice}
            {lastDecision ? (
              <>
                {notice ? ' · ' : ''}
                <button
                  type="button"
                  onClick={() => void undoLastDecision()}
                  title={`復原 SLIP ${String(lastDecision.id).slice(-4).toUpperCase()} 回待核`}
                  className="rounded-md font-kai text-[13px] text-stamp hover:underline"
                >
                  復原
                </button>
              </>
            ) : null}
          </p>
        </div>
      </div>

      {/* Review sheet */}
      <div className="flex min-w-0 flex-1 flex-col gap-5 overflow-y-auto px-4 pb-6 pt-8 sm:px-8">
        {focused ? (
          <>
            <div className="flex shrink-0 flex-col gap-1">
              <div className="flex flex-row flex-wrap items-end justify-between gap-x-6 gap-y-1">
                <div className="flex min-w-0 flex-row items-end gap-2.5">
                  <h2 className="truncate font-serif text-[32px] font-semibold leading-tight text-carbon-deep">
                    {focusedContestant?.nickname ?? `#${focused.contestant_id}`}
                  </h2>
                  <span className="shrink-0 pb-1 font-kai text-[14px] text-carbon-soft">
                    {focusedContestant?.name ?? '—'} · 編號 {focused.contestant_id}
                  </span>
                </div>
                <span className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1 pb-1 font-mono text-[12px] text-ink-muted">
                  <span>
                    {formatMmSs(focused.timestamp)} · {videoShortName(focused.video_id)}
                    {context.strip[2] ? ` · 第 ${context.strip[2].frame_number} 格` : ''}
                  </span>
                  <Link
                    to={adminPlayerHref({
                      videoId: focused.video_id,
                      timestamp: focused.timestamp,
                    })}
                    className="font-kai text-[12px] font-semibold text-stamp hover:underline"
                  >
                    在播放開啟 →
                  </Link>
                </span>
              </div>
              {focused.user_label && (
                <p className="truncate font-kai text-[13px] text-ink-muted">{focused.user_label}</p>
              )}
            </div>

            {/* 畫面偵測 against 參考相. The only reference route serves the contestant's first
                photo by filename: no endpoint ranks references for a flag, hence 未按相似度排序. */}
            <div className="flex min-h-[260px] max-h-[428px] flex-[1_1_428px] flex-row gap-4 max-sm:max-h-[300px] max-sm:gap-3">
              <div className="flex min-w-0 flex-1 flex-col gap-2">
                <div className="relative min-h-0 flex-1 overflow-hidden rounded bg-carbon-deep">
                  {focused.thumbnail ? (
                    <img
                      src={focused.thumbnail}
                      alt="被標記的人臉"
                      className="absolute inset-0 h-full w-full object-cover"
                    />
                  ) : (
                    <div className="flex h-full items-center justify-center font-kai text-[13px] text-paper-light">
                      沒有縮圖
                    </div>
                  )}
                </div>
                <div className="flex flex-row justify-between max-sm:flex-col">
                  <span className="font-kai text-[14px] text-carbon">畫面偵測</span>
                  <span className="font-kai text-[12px] text-ink-muted">
                    檢出分數{' '}
                    <span className="font-mono tabular-nums">
                      {context.det == null ? '無資料' : context.det.toFixed(2)}
                    </span>
                  </span>
                </div>
              </div>
              <div className="flex min-w-0 flex-1 flex-col gap-2">
                <div className="relative min-h-0 flex-1 overflow-hidden rounded bg-tint">
                  <img
                    key={focused.contestant_id}
                    src={
                      focusedContestant?.portrait_url ??
                      `/api/contestants/${focused.contestant_id}/thumb/face`
                    }
                    alt={focusedContestant?.name ?? ''}
                    className="absolute inset-0 h-full w-full object-cover"
                    onError={(e) => {
                      (e.target as HTMLImageElement).style.visibility = 'hidden';
                    }}
                  />
                </div>
                <div className="flex flex-row justify-between max-sm:flex-col">
                  <span className="font-kai text-[14px] text-carbon">參考相</span>
                  <span className="font-kai text-[12px] text-ink-muted">
                    共 {focusedContestant?.reference_count ?? 0} 張 · 未按相似度排序
                  </span>
                </div>
              </div>
            </div>

            {/* The flag asserts no score of its own (CONTEXT.md, "Flag"). `confidence` is the
                flagged detection's match score, carried as context for the claim. */}
            {flagScore(focused.confidence) != null && (
              <div className="flex shrink-0 flex-col gap-2">
                <div className="flex flex-row flex-wrap items-end justify-between gap-x-6 gap-y-1">
                  <div className="flex flex-row items-end gap-2">
                    <span className="font-mono text-[28px] leading-none tabular-nums text-carbon-deep">
                      {flagScore(focused.confidence)?.toFixed(3)}
                    </span>
                    <Stamp band={bandFor(flagScore(focused.confidence) ?? 0)} />
                  </div>
                  <span className="font-kai text-[12px] text-ink-muted">
                    被標記偵測的配對分數，僅供參考；標記本身不帶分數
                  </span>
                </div>
                <div className="relative flex h-2.5 flex-row gap-0.5">
                  <div
                    className="h-full bg-ledger/27"
                    style={{ width: `${lowEnd}%` }}
                    title={`接受門檻 ${ACCEPTANCE_THRESHOLD}`}
                  />
                  <div className="h-full bg-stamp/33" style={{ width: `${midWidth}%` }} />
                  <div className="h-full flex-1 bg-carbon/20" />
                  <div
                    className="absolute -top-[3px] h-4 w-0.5 bg-carbon-deep"
                    style={{ left: `${rulerPercent(flagScore(focused.confidence) ?? 0)}%` }}
                  />
                </div>
                <div className="flex flex-row gap-0.5 font-kai text-[12px] text-ink-muted">
                  <span style={{ width: `${lowEnd}%` }}>
                    {BAND_STAMP.low.word} &lt; {BAND_CUTOFFS.medium}
                  </span>
                  <span className="whitespace-nowrap" style={{ width: `${midWidth}%` }}>
                    {BAND_STAMP.medium.word}
                  </span>
                  <span className="flex-1">
                    {BAND_STAMP.high.word} ≥ {BAND_CUTOFFS.high}
                  </span>
                </div>
              </div>
            )}

            {/* The two processed frames either side of the flag's floor frame, each a real frame
                of the served rendition (`stream_url` seeked by a #t media fragment). */}
            <div className="flex shrink-0 flex-col gap-2">
              <span className="font-kai text-[14px] text-carbon">前後五格</span>
              <div className="flex flex-row gap-2">
                {context.strip.map((frame, k) => (
                  <div
                    key={k}
                    className={`flex h-20 min-w-0 flex-1 items-center justify-center overflow-hidden rounded bg-carbon-deep ${
                      k === 2 ? 'border-2 border-stamp' : ''
                    }`}
                  >
                    {frame && streamUrl ? (
                      <video
                        key={`${focused.video_id}-${frame.frame_number}`}
                        src={`${streamUrl}#t=${frame.timestamp}`}
                        preload="metadata"
                        muted
                        playsInline
                        title={formatMmSs(frame.timestamp)}
                        className="h-full w-full object-cover"
                      />
                    ) : (
                      <span className="font-mono text-[12px] text-paper-light">—</span>
                    )}
                  </div>
                ))}
              </div>
              {!streamUrl || context.strip.every((f) => f == null) ? (
                <span className="font-kai text-[12px] text-ink-muted">
                  此片段無前後影格可調閱。
                </span>
              ) : null}
            </div>

            <div className="flex-1" />

            {reassignOpen && (
              <div className="flex shrink-0 flex-col gap-1.5 rounded border border-carbon-deep/20 bg-paper-light p-3">
                <div className="flex flex-row items-center gap-2">
                  <div className="relative min-w-0 flex-1">
                    <Search
                      aria-hidden="true"
                      className="pointer-events-none absolute left-2.5 top-2 size-4 text-carbon-soft max-sm:top-3.5"
                    />
                    <input
                      ref={reassignInputRef}
                      type="search"
                      aria-label="搜尋改派對象"
                      value={reassignQuery}
                      onChange={(e) => setReassignQuery(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Escape') {
                          e.preventDefault();
                          setReassignOpen(false);
                        } else if (e.key === 'ArrowDown') {
                          e.preventDefault();
                          setReassignActiveIndex((i) =>
                            reassignHits.length === 0
                              ? 0
                              : Math.min(i + 1, reassignHits.length - 1),
                          );
                        } else if (e.key === 'ArrowUp') {
                          e.preventDefault();
                          setReassignActiveIndex((i) => Math.max(i - 1, 0));
                        } else if (e.key === 'Enter') {
                          e.preventDefault();
                          const target = reassignHits[reassignActiveIndex];
                          if (!busy && target) {
                            void reassignFace(String(target.id), e.shiftKey);
                          }
                        }
                      }}
                      placeholder="輸入編號、暱稱或姓名搜尋改派對象…"
                      className="field w-full pl-8 placeholder:text-ink-muted max-sm:h-11"
                    />
                  </div>
                  <Button
                    className="max-sm:h-11"
                    size="sm"
                    variant="ghost"
                    onClick={() => setReassignOpen(false)}
                  >
                    取消
                  </Button>
                </div>
                <div
                  role="listbox"
                  aria-label="改派候選參賽者"
                  className="max-h-[168px] overflow-y-auto rounded border border-carbon-deep/13 bg-ground"
                >
                  {reassignHits.length === 0 ? (
                    <p className="px-3 py-2 font-kai text-[12px] text-ink-muted">
                      沒有參賽者符合「{reassignQuery}」。
                    </p>
                  ) : (
                    reassignHits.map((c, idx) => {
                      const active = idx === reassignActiveIndex;
                      return (
                        <div
                          key={c.id}
                          role="option"
                          aria-selected={active}
                          className={`flex min-h-9 flex-row items-center gap-2 border-b border-carbon-deep/10 px-2.5 py-1 last:border-b-0 ${
                            active ? 'bg-tint' : 'hover:bg-tint/60'
                          }`}
                        >
                          <button
                            type="button"
                            disabled={busy}
                            onMouseEnter={() => setReassignActiveIndex(idx)}
                            onClick={() => void reassignFace(String(c.id), false)}
                            className="flex min-w-0 flex-1 flex-row items-center gap-2 text-left font-kai disabled:opacity-45"
                          >
                            <span className="font-mono text-[12px] tabular-nums text-carbon-soft">
                              #{String(c.id).padStart(2, '0')}
                            </span>
                            <span className="truncate text-[14px] font-semibold text-carbon-deep">
                              {c.nickname}
                            </span>
                            <span className="truncate text-[12px] text-ink-muted">{c.name}</span>
                          </button>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => void reassignFace(String(c.id), true)}
                            className="shrink-0 rounded px-2 py-1 font-kai text-[12px] font-semibold text-stamp hover:bg-stamp/10 disabled:opacity-45 max-sm:min-h-11"
                          >
                            改派並蓋印
                          </button>
                        </div>
                      );
                    })
                  )}
                </div>
                <span className="font-kai text-[12px] leading-snug text-ink-muted">
                  Enter 改派回待核 · Shift+Enter 直接改派並蓋印 · Esc 取消
                </span>
              </div>
            )}

            <div className="flex shrink-0 flex-row flex-wrap items-center gap-2 border-t border-carbon-deep/13 pt-3">
              {focused.status === 'pending' ? (
                <>
                  <Button
                    className="max-sm:h-11"
                    variant="primary"
                    keycap="1"
                    onClick={() => void applyStatus(focused.id, 'accepted')}
                  >
                    蓋印確認
                  </Button>
                  <Button className="max-sm:h-11" keycap="2" onClick={() => rejectOne(focused.id)}>
                    作廢
                  </Button>
                  <Button className="max-sm:h-11" keycap="3" onClick={openReassign}>
                    改派給…
                  </Button>
                </>
              ) : (
                <>
                  <Stamp tilt>{STATUS_WORD[focused.status]}</Stamp>
                  <span className="font-kai text-[13px] text-ink-muted">
                    {focused.status === 'accepted' ? '這張已核對。' : '這張已作廢。'}
                  </span>
                  <Button className="max-sm:h-11" keycap="3" onClick={openReassign}>
                    改派給…
                  </Button>
                </>
              )}
              <span className="flex-1" />
              <Button className="max-sm:h-11" variant="ghost" keycap="↓" onClick={goNext}>
                下一張
              </Button>
            </div>
          </>
        ) : (
          <div className="flex flex-1 items-center justify-center font-kai text-[13px] text-carbon-soft">
            從左邊的托盤挑一張來核對。
          </div>
        )}
      </div>
    </div>
  );
}

function Filter({
  label,
  value,
  onChange,
  options,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  options: [string, string][];
}) {
  return (
    <select
      aria-label={label}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      className="field field-select min-w-0 flex-1"
    >
      {options.map(([v, text]) => (
        <option key={v} value={v}>
          {text}
        </option>
      ))}
    </select>
  );
}

function RowAction({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={(e) => {
        e.stopPropagation();
        onClick();
      }}
      className="h-11 rounded-md border sm:h-7 border-carbon-deep/33 bg-ground px-2 font-kai text-[12px] text-carbon hover:bg-tint"
    >
      {label}
    </button>
  );
}
