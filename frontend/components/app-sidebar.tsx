import Link from "next/link";
import { Suspense } from "react";

import { LogoIcon } from "@/components/logo";
import { NavMain } from "@/components/nav-main";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarHeader,
  SidebarMenuButton,
} from "@/components/ui/sidebar";

export function AppSidebar() {
  return (
    <Sidebar collapsible="icon" variant="inset">
      <SidebarHeader className="h-14 justify-center">
        <SidebarMenuButton asChild size="lg">
          <Link href="/">
            <LogoIcon className="size-6 shrink-0" />
            <span className="font-semibold">Port Me Happy!</span>
          </Link>
        </SidebarMenuButton>
      </SidebarHeader>
      <SidebarContent>
        <Suspense fallback={null}>
          <NavMain />
        </Suspense>
      </SidebarContent>
      <SidebarFooter>
        <p className="px-2 text-xs text-muted-foreground group-data-[collapsible=icon]:hidden">
          Voice of Customer pentru telecom în România: Orange, YOXO, Digi și
          Vodafone.
        </p>
      </SidebarFooter>
    </Sidebar>
  );
}
