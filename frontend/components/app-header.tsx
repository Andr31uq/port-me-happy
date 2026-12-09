"use client";

import { usePathname } from "next/navigation";
import { Suspense } from "react";

import { ApiStatus } from "@/components/api-status";
import { AppBreadcrumbs } from "@/components/app-breadcrumbs";
import { findRoute } from "@/components/app-shared";
import { CustomSidebarTrigger } from "@/components/custom-sidebar-trigger";
import { FilterBar } from "@/components/filter-bar";
import { RefreshLive } from "@/components/refresh-live";
import { Separator } from "@/components/ui/separator";

export function AppHeader() {
  const pathname = usePathname();
  const route = findRoute(pathname);

  return (
    <header className="sticky top-0 z-50 flex shrink-0 flex-col gap-2 border-b bg-background px-4 py-2 md:px-6">
      <div className="flex h-10 items-center justify-between gap-2">
        <div className="flex items-center gap-3">
          <CustomSidebarTrigger />
          <Separator
            className="mr-2 h-4 data-[orientation=vertical]:self-center"
            orientation="vertical"
          />
          <AppBreadcrumbs title={route?.title} />
        </div>
        <div className="flex items-center gap-4">
          <ApiStatus />
          <RefreshLive />
        </div>
      </div>
      <Suspense fallback={<div className="h-8" />}>
        <FilterBar />
      </Suspense>
    </header>
  );
}
