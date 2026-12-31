"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  BarChart3,
  ChevronsUpDown,
  Coins,
  Database,
  FileText,
  FlaskConical,
  FolderKanban,
  GitCompareArrows,
  KeyRound,
  ListTree,
  LogOut,
  type LucideIcon,
  Menu,
  MessageSquareText,
  MessagesSquare,
  Monitor,
  Moon,
  Ruler,
  Settings,
  ShieldCheck,
  Sun,
  X,
} from "lucide-react";
import Link from "next/link";
import { useParams, usePathname, useRouter } from "next/navigation";
import { useTheme } from "next-themes";
import { DropdownMenu } from "radix-ui";
import { type ReactNode, useEffect, useState } from "react";
import { api, data } from "@/lib/api";
import { cn } from "@/lib/cn";
import { Button } from "./ui/controls";

type Item = [path: string, label: string, icon: LucideIcon];
const PROJECT_NAV: { title: string; items: Item[] }[] = [
  {
    title: "Observe",
    items: [
      ["", "Overview", BarChart3],
      ["/traces", "Traces", ListTree],
      ["/sessions", "Sessions", MessagesSquare],
      ["/performance", "Model performance", Activity],
      ["/cost", "Cost", Coins],
    ],
  },
  {
    title: "Evaluate",
    items: [
      ["/datasets", "Datasets", Database],
      ["/prompts", "Prompts", FileText],
      ["/evaluators", "Evaluators", Ruler],
      ["/experiments", "Experiments", FlaskConical],
      ["/compare", "Compare runs", GitCompareArrows],
      ["/reports", "Regression reports", ShieldCheck],
      ["/feedback", "Human feedback", MessageSquareText],
    ],
  },
  { title: "Project", items: [["/api-keys", "API keys", KeyRound]] },
];

const menuBox =
  "z-50 max-h-80 min-w-52 overflow-y-auto rounded-md border bg-surface p-1 text-sm shadow-lg";
const menuItem =
  "flex cursor-pointer items-center gap-2 rounded px-2 py-1.5 outline-none data-highlighted:bg-sunken";

function NavLink({
  href,
  label,
  icon: Icon,
  exact,
}: {
  href: string;
  label: string;
  icon: LucideIcon;
  exact?: boolean;
}) {
  const path = usePathname();
  const active = exact ? path === href : path === href || path.startsWith(`${href}/`);
  return (
    <Link
      href={href}
      aria-current={active ? "page" : undefined}
      className={cn(
        "flex h-8 items-center gap-2 rounded-md px-2 text-sm",
        active ? "bg-sunken font-medium text-ink" : "text-soft hover:bg-sunken hover:text-ink",
      )}
    >
      <Icon className="size-4 shrink-0" aria-hidden />
      {label}
    </Link>
  );
}

function ProjectSwitcher({ projectId }: { projectId: string | undefined }) {
  const router = useRouter();
  const projects = useQuery({
    queryKey: ["projects"],
    queryFn: () => data(api.GET("/api/v1/projects", { params: { query: { limit: 100 } } })),
  });
  const current = projects.data?.items.find((p) => p.id === projectId);
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger asChild>
        <Button className="w-full justify-between" aria-label="Choose a project">
          <span className="truncate">{current?.name ?? "Choose a project"}</span>
          <ChevronsUpDown className="text-soft" />
        </Button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content align="start" sideOffset={4} className={menuBox}>
          {projects.data?.items.map((p) => (
            <DropdownMenu.Item
              key={p.id}
              className={cn(menuItem, p.id === projectId && "font-medium")}
              onSelect={() => router.push(`/p/${p.id}`)}
            >
              {p.name}
            </DropdownMenu.Item>
          ))}
          <DropdownMenu.Separator className="my-1 h-px bg-line" />
          <DropdownMenu.Item className={menuItem} onSelect={() => router.push("/projects")}>
            <FolderKanban className="size-4 text-soft" aria-hidden />
            All projects
          </DropdownMenu.Item>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}

const THEMES = [
  ["light", "Light", Sun],
  ["dark", "Dark", Moon],
  ["system", "Same as system", Monitor],
] as const;

function UserMenu() {
  const router = useRouter();
  const client = useQueryClient();
  const { theme, setTheme } = useTheme();
  const user = useQuery({ queryKey: ["me"], queryFn: () => data(api.GET("/api/v1/auth/me")) });
  const signOut = async () => {
    await fetch("/api/session/logout", { method: "POST" });
    client.clear();
    router.push("/login");
  };
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger asChild>
        <Button tone="ghost" className="w-full justify-between" aria-label="Account and theme">
          <span className="truncate">{user.data?.name ?? "Account"}</span>
          <ChevronsUpDown />
        </Button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content align="start" side="top" sideOffset={4} className={menuBox}>
          <DropdownMenu.Label className="px-2 py-1.5 text-xs text-soft">
            {user.data?.email}
          </DropdownMenu.Label>
          <DropdownMenu.RadioGroup value={theme} onValueChange={setTheme}>
            {THEMES.map(([value, label, Icon]) => (
              <DropdownMenu.RadioItem key={value} value={value} className={menuItem}>
                <Icon className="size-4 text-soft" aria-hidden />
                {label}
                <DropdownMenu.ItemIndicator className="ml-auto font-semibold">
                  ✓
                </DropdownMenu.ItemIndicator>
              </DropdownMenu.RadioItem>
            ))}
          </DropdownMenu.RadioGroup>
          <DropdownMenu.Separator className="my-1 h-px bg-line" />
          <DropdownMenu.Item className={menuItem} onSelect={() => void signOut()}>
            <LogOut className="size-4 text-soft" aria-hidden />
            Sign out
          </DropdownMenu.Item>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}

function Sidebar() {
  const { projectId } = useParams<{ projectId?: string }>();
  return (
    <div className="flex h-full flex-col gap-4 overflow-y-auto p-3">
      <Link href="/projects" className="px-2 pt-1 text-[15px] font-semibold">
        TraceProof
      </Link>
      <ProjectSwitcher projectId={projectId} />
      <nav aria-label="Main" className="flex-1 space-y-4">
        {projectId &&
          PROJECT_NAV.map((group) => (
            <div key={group.title}>
              <p className="mb-1 px-2 text-xs text-soft">{group.title}</p>
              {group.items.map(([path, label, icon]) => (
                <NavLink
                  key={path}
                  href={`/p/${projectId}${path}`}
                  label={label}
                  icon={icon}
                  exact={path === ""}
                />
              ))}
            </div>
          ))}
        <div>
          <p className="mb-1 px-2 text-xs text-soft">Workspace</p>
          <NavLink href="/projects" label="Projects" icon={FolderKanban} />
          <NavLink href="/settings" label="Settings" icon={Settings} />
        </div>
      </nav>
      <UserMenu />
    </div>
  );
}

export function Shell({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!open) return;
    const close = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [open]);
  return (
    <div className="min-h-dvh lg:pl-56">
      <a
        href="#content"
        className="sr-only z-50 rounded bg-surface px-3 py-2 focus:not-sr-only focus:fixed focus:top-2 focus:left-2"
      >
        Skip to content
      </a>
      <div className="sticky top-0 z-20 flex h-12 items-center gap-2 border-b bg-surface px-3 lg:hidden">
        <Button
          tone="ghost"
          size="icon"
          aria-label={open ? "Close menu" : "Open menu"}
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          {open ? <X /> : <Menu />}
        </Button>
        <span className="font-semibold">TraceProof</span>
      </div>
      {open && (
        <div
          className="fixed inset-0 top-12 z-20 bg-black/40 lg:hidden"
          onClick={() => setOpen(false)}
        />
      )}
      <aside
        // Following a link closes the menu on small screens.
        onClick={(e) => (e.target as HTMLElement).closest("a") && setOpen(false)}
        className={cn(
          "fixed top-12 bottom-0 left-0 z-30 w-56 border-r bg-surface lg:top-0 lg:block",
          !open && "hidden",
        )}
      >
        <Sidebar />
      </aside>
      <main id="content" className="mx-auto max-w-[1400px] p-4 sm:p-6">
        {children}
      </main>
    </div>
  );
}
