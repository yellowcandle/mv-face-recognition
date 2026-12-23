import { useNavigate, useSearchParams } from 'react-router';
import { AnalyticsLedger, updateSearchParams, viewerPlayerHref } from '@mv/shared';

/** 紀錄 — the viewer's read-only recognition ledger. */
export function Analytics() {
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();

  return (
    <AnalyticsLedger
      variant="viewer"
      videoIdParam={searchParams.get('video')}
      onVideoChange={(videoId) =>
        setSearchParams(updateSearchParams(searchParams, { video: videoId }), { replace: true })
      }
      onOpenContestant={(contestantId) =>
        setSearchParams(updateSearchParams(searchParams, { dossier: contestantId }))
      }
      onPlayAppearance={({ videoId, timestamp, contestantId }) =>
        navigate(viewerPlayerHref({ videoId, timestamp, pinContestantId: contestantId }))
      }
    />
  );
}
