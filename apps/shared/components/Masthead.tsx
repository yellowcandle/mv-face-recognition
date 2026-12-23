import type { ReactNode } from 'react';

interface MastheadProps {
  title: string;
  /** Optional editorial kicker printed above the display title. */
  overline?: string;
  /** Add a heavy top editorial rule above the masthead. */
  rule?: boolean;
  /** The one line under the title saying what this page is for. */
  hint?: string;
  /** Right slot alignment. Text sits on the baseline (`end`); a lone button centres. */
  align?: 'end' | 'center';
  /** The right-hand slot: a note, a select, a button. Varies per page. */
  children?: ReactNode;
  /** On phones, give the right slot its own full-width line (for selects and button rows). */
  fill?: boolean;
}

/** The page head every page shares: editorial overline, display title, hint, and right-hand slot. */
export function Masthead({
  title,
  overline,
  rule = false,
  hint,
  align = 'end',
  children,
  fill = false,
}: MastheadProps) {
  return (
    <div
      className={`flex flex-row flex-wrap justify-between gap-x-6 gap-y-3 ${
        align === 'center' ? 'items-center' : 'items-end'
      } ${rule ? 'border-t-2 border-carbon-deep pt-4' : ''}`}
    >
      <div className="flex min-w-0 flex-col gap-1">
        {overline ? (
          <span className="font-mono text-[12px] font-bold tracking-wide text-stamp">
            {overline}
          </span>
        ) : null}
        <h1 className="font-serif text-[32px] font-black leading-tight text-carbon-deep sm:text-[38px]">
          {title}
        </h1>
        {hint ? <p className="font-kai text-[14px] text-carbon-soft">{hint}</p> : null}
      </div>
      {children ? (
        <div
          className={`flex shrink-0 flex-row items-center gap-4 font-kai text-[13px] text-ink-muted ${
            fill ? 'max-sm:w-full' : ''
          }`}
        >
          {children}
        </div>
      ) : null}
    </div>
  );
}
