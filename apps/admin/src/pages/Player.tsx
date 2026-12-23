import { useSearchParams } from 'react-router';
import { Player as SharedPlayer } from '@mv/shared';

export function Player() {
  // `?video=<id>&t=<sec>` is how a link into a specific reel and frame is spelled; the shared
  // player falls back to the first video when the id is absent or unmatched.
  const [searchParams] = useSearchParams();
  const rawT = searchParams.get('t');
  const parsedT = rawT !== null && rawT !== '' ? Number(rawT) : Number.NaN;
  const initialTimestamp = Number.isFinite(parsedT) && parsedT >= 0 ? parsedT : null;
  return (
    <SharedPlayer
      mode="admin"
      apiBase=""
      initialVideoId={searchParams.get('video')}
      initialTimestamp={initialTimestamp}
    />
  );
}
