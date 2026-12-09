"use client";

import { ExternalLinkIcon } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { formatDateTime, formatSentiment } from "@/lib/format";
import { brandLabel, categoryLabel, driverLabel, sourceLabel } from "@/lib/labels";
import { cn } from "@/lib/utils";
import type { components } from "@/types/api";

export type Mention = components["schemas"]["MentionOut"];
export type Opinion = components["schemas"]["OpinionOut"];

/** Link to the original comment; nothing when the source gave no web address. */
export function SourceLink({ url, className }: { url: string | null; className?: string }) {
  if (!url || !/^https?:\/\//i.test(url)) return null;
  return (
    <a
      className={cn(
        "inline-flex items-center gap-1 text-primary underline-offset-2 hover:underline focus-visible:underline",
        className
      )}
      href={url}
      rel="noopener noreferrer"
      target="_blank"
    >
      Deschide originalul
      <ExternalLinkIcon aria-hidden="true" className="size-3" />
    </a>
  );
}

export function OpinionCard({ opinion }: { opinion: Opinion }) {
  const tone =
    opinion.sentiment < -0.05
      ? "border-rose-700/60 bg-rose-950/40"
      : opinion.sentiment > 0.05
        ? "border-teal-700/60 bg-teal-950/40"
        : "border-border bg-muted/30";
  return (
    <div className={`flex flex-col gap-1 rounded-md border p-2 text-xs ${tone}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">
          {brandLabel(opinion.brand)} · {categoryLabel(opinion.category)}
        </span>
        <span className="tabular-nums">sentiment {formatSentiment(opinion.sentiment)}</span>
        {opinion.driver === "NONE" ? null : (
          <Badge title={driverLabel(opinion.driver)} variant="outline">
            {opinion.driver}
          </Badge>
        )}
      </div>
      {opinion.evidence ? (
        <p className="text-muted-foreground">„{opinion.evidence}”</p>
      ) : null}
    </div>
  );
}

/** Text clamped to six lines, with a button only when something is really cut off. */
export function ClampedText({ text }: { text: string }) {
  const [expanded, setExpanded] = useState(false);
  // What is cut off depends on the panel width, so it is measured instead of guessed from the length.
  const [clipped, setClipped] = useState(false);
  const textRef = useRef<HTMLParagraphElement | null>(null);
  useEffect(() => {
    const element = textRef.current;
    if (!element || expanded) return;
    const observer = new ResizeObserver(() => {
      setClipped(element.scrollHeight > element.clientHeight + 1);
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [expanded, text]);
  return (
    <>
      <p
        className={cn("text-sm break-words whitespace-pre-line", !expanded && "line-clamp-6")}
        ref={textRef}
      >
        {text}
      </p>
      {clipped || expanded ? (
        <button
          aria-expanded={expanded}
          className="self-start text-xs text-primary underline-offset-2 hover:underline focus-visible:underline"
          onClick={() => setExpanded((value) => !value)}
          type="button"
        >
          {expanded ? "Arată mai puțin" : "Arată tot textul"}
        </button>
      ) : null}
    </>
  );
}

/** One real mention: text, the opinions that matter here, source, date and link. */
export function MentionItem({
  mention,
  matches,
}: {
  mention: Mention;
  /** Which opinions to show under the text; all by default. */
  matches?: (opinion: Opinion) => boolean;
}) {
  const opinions = matches ? mention.opinions.filter(matches) : mention.opinions;
  return (
    <li className="flex flex-col gap-2 rounded-lg border p-3">
      <ClampedText text={mention.text} />
      {opinions.map((opinion, index) => (
        <OpinionCard
          key={`${opinion.brand}-${opinion.category}-${opinion.service ?? "-"}-${index}`}
          opinion={opinion}
        />
      ))}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
        <span>{sourceLabel(mention.source)}</span>
        <time dateTime={mention.created_at}>
          {formatDateTime(mention.created_at)}
          {mention.created_at_estimated ? " (dată estimată)" : ""}
        </time>
        <SourceLink url={mention.url} />
      </div>
    </li>
  );
}
