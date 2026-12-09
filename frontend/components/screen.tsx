import { InboxIcon } from "lucide-react";

import { findRoute } from "@/components/app-shared";
import { Card, CardContent } from "@/components/ui/card";

/** Explicit empty state: no data, no placeholders. */
export function EmptyState({
  title = "Încă nu există date pentru acest ecran",
  hint,
}: {
  title?: string;
  hint?: string;
}) {
  return (
    <Card>
      <CardContent className="flex flex-col items-center gap-2 py-16 text-center">
        <InboxIcon aria-hidden="true" className="size-8 text-muted-foreground" />
        <p className="font-medium">{title}</p>
        {hint ? (
          <p className="max-w-md text-sm text-muted-foreground">{hint}</p>
        ) : null}
      </CardContent>
    </Card>
  );
}

/** Error shown instead of a blank screen when the API fails. */
export function ErrorNotice({ message }: { message: string }) {
  return (
    <Card className="border-destructive/50" role="alert">
      <CardContent className="py-6 text-sm">
        <p className="font-medium">Nu am putut încărca datele</p>
        <p className="text-muted-foreground">{message}</p>
      </CardContent>
    </Card>
  );
}

/** Page scaffold: title, one sentence about the screen, then the content (empty state by default). */
export function ScreenPage({
  path,
  children,
}: {
  path: string;
  children?: React.ReactNode;
}) {
  const route = findRoute(path);
  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="text-xl font-semibold">{route?.title}</h1>
        <p className="max-w-3xl text-sm text-muted-foreground">
          {route?.description}
        </p>
      </div>
      {children ?? <EmptyState />}
    </div>
  );
}
