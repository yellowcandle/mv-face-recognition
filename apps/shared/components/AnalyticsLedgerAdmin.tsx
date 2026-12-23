import { AdminErrorNotice } from './AdminErrorNotice';
import { Masthead } from './Masthead';
import { DetectionStamp, Stamp } from './Stamp';
import { SegmentBar } from './SegmentBar';
import { type LedgerRow, type LedgerSort } from './ledgerRows';
import { bandFor } from '../lib/bands';
import { formatMmSs, videoShortName } from '../lib/format';
import type { Video, VideoMetadata } from '../types';
import type { ReactNode } from 'react';

const ADMIN_SORTS: Array<[LedgerSort, string]> = [
  ['appearances', '出場次數'],
  ['avgMatchScore', '平均分'],
];

function AdminScore({
  value,
  label,
  decided,
}: {
  value: number | null;
  label: string;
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
      <span className="block text-right font-mono text-[13px] tabular-nums text-carbon">—</span>
    );
  }
  return (
    <span className="flex items-center justify-end gap-2" title={`${label} ${value.toFixed(3)}`}>
      <span className="font-mono text-[13px] tabular-nums text-carbon">{value.toFixed(2)}</span>
      <Stamp band={bandFor(value)} />
    </span>
  );
}

export interface AnalyticsLedgerAdminProps {
  videos: Video[];
  videoId: string;
  onSelectVideo: (videoId: string) => void;
  summary: VideoMetadata['processing_summary'] | undefined;
  duration: number | undefined;
  sortBy: LedgerSort;
  onSortChange: (sort: LedgerSort) => void;
  rows: LedgerRow[];
  isLoading: boolean;
  videosError: boolean;
  videosFailure: unknown;
  onRetryVideos: () => void;
  isError: boolean;
  metadataFailure: unknown;
  onRetryMetadata: () => void;
  renderFace: (row: LedgerRow) => ReactNode;
  legend: ReactNode;
}

export function AnalyticsLedgerAdmin({
  videos,
  videoId,
  onSelectVideo,
  summary,
  duration,
  sortBy,
  onSortChange,
  rows,
  isLoading,
  videosError,
  videosFailure,
  onRetryVideos,
  isError,
  metadataFailure,
  onRetryMetadata,
  renderFace,
  legend,
}: AnalyticsLedgerAdminProps) {
  return (
    <div className="flex h-full min-h-0 flex-1 flex-col gap-4 px-4 pb-5 pt-8 max-sm:h-auto sm:px-8">
      <Masthead fill title="紀錄" hint="逐卷出場次數與配對分數">
        <select
          aria-label="影片"
          className="field field-select w-[260px] max-w-full max-sm:h-11 max-sm:w-full"
          value={videoId}
          onChange={(e) => onSelectVideo(e.target.value)}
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
            onClick={() => onSortChange(key)}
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

      {isLoading ? (
        <div className="py-16 text-center font-kai text-[14px] text-carbon-soft">正在調閱紀錄…</div>
      ) : videosError ? (
        <AdminErrorNotice error={videosFailure} label="讀不到影片清單" onRetry={onRetryVideos} />
      ) : isError ? (
        <AdminErrorNotice
          error={metadataFailure}
          label="讀不到這卷影片的紀錄"
          onRetry={onRetryMetadata}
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
                        {renderFace(r)}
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
                      <AdminScore value={r.avgMatchScore} label="平均" decided={r.decided} />
                    </td>
                    <td className={`${cell} max-sm:hidden`}>
                      <AdminScore value={r.maxMatchScore} label="最高" decided={r.decided} />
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
                          {formatMmSs(r.firstSeen)}–{formatMmSs(r.lastSeen)}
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
