"use client";

import { use } from "react";

import { ChatView } from "../../projects/_components/chat-view";

/** A chat against a single repository: it belongs to no project, so it has no
 *  project URL. The same view as a project chat. */
export default function RepoChatPage({ params }: { params: Promise<{ chatId: string }> }) {
  const { chatId } = use(params);
  return <ChatView key={chatId} projectId={null} chatId={chatId} />;
}
