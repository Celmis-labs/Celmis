"use client";

import { use } from "react";

import { ChatView } from "../../../_components/chat-view";

export default function ChatPage({
  params,
}: {
  params: Promise<{ id: string; chatId: string }>;
}) {
  const { id: projectId, chatId } = use(params);
  return <ChatView key={chatId} projectId={projectId} chatId={chatId} />;
}
