import { useEffect, useState, type ReactNode } from 'react';
import { Stamp } from './Stamp';
import { portraitSrc } from '../lib/portrait';

export interface PortraitImageProps {
  src: string | null | undefined;
  width: number;
  alt: string;
  className?: string;
  imgClassName?: string;
  fallback?: ReactNode;
  eager?: boolean;
  children?: ReactNode;
}

/**
 * Contestant portrait with `/cdn-cgi/image/` resize fallback to the raw object URL,
 * revealing the underlying fallback (`<Stamp>缺相</Stamp>` by default) when unavailable.
 */
export function PortraitImage({
  src,
  width,
  alt,
  className = '',
  imgClassName = '',
  fallback,
  eager = false,
  children,
}: PortraitImageProps) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null);

  useEffect(() => {
    setFailedSrc(null);
  }, [src]);

  const showImage = Boolean(src) && failedSrc !== src;
  const sized = src ? (portraitSrc(src, width) ?? src) : null;

  return (
    <div className={`relative overflow-hidden ${className}`}>
      {fallback ?? (
        <div className="absolute inset-0 flex items-center justify-center">
          <Stamp>缺相</Stamp>
        </div>
      )}
      {showImage && src && sized ? (
        <img
          src={sized}
          alt={alt}
          loading={eager ? undefined : 'lazy'}
          decoding="async"
          className={`relative h-full w-full object-cover object-[50%_22%] ${imgClassName}`}
          onError={(e) => {
            if (e.currentTarget.src.includes('/cdn-cgi/image/')) {
              e.currentTarget.src = src;
            } else {
              setFailedSrc(src);
            }
          }}
        />
      ) : null}
      {children}
    </div>
  );
}
