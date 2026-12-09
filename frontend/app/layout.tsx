// Local font files from the `geist` package: no request to Google Fonts, so the build works offline.
import { GeistMono } from "geist/font/mono"
import { GeistSans } from "geist/font/sans"

import "./globals.css"
import { AppShell } from "@/components/app-shell"
import { TooltipProvider } from "@/components/ui/tooltip"
import { cn } from "@/lib/utils"

export const metadata = {
  title: {
    default: "Port Me Happy!",
    template: "%s | Port Me Happy!",
  },
  description: "Voice of Customer pentru Orange, YOXO, Digi și Vodafone în România.",
}

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode
}>) {
  return (
    // Dark theme only: the `dark` class is fixed, there is no theme switcher.
    <html
      lang="ro"
      className={cn(
        "dark antialiased",
        GeistMono.variable,
        "font-sans",
        GeistSans.variable
      )}
    >
      <body>
        <TooltipProvider>
          <AppShell>{children}</AppShell>
        </TooltipProvider>
      </body>
    </html>
  )
}
