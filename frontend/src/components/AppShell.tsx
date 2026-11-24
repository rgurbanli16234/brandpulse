import { Link, useNavigate, useRouterState } from "@tanstack/react-router";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import {
  Activity,
  BellRing,
  FlaskConical,
  Layers,
  LayoutDashboard,
  LogOut,
  MessageSquareText,
  Settings as SettingsIcon,
  Search,
  User
} from "lucide-react";

import { cn } from "@/lib/utils";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { isPlanId } from "@/lib/plans";
import { Button } from "@/components/ui/button";
import { LanguageSwitcher } from "@/components/LanguageSwitcher";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";

const NAV = [
  { to: "/dashboard", labelKey: "app:shell.nav.dashboard", icon: LayoutDashboard },
  { to: "/mentions", labelKey: "app:shell.nav.mentions", icon: MessageSquareText },
  { to: "/threads", labelKey: "app:shell.nav.threads", icon: Layers },
  { to: "/alerts", labelKey: "app:shell.nav.alerts", icon: BellRing },
  { to: "/playground", labelKey: "app:shell.nav.playground", icon: FlaskConical },
  { to: "/settings", labelKey: "app:shell.nav.settings", icon: SettingsIcon },
] as const;

function Logo({ textClassName }: { textClassName?: string }) {
  const { t } = useTranslation(["app", "common"]);

  return (
    <Link to="/dashboard" className="flex items-center gap-2.5 group">
      <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-primary text-primary-foreground transition-transform group-hover:scale-110">
        <Activity className="h-4 w-4" />
      </span>
      <span className={cn("leading-none", textClassName)}>
        <span className="block text-sm font-bold tracking-tight text-sidebar-foreground">SentrioPulse</span>
        <span className="block text-[9px] uppercase tracking-[0.2em] text-sidebar-foreground/40 font-bold mt-0.5">
          {t("app:shell.tagline")}
        </span>
      </span>
    </Link>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const { t } = useTranslation(["app", "common", "pricing"]);
  const { session, ready, signOut } = useAuth();
  const navigate = useNavigate();
  const pathname = useRouterState({ select: (s) => s.location.pathname });

  const railRef = useRef<HTMLElement>(null);
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const [tapped, setTapped] = useState(false);
  const railOpen = hovered || focused || tapped;

  useEffect(() => {
    if (ready && !session) navigate({ to: "/login" });
  }, [ready, session, navigate]);

  // A tap opens the rail on touch; tapping anywhere else closes it again.
  useEffect(() => {
    if (!tapped) return;
    const onPointerDown = (event: PointerEvent) => {
      if (!railRef.current?.contains(event.target as Node)) setTapped(false);
    };
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, [tapped]);

  const summary = useQuery({
    queryKey: ["summary"],
    queryFn: () => api.summary(),
    enabled: Boolean(session),
    refetchInterval: 60_000,
  });

  if (!ready || !session) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background">
        <div className="h-6 w-6 animate-spin rounded-full border-2 border-muted border-t-primary" />
      </div>
    );
  }

  const unread = summary.data?.unacknowledged_alerts ?? 0;
  const planCode = session.business.plan;
  const planLabel = isPlanId(planCode) ? t(`pricing:plans.items.${planCode}.name`) : planCode;

  // Labels stay in the DOM while the rail is collapsed so the width animation
  // never reflows them; they only fade.
  const railLabel = cn(
    "whitespace-nowrap motion-safe:transition-opacity motion-safe:duration-200",
    railOpen ? "opacity-100" : "opacity-0",
  );

  return (
    <div className="flex min-h-screen bg-background selection:bg-primary selection:text-primary-foreground">
      <TooltipProvider>
        {/* Desktop rail: fixed, so widening it overlays the page instead of pushing it. */}
        <aside
          ref={railRef}
          className={cn(
            "app-rail fixed bottom-4 left-4 top-4 z-40 hidden w-[72px] flex-col overflow-hidden rounded-[28px] border border-sidebar-border bg-sidebar md:flex",
            "motion-safe:transition-[width] motion-safe:duration-200 motion-safe:ease-out",
            railOpen && "w-[252px]",
          )}
          onMouseEnter={() => setHovered(true)}
          onMouseLeave={() => setHovered(false)}
          onTouchStart={() => setTapped(true)}
          onFocus={() => setFocused(true)}
          onBlur={(event) => {
            if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setFocused(false);
          }}
        >
          <div className="shrink-0 px-4 pb-2 pt-5">
            <Logo textClassName={railLabel} />
          </div>

          <nav className="min-h-0 flex-1 space-y-1 overflow-y-auto overflow-x-hidden px-3 py-2">
            <div className={cn("px-3 py-2 text-[10px] font-bold text-sidebar-foreground/30 uppercase tracking-[0.2em]", railLabel)}>
              {t("app:shell.navigation")}
            </div>
            {NAV.map((item) => {
              const active = pathname === item.to || pathname.startsWith(`${item.to}/`);
              const name = t(item.labelKey);
              return (
                <Tooltip key={item.to} open={railOpen ? false : undefined} delayDuration={0}>
                  <TooltipTrigger asChild>
                    <Link
                      to={item.to}
                      aria-label={name}
                      className={cn(
                        "relative flex w-full items-center gap-3 rounded-2xl px-3 py-2.5 text-xs font-semibold transition-all group",
                        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sidebar-ring focus-visible:ring-offset-2 focus-visible:ring-offset-sidebar",
                        active
                          ? "bg-sidebar-accent text-sidebar-accent-foreground shadow-sm"
                          : "text-sidebar-foreground/60 hover:bg-sidebar-accent/50 hover:text-sidebar-accent-foreground",
                      )}
                    >
                      <item.icon className={cn("h-[22px] w-[22px] shrink-0 transition-colors", active ? "text-primary" : "text-sidebar-foreground/40 group-hover:text-sidebar-foreground/70")} strokeWidth={1.5} />
                      <span className={cn("truncate", railLabel)}>{name}</span>
                      {item.to === "/alerts" && unread > 0 ? (
                        railOpen ? (
                          <span className="text-numeric ml-auto shrink-0 rounded-full bg-primary px-2 py-0.5 text-[9px] font-bold text-primary-foreground">
                            {unread}
                          </span>
                        ) : (
                          <span className="text-numeric absolute right-1 top-1 flex h-4 min-w-4 shrink-0 items-center justify-center rounded-full bg-primary px-1 text-[9px] font-bold text-primary-foreground ring-2 ring-sidebar">
                            {unread}
                          </span>
                        )
                      ) : null}
                    </Link>
                  </TooltipTrigger>
                  <TooltipContent side="right" sideOffset={12}>
                    {name}
                  </TooltipContent>
                </Tooltip>
              );
            })}
          </nav>

          <div className="shrink-0 border-t border-sidebar-border/50 px-4 py-4">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-primary/15 text-base font-bold text-primary">
                {session.business.name[0]}
              </div>
              <div className={cn("min-w-0 flex-1", railLabel)}>
                <p className="truncate text-xs font-bold text-sidebar-foreground">{session.business.name}</p>
                <p className="truncate text-[10px] text-sidebar-foreground/40 font-semibold uppercase tracking-wider mt-0.5">
                  {t("app:shell.planSuffix", { plan: planLabel })}
                </p>
              </div>
            </div>
          </div>
        </aside>
      </TooltipProvider>

      <div className="flex min-w-0 flex-1 flex-col md:pl-[104px]">
        {/* Header */}
        <header className="sticky top-0 z-30 flex h-16 items-center gap-4 border-b border-border bg-background/80 px-6 backdrop-blur-md">
          <div className="md:hidden">
            <Logo />
          </div>

          <div className="hidden flex-1 max-w-md relative md:block">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-foreground/30" />
            <div className="w-full bg-secondary-tint rounded-xl h-9 pl-10 flex items-center text-xs text-foreground/40 border border-transparent hover:border-border transition-colors cursor-text truncate">
              {t("app:shell.searchPlaceholder")}
            </div>
          </div>

          <div className="ml-auto flex items-center gap-2 md:gap-3">
            <LanguageSwitcher />

            <Button variant="ghost" size="icon" className="rounded-xl bg-secondary-tint text-foreground/60 hover:text-primary relative" asChild>
              <Link to="/alerts" aria-label={t("app:shell.nav.alerts")}>
                <BellRing className="h-4 w-4" />
                {unread > 0 && (
                  <span className="absolute top-2.5 right-2.5 h-2 w-2 rounded-full bg-primary border-2 border-background" />
                )}
              </Link>
            </Button>

            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <button className="flex items-center gap-2 rounded-xl border border-border bg-card px-3 py-1.5 transition-all hover:bg-secondary-tint active:scale-95">
                  <div className="h-7 w-7 shrink-0 rounded-lg bg-primary/10 flex items-center justify-center">
                    <User className="h-4 w-4 text-primary" />
                  </div>
                  <div className="text-left hidden sm:block">
                    <p className="text-[10px] font-bold text-foreground leading-none">{session.user.email.split('@')[0]}</p>
                    <p className="text-[9px] text-foreground/40 font-semibold leading-none mt-1">{t("app:shell.role")}</p>
                  </div>
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-56 rounded-2xl p-2 border-border shadow-xl">
                <DropdownMenuLabel className="px-3 py-2">
                  <p className="text-xs font-bold break-all">{session.user.email}</p>
                  <p className="text-[10px] text-foreground/40 font-semibold">{session.business.name}</p>
                </DropdownMenuLabel>
                <DropdownMenuSeparator className="bg-border/50 my-1" />
                <DropdownMenuItem
                  className="rounded-xl px-3 py-2 text-xs font-semibold focus:bg-primary/10 focus:text-primary cursor-pointer"
                  onClick={() => {
                    signOut();
                    navigate({ to: "/login" });
                  }}
                >
                  <LogOut className="mr-2 h-4 w-4" /> {t("common:actions.signOut")}
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </header>

        {/* Mobile Nav */}
        <nav className="flex gap-2 overflow-x-auto border-b border-border bg-card px-4 py-3 md:hidden">
          {NAV.map((item) => {
            const active = pathname === item.to || pathname.startsWith(`${item.to}/`);
            return (
              <Link
                key={item.to}
                to={item.to}
                className={cn(
                  "whitespace-nowrap rounded-xl px-4 py-1.5 text-xs font-bold transition-all",
                  active ? "bg-primary text-primary-foreground" : "bg-secondary-tint text-foreground/60"
                )}
              >
                {t(item.labelKey)}
              </Link>
            );
          })}
        </nav>

        {/* Main Content */}
        <main className="min-w-0 flex-1 px-6 py-8 md:px-8 lg:px-10">
          {children}
        </main>
      </div>
    </div>
  );
}
