"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { routeGroups } from "@/components/app-shared";
import {
  SidebarGroup,
  SidebarGroupLabel,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
} from "@/components/ui/sidebar";
import { useGlobalFilters } from "@/lib/use-filters";

/** Sidebar navigation. Links carry the current global filters so they survive page changes. */
export function NavMain() {
  const pathname = usePathname();
  const { search } = useGlobalFilters();

  return (
    <>
      {routeGroups.map((group) => (
        <SidebarGroup key={group.label}>
          <SidebarGroupLabel>{group.label}</SidebarGroupLabel>
          <SidebarMenu>
            {group.routes.map((route) => (
              <SidebarMenuItem key={route.path}>
                <SidebarMenuButton
                  asChild
                  isActive={route.path === pathname}
                  tooltip={route.title}
                >
                  <Link href={`${route.path}${search}`}>
                    <route.icon />
                    <span>{route.title}</span>
                  </Link>
                </SidebarMenuButton>
              </SidebarMenuItem>
            ))}
          </SidebarMenu>
        </SidebarGroup>
      ))}
    </>
  );
}
