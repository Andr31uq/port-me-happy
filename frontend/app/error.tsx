"use client";

import { useEffect } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";

/** Shown inside the layout, so the menu stays, when a screen breaks in an unexpected way. */
export default function ScreenError({ error, retry }: { error: unknown; retry: () => void }) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  return (
    <Card className="border-destructive/50" role="alert">
      <CardContent className="flex flex-col items-start gap-3 py-6 text-sm">
        <div>
          <p className="font-medium">Ecranul nu a putut fi afișat</p>
          <p className="text-muted-foreground">
            A apărut o eroare neașteptată. Încearcă din nou sau alege alt ecran din meniu.
          </p>
        </div>
        <Button onClick={() => retry()} size="sm" variant="outline">
          Încearcă din nou
        </Button>
      </CardContent>
    </Card>
  );
}
