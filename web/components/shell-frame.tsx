/**
 * The frame both navigations share: the page, the agent widget and the access
 * notifier are drawn once, here, and only the sidebar and the top bar differ.
 *
 * Plain function, no hooks: the chrome state is passed in, so this can be
 * called as a function in a test and its element tree read. What the tree
 * must keep true is that `children` sits under the same element types in both
 * modes; a person who switches navigation keeps the page, its drafts and a
 * streaming answer, because React sees the same component at the same place.
 */

import { AccessDecisionNotifier } from "@/components/access-request";
import { AgentWidget } from "@/components/agent-widget";
import { ClassicSidebar, ClassicTopBar, type ShellChrome } from "@/components/app-shell";
import { SidebarV2, TopBarV2 } from "@/components/app-shell-v2";
import { LicenseFooter } from "@/components/license-footer";

export function ShellFrame({
  v2,
  chrome,
  children,
}: {
  v2: boolean;
  chrome: ShellChrome;
  children: React.ReactNode;
}) {
  return (
    <div className="min-h-screen flex" data-shell={v2 ? "v2" : undefined}>
      {v2 ? <SidebarV2 chrome={chrome} /> : <ClassicSidebar chrome={chrome} />}
      <main className="flex-1 flex flex-col min-w-0">
        {v2 ? <TopBarV2 chrome={chrome} /> : <ClassicTopBar chrome={chrome} />}
        {children}
        <LicenseFooter />
      </main>

      {/* Siblings of <main>: the top bar's backdrop-filter makes it the
          containing block for fixed descendants, and a floating button inside
          it would be positioned against a 44px strip. A sibling of <main> is
          positioned against the viewport. */}
      <AgentWidget />
      {/* Renders nothing: a toast when an access request was decided since
          the last visit, and a nudge for the workspace switcher. */}
      <AccessDecisionNotifier />
    </div>
  );
}
