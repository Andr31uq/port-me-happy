"use client";

import { ChevronDownIcon } from "lucide-react";
import { Fragment, useState } from "react";

import { ClampedText, OpinionCard, SourceLink, type Mention } from "@/components/mention-item";
import { Button } from "@/components/ui/button";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { formatDateTime, formatSentiment } from "@/lib/format";
import { brandLabel, categoryLabel, countyLabel, seriesColor, sourceLabel } from "@/lib/labels";
import { cn } from "@/lib/utils";

/** Opinions named in the row; the rest are counted and shown when the row is opened. */
const OPINIONS_IN_ROW = 2;

function migrationText({ migration }: Mention): string | null {
  if (migration.status !== "declared" && migration.status !== "considering") return null;
  const from = brandLabel(migration.from_brand ?? "unknown");
  const to = brandLabel(migration.to_brand ?? "unknown");
  return `${from} → ${to}${migration.status === "considering" ? " (în considerare)" : ""}`;
}

function Opinions({ mention }: { mention: Mention }) {
  const shown = mention.opinions.slice(0, OPINIONS_IN_ROW);
  const rest = mention.opinions.length - shown.length;
  if (shown.length === 0) return <span className="text-muted-foreground">fără opinii</span>;
  return (
    <ul className="flex flex-col gap-0.5">
      {shown.map((o, index) => (
        <li className="flex items-center gap-1.5 whitespace-nowrap" key={index}>
          <span
            aria-hidden="true"
            className="size-2 shrink-0 rounded-full"
            style={{ background: seriesColor(o.brand) }}
          />
          {brandLabel(o.brand)} · {categoryLabel(o.category)}
          <span className="text-muted-foreground tabular-nums">{formatSentiment(o.sentiment)}</span>
        </li>
      ))}
      {rest > 0 ? <li className="text-xs text-muted-foreground">și încă {rest}</li> : null}
    </ul>
  );
}

function Details({ mention }: { mention: Mention }) {
  const move = migrationText(mention);
  return (
    <div className="flex max-w-4xl flex-col gap-3 py-2 whitespace-normal">
      {mention.parent_title ? (
        <p className="text-xs text-muted-foreground">La: {mention.parent_title}</p>
      ) : null}
      <ClampedText text={mention.text} />
      {mention.summary ? (
        <p className="text-sm text-muted-foreground">Rezumat automat: {mention.summary}</p>
      ) : null}
      {mention.opinions.length > 0 ? (
        <div className="grid gap-2 md:grid-cols-2">
          {mention.opinions.map((opinion, index) => (
            <OpinionCard key={index} opinion={opinion} />
          ))}
        </div>
      ) : null}
      <p className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
        {move ? <span>Migrare: {move}</span> : null}
        {mention.location_mentioned ? <span>Localitate: {mention.location_mentioned}</span> : null}
        {mention.sarcasm ? <span>Sarcasm</span> : null}
        <SourceLink url={mention.url} />
      </p>
    </div>
  );
}

/** Analysed mentions, one row each; a row opens in place with the whole text and every opinion. */
export function ExplorerTable({ items }: { items: Mention[] }) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>
            <span className="sr-only">Detalii</span>
          </TableHead>
          <TableHead>Dată</TableHead>
          <TableHead>Sursă</TableHead>
          <TableHead>Mențiune</TableHead>
          <TableHead>Opinii</TableHead>
          <TableHead>Județ</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {items.map((mention) => {
          const expanded = open === mention.id;
          const toggle = () => setOpen(expanded ? null : mention.id);
          return (
            <Fragment key={mention.id}>
              <TableRow className="cursor-pointer" onClick={toggle}>
                <TableCell className="w-8 align-top">
                  <Button
                    aria-expanded={expanded}
                    aria-label={expanded ? "Ascunde detaliile" : "Arată detaliile"}
                    onClick={(event) => {
                      event.stopPropagation(); // the row toggles too
                      toggle();
                    }}
                    size="icon-xs"
                    variant="ghost"
                  >
                    <ChevronDownIcon className={cn("transition-transform", expanded && "rotate-180")} />
                  </Button>
                </TableCell>
                <TableCell className="align-top text-muted-foreground">
                  <time dateTime={mention.created_at}>{formatDateTime(mention.created_at)}</time>
                  {mention.created_at_estimated ? <span className="block text-xs">estimată</span> : null}
                </TableCell>
                <TableCell className="align-top">{sourceLabel(mention.source)}</TableCell>
                <TableCell className="min-w-72 align-top whitespace-normal">
                  <p className="line-clamp-2 max-w-2xl break-words">{mention.text}</p>
                </TableCell>
                <TableCell className="align-top">
                  <Opinions mention={mention} />
                </TableCell>
                <TableCell className="align-top">
                  {mention.county ? (
                    countyLabel(mention.county)
                  ) : (
                    <span className="text-muted-foreground">n/a</span>
                  )}
                </TableCell>
              </TableRow>
              {expanded ? (
                <TableRow className="hover:bg-transparent">
                  <TableCell />
                  <TableCell colSpan={5}>
                    <Details mention={mention} />
                  </TableCell>
                </TableRow>
              ) : null}
            </Fragment>
          );
        })}
      </TableBody>
    </Table>
  );
}
