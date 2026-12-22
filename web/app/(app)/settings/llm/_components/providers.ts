// The providers whose keys this workspace can save, and the LiteLLM proxy
// row that sits beside them. Shared by the page and the Providers tab.

export const PROVIDERS = [
  { id: "google", name: "Google Gemini", tokenUrl: "https://aistudio.google.com/app/apikey" },
  { id: "anthropic", name: "Anthropic (Claude)", tokenUrl: "https://console.anthropic.com/settings/keys" },
  { id: "openai", name: "OpenAI", tokenUrl: "https://platform.openai.com/api-keys" },
  { id: "openrouter", name: "OpenRouter", tokenUrl: "https://openrouter.ai/keys" },
  { id: "groq", name: "Groq", tokenUrl: "https://console.groq.com/keys" },
  { id: "mistral", name: "Mistral AI", tokenUrl: "https://console.mistral.ai/api-keys/" },
  { id: "dashscope", name: "Qwen (Alibaba Cloud Model Studio)", tokenUrl: "https://modelstudio.console.alibabacloud.com/" },
  { id: "moonshot", name: "Kimi (Moonshot AI)", tokenUrl: "https://platform.moonshot.ai/console/api-keys" },
  { id: "deepseek", name: "DeepSeek", tokenUrl: "https://platform.deepseek.com/api_keys" },
  { id: "xai", name: "xAI (Grok)", tokenUrl: "https://console.x.ai/" },
] as const;

export type ProviderId = (typeof PROVIDERS)[number]["id"];

// A LiteLLM proxy the workspace brings (URL + virtual key). Not in PROVIDERS:
// its row needs a URL next to the key.
export const LITELLM = "litellm";

/** The last characters of a masked key as the API returns it. The page never
 *  holds more than this. */
export function keyTail(masked: string | null | undefined): string {
  const s = (masked ?? "").replace(/[^A-Za-z0-9]/g, "");
  return s.slice(-4);
}
